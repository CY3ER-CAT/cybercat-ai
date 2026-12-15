"""Chooses a model per request, fails over between candidates, and records usage."""
import asyncio
import re
import time
from dataclasses import dataclass

from sqlalchemy import delete, select

from app.database.models import AIModel, AIProvider, UsageRecord
from app.database.session import db, get_pref
from app.intelligence.claude_code import ClaudeCode
from app.intelligence.providers import DEFAULTS, KINDS, ProviderError

ROLES = ["fast", "coding", "reasoning", "private", "voice", "research", "tamil", "vision"]
TAMIL = re.compile(r"[஀-௿]")
CODING = re.compile(r"\b(code|bug|debug|function|class|api|django|react|python|typescript|javascript|java|compile|"
                    r"refactor|repo|git|docker|test suite|traceback|stack trace|build (me )?an? )\b", re.IGNORECASE)
REASONING = re.compile(r"\b(architect|architecture|design a|trade-?offs?|plan|strategy|prove|compare)\b", re.IGNORECASE)
PRIVATE = re.compile(r"\b(private|confidential|password|medical|salary|bank|keep (this|it) local|offline)\b", re.IGNORECASE)


@dataclass
class Choice:
    provider: str
    model: str
    local: bool


def seed() -> None:
    with db() as s:
        have = set(s.scalars(select(AIProvider.name)))
        for name, kind, url, local, enabled in DEFAULTS:
            if name not in have:
                s.add(AIProvider(name=name, kind=kind, base_url=url, local=local, enabled=enabled))


def build(name: str):
    if name == "claude":
        return ClaudeCode(name)
    with db() as s:
        row = s.scalar(select(AIProvider).where(AIProvider.name == name))
    if row is None:
        raise ProviderError(f"Unknown provider {name}")
    return KINDS[row.kind](row.name, row.base_url, row.local)


async def refresh(name: str) -> list[dict]:
    """Ask the provider what it has. User-set prices and capabilities survive a refresh."""
    models = await build(name).models()
    with db() as s:
        provider = s.scalar(select(AIProvider).where(AIProvider.name == name))
        rows = {m.name: m for m in s.scalars(select(AIModel).where(AIModel.provider_id == provider.id))}
        found = {m["name"] for m in models}
        s.execute(delete(AIModel).where(AIModel.provider_id == provider.id, AIModel.name.not_in(found)))
        for m in models:
            if m["name"] not in rows:
                s.add(AIModel(provider_id=provider.id, name=m["name"], capabilities=m["capabilities"]))
            elif m["capabilities"]:
                rows[m["name"]].capabilities = m["capabilities"]
    return models


def classify(text: str, voice: bool = False, vision: bool = False) -> str:
    if vision:
        return "vision"
    if PRIVATE.search(text):
        return "private"
    if TAMIL.search(text):
        return "tamil"
    if voice:
        return "voice"
    if CODING.search(text):
        return "coding"
    if REASONING.search(text):
        return "reasoning"
    return "fast"


def candidates(role: str, pinned: str | None = None, needs: tuple[str, ...] = ()) -> list[Choice]:
    """Ordered models to try. Cloud appears only if the user allowed it; 'private' is always local."""
    if get_pref("brain") == "claude":  # Chief chose Claude for everything, so there is no quiet switch to another model
        return [Choice("claude", get_pref("claude_model", "sonnet"), False)]
    with db() as s:
        rows = s.execute(select(AIProvider, AIModel).join(AIModel).where(AIProvider.enabled)).all()
    allow_cloud = bool(get_pref("allow_cloud", False)) and role != "private"
    usable = {}
    for provider, model in rows:
        caps = model.capabilities
        if not provider.local and not allow_cloud:
            continue
        if "embedding" in caps or "embed" in model.name or (caps and any(n not in caps for n in needs)):
            continue
        usable[f"{provider.name}/{model.name}"] = Choice(provider.name, model.name, provider.local)
    order = [pinned] if pinned and pinned != "auto" else []
    routes = get_pref("routes", {})
    order += [routes.get(role), routes.get("fast")]
    # Cloud models are used only where the user picked one; local models are the automatic fallback.
    picked = [usable[k] for k in order if k in usable]
    picked += [c for c in usable.values() if c.local]
    return list({(c.provider, c.model): c for c in picked}.values())


def _cost(choice: Choice, tokens_in: int, tokens_out: int) -> float | None:
    if choice.local or choice.provider == "claude":  # on this computer, or included in the Claude plan
        return 0.0
    with db() as s:
        row = s.scalar(select(AIModel).join(AIProvider).where(
            AIProvider.name == choice.provider, AIModel.name == choice.model))
    if row is None or row.input_cost is None or row.output_cost is None:
        return None  # unknown price is reported as unknown, not zero
    return (tokens_in * row.input_cost + tokens_out * row.output_cost) / 1e6


async def stream(choices: list[Choice], messages: list[dict], tools: list[dict], schema: dict | None = None):
    """Yield ("model", Choice) then provider events. Fails over only before any output was produced."""
    if not choices:
        raise ProviderError("No usable AI model. Start Ollama or configure a provider in Settings.")
    errors = []
    for choice in choices:
        for attempt in range(2):
            started, produced = time.monotonic(), False
            try:
                async for kind, value in build(choice.provider).stream(choice.model, messages, tools, schema=schema):
                    if not produced:
                        produced = True
                        yield "model", choice
                    if kind == "usage":
                        with db() as s:
                            s.add(UsageRecord(provider=choice.provider, model=choice.model, input_tokens=value[0],
                                              output_tokens=value[1], cost_usd=_cost(choice, *value),
                                              latency_ms=int((time.monotonic() - started) * 1000)))
                    yield kind, value
                return
            except ProviderError as exc:
                if produced:
                    raise
                errors.append(str(exc))
                if not exc.retryable:
                    break
                await asyncio.sleep(0.5 * (attempt + 1))
    raise ProviderError("Every model failed. " + " | ".join(dict.fromkeys(errors)))


async def complete(choices: list[Choice], messages: list[dict], schema: dict | None = None) -> str:
    parts = []
    async for kind, value in stream(choices, messages, [], schema):
        if kind == "text":
            parts.append(value)
    return "".join(parts)
