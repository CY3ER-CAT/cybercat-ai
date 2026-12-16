"""Choosing between Claude and the model on this computer, also by just saying so. It needs no AI, so it works when Claude's limit is used up."""
import json
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

import httpx

from app.core import power
from app.core.events import bus
from app.database.session import get_pref, set_pref
from app.intelligence import router
from app.intelligence.providers import ProviderError
from app.security import audit

_ASK = re.compile(
    r"^\W*(?:(?:hey|ok(?:ay)?|please|chief|bro|cyber ?cat|can you|could you|now|i want(?: you)? to|run ollama and)\W+)*"
    r"(?:switch|change|go|move|turn|use|run|start|shift|connect)(?:\s+(?:back|over|yourself|it))*(?:\s+(?:to|on|in|into|with))?(?:\s+(?:the|your|my|a))?\s+"
    r"(?P<brain>local|locl|loacl|low ?cal|offline|o?llama|qwen|claude|clod|cloud)(?:\s+(?:ai|llm|one))?(?:\s+(?:model|modal|brain|mode|ai))?"
    r"(?:\W+(?:please|bro|chief|now|instead|again|fast))*\W*$", re.IGNORECASE)
_GET = re.compile(r"^\W*(?:(?:hey|ok(?:ay)?|yes|please|chief|bro|cyber ?cat|can you|could you|now)\W+)*(?:download|install|get|pull|fetch)(?:\s+(?:the|your|my|a))?\s+"
                  r"(?:local|locl|loacl|low ?cal|offline|o?llama|qwen)(?:\s+(?:ai|llm))?(?:\s+(?:model|modal|brain|ai))?(?:\W+(?:please|bro|chief|now))*\W*$", re.IGNORECASE)
MODEL, SIZE = "qwen3.5:2b", 2.7  # GB; chosen for quick answers, the 9b version is cleverer but slow
MISSING = f"The local model is not on this computer. Say: download local model. It is about {SIZE} GB, and I'll switch when it's done"
LIMIT = re.compile(r"\blimit\b|\bquota\b|\bout of (?:extra )?usage\b", re.IGNORECASE)


def parse(text: str) -> str | None:
    match = _ASK.match(text)
    return ("claude" if match["brain"].lower() in {"claude", "clod", "cloud"} else "local") if match else None


async def switch(brain: str) -> None:
    """Raises ProviderError with what to do if that brain cannot be used. The choice changes only when it works."""
    before = get_pref("brain", "local")
    if brain == "claude":
        await router.build("claude").models()  # fails with instructions if Claude Code is missing or signed out
    else:
        set_pref("brain", "local")
        started = await power.start_ollama()
        if not started or not router.candidates("fast"):
            set_pref("brain", before)
            raise ProviderError("Ollama did not start" if not started else MISSING)
    set_pref("brain", brain)
    audit.record("brain.changed", brain=brain)
    bus.publish("brain", brain=brain)
    if brain == "claude":
        power.later(power.unload_models())
    else:
        power.later(warm())


def _ollama() -> str:
    return getattr(router.build("ollama"), "base_url", "http://127.0.0.1:11434").removesuffix("/v1")


_downloading = False


async def download(speak=None) -> None:
    """Fetch the model with progress, then switch to it. Ollama keeps what it has, so a broken download continues next time."""
    global _downloading
    if _downloading:
        return
    _downloading, shown = True, 0
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(None, connect=15)) as client, \
                client.stream("POST", f"{_ollama()}/api/pull", json={"model": MODEL}) as reply:
            async for line in reply.aiter_lines():
                state = json.loads(line) if line.strip() else {}
                if state.get("error"):
                    raise ProviderError(str(state["error"])[:200])
                total = state.get("total") or 0
                done = int(100 * (state.get("completed") or 0) / total) if total > 1e9 else 0
                if done >= shown + 10:
                    shown = done
                    bus.publish("notice", text=f"Local model: {done}% downloaded.")
        await switch("local")
        text = "The local model is ready, Chief, and I'm using it now."
    except (httpx.HTTPError, ValueError, ProviderError) as exc:
        text = f"The local model download stopped, Chief. Say: download local model, and it will continue. {exc if isinstance(exc, ProviderError) else 'The connection broke.'}"
    finally:
        _downloading = False
    bus.publish("notice", text=text)
    if speak:
        speak(text)


async def download_directly(text: str, speak=None) -> str | None:
    if not _GET.match(text):
        return None
    if _downloading:
        return "It's still downloading, Chief. I'll tell you when it's ready."
    if not await power.start_ollama():
        return "I couldn't start Ollama, Chief. Please open it, then ask me again."
    if any(c.provider == "ollama" for c in _local()):
        return "The local model is already here, Chief. Say: switch to local model."
    if shutil.disk_usage(Path.home()).free < (SIZE + 4) * 1e9:
        return f"There isn't enough free space, Chief. The local model needs about {SIZE} GB."
    power.later(download(speak))
    return f"I'm downloading the local model now, Chief. It's about {SIZE} GB, so it will take a while. I'll switch to it and tell you when it's ready."


def _local() -> list:
    before = get_pref("brain", "local")
    set_pref("brain", "local")
    try:
        return router.candidates("fast")
    finally:
        set_pref("brain", before)


async def warm() -> None:
    """Load the model now, so the first question does not wait for it."""
    choice = router.candidates("voice")[0]
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            await client.post(f"{_ollama()}/api/generate", json={"model": choice.model, "keep_alive": "10m"})
    except httpx.HTTPError:
        pass  # it loads with the first question instead


async def switch_directly(text: str) -> str | None:
    brain = parse(text)
    if not brain:
        return None
    if get_pref("brain", "local") == brain and brain == "claude":
        return "I'm already using Claude, Chief."
    try:
        await switch(brain)
    except ProviderError as exc:
        return f"I couldn't switch, Chief. {exc}"
    if brain == "claude":
        return "I'm using Claude now, Chief."
    return "I'm using the local model on this computer now, Chief. It's quick and has no limit, but Claude is cleverer for big jobs. Say switch to Claude to go back."


def explain(error: str) -> str:
    """What to say when no model could answer."""
    if get_pref("brain") != "claude":
        return f"I couldn't reach a model, Chief. {error}"
    if LIMIT.search(error):
        resets = re.search(r"resets?\s+(?:at\s+)?([^|·\n(]{2,30})", error, re.IGNORECASE)
        when = f" It resets {resets[1].strip(' .')}." if resets else ""
        return f"My Claude limit is used up, Chief.{when} Say: switch to local model, and I'll carry on without it."
    return f"I couldn't reach Claude, Chief. {error.removeprefix('Every model failed. ')} You can say: switch to local model."


_CLAUDE = re.compile(r"\b(?:claude|clod|cloud)(?:'s)?\b", re.IGNORECASE)
_LEFT = re.compile(r"\b(?:usage|limits?|quota)\b", re.IGNORECASE)
_ASKS = re.compile(r"\b(?:how|what|what's|whats|tell|show|check|see|left|remaining|much)\b", re.IGNORECASE)
_OTHER = re.compile(r"\b(?:why|code|api|storage|explain|write|compare|increase|upgrade|aws|google|azure|switch|when|if|don'?t|better)\b", re.IGNORECASE)


def asks_usage(text: str) -> bool:
    return len(text.split()) <= 18 and all(p.search(text) for p in (_CLAUDE, _LEFT, _ASKS)) and not _OTHER.search(text)


async def usage_directly(text: str) -> str | None:
    """How much of Claude's limits is used, from Claude itself, without opening its app."""
    if not asks_usage(text):
        return None
    known = get_pref("claude_usage") or {}
    if time.time() - known.get("at", 0) > 120:
        try:  # the numbers come with any answer, so the smallest question will do
            async for _ in router.build("claude").stream("haiku", [{"role": "user", "content": "Say ok"}], []):
                pass
        except ProviderError as exc:
            if not LIMIT.search(str(exc)):
                return f"I couldn't check that, Chief. {exc}"
        known = get_pref("claude_usage") or {}
    said = []
    for key, name in (("five_hour", "5-hour"), ("seven_day", "weekly")):
        window = (known.get("windows") or {}).get(key) or {}
        if "utilization" in window:
            left = max(0, 100 - round(window["utilization"] * 100))
            reset = datetime.fromtimestamp(window["resetsAt"]).astimezone() if window.get("resetsAt") else None
            said.append(f"{left}% of your {name} limit left" + (f", and it resets {reset:%A} at {reset:%I:%M %p}".replace(" 0", " ") if reset else ""))
    return f"You have {'. You have '.join(said)}, Chief." if said else "Claude did not tell me its limits this time, Chief. You can see them in Claude under Settings, then Usage."
