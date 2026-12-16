"""Desktop API. Every route needs the local token; see main.py."""
import asyncio
import json
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.agents import orchestrator
from app.agents.specs import AGENTS
from app.agents.tools import utc
from app.computer.adapters import Unsupported, adapter
from app.computer.tools import system_status
from app.connections import gmail
from app.connections.catalog import CATALOG
from app.connections.hub import hub
from app.connections.telegram import bot
from app.core import brain as brain_choice
from app.core import modes, power, service
from app.core.config import VERSION
from app.database import models as m
from app.database.session import backup, db, get_pref, set_pref
from app.intelligence import claude_code
from app.intelligence import router as ai
from app.intelligence.providers import ProviderError
from app.memory import learn
from app.memory import service as memory
from app.remote.service import addresses, approve_device, pairing, remote, revoke_device
from app.security import audit, paths, secrets
from app.security.gateway import Context, Denied, gateway
from app.skills.library import folders, library
from app.voice.engine import engine, microphones, system_voices

api = APIRouter(prefix="/api/v1")

# Every setting the UI may change, with its check. Unknown keys are refused.
SETTINGS: dict[str, Any] = {
    "allow_cloud": lambda v: isinstance(v, bool), "barge_in": lambda v: isinstance(v, bool),
    "remote_screenshots": lambda v: isinstance(v, bool), "onboarded": lambda v: isinstance(v, bool),
    "default_model": lambda v: v is None or isinstance(v, str),
    "embedding_model": lambda v: isinstance(v, str) and 0 < len(v) < 120,
    "routes": lambda v: isinstance(v, dict) and all(k in ai.ROLES and isinstance(x, str) for k, x in v.items()),
    "voice_en": lambda v: isinstance(v, str) and 0 < len(v) < 80, "voice_ta": lambda v: isinstance(v, str) and 0 < len(v) < 80,
    "voice_rate": lambda v: isinstance(v, int) and 90 <= v <= 360,
    "voice_volume": lambda v: isinstance(v, (int, float)) and 0 <= v <= 1,
    "vocabulary": lambda v: isinstance(v, list) and len(v) <= 40 and all(isinstance(w, str) and 0 < len(w) <= 40 for w in v),
    "stt_model": lambda v: v in {"base", "small", "small.en", "distil-small.en", "medium.en", "medium", "large-v3-turbo"},
    "tts_engine": lambda v: v in {"system", "openai"}, "openai_voice": lambda v: isinstance(v, str) and v.isalnum(),
    "microphone": lambda v: v is None or isinstance(v, int),
    "mode": lambda v: v in modes.MODES, "greeting": lambda v: isinstance(v, bool),
    "claude_model": lambda v: v in claude_code.MODELS,
    "observe": lambda v: isinstance(v, bool),
    "cat_silent": lambda v: isinstance(v, bool),
    "wake_by_voice": lambda v: isinstance(v, bool),
    "skill_folders": lambda v: isinstance(v, list) and len(v) <= 10 and all(isinstance(f, str) and paths.inside_home(f) for f in v),
    "motion": lambda v: v in {"full", "reduced", "low"},
}


def found(row, what: str = "item"):
    if row is None:
        raise HTTPException(404, f"No such {what}")
    return row


def rows(model, *where, limit: int = 100, exclude: tuple = (), order=None) -> list[dict]:
    with db() as s:
        query = select(model).where(*where).order_by(order if order is not None else model.created_at.desc()).limit(limit)
        return [r.as_dict(*exclude) for r in s.scalars(query)]


def awake() -> None:
    if gateway.stopped:
        raise HTTPException(409, "I'm asleep, Chief. Press Resume to wake me.")


# --- chat ---
class ChatBody(BaseModel):
    text: str = Field(min_length=1, max_length=50_000)
    conversation_id: str | None = None
    model: str | None = None
    agent: str | None = None
    images: list[str] = Field(default_factory=list, max_length=4, description="base64 PNG")


_jobs: set[asyncio.Task] = set()


@api.get("/chat")
def conversations():
    return rows(m.Conversation, exclude=("summary",))


@api.post("/chat")
async def chat(body: ChatBody):
    awake()
    if body.agent and body.agent not in AGENTS:
        raise HTTPException(422, "Unknown agent")
    conversation_id = body.conversation_id
    with db() as s:
        if conversation_id:
            found(s.get(m.Conversation, conversation_id), "conversation")
        else:
            row = m.Conversation()
            s.add(row)
            s.flush()
            conversation_id = row.id
    if conversation_id in orchestrator.active:
        raise HTTPException(409, "I'm still working on your last message in this conversation")

    async def job():
        await orchestrator.chat(conversation_id, body.text, pinned=body.model, agent_id=body.agent, images=body.images)
        await orchestrator.summarize(conversation_id)
    task = asyncio.create_task(job())
    _jobs.add(task)
    task.add_done_callback(_jobs.discard)
    return {"conversation_id": conversation_id}


@api.get("/chat/{conversation_id}")
def conversation(conversation_id: str):
    with db() as s:
        row = found(s.get(m.Conversation, conversation_id), "conversation")
        return {**row.as_dict(), "busy": conversation_id in orchestrator.active, "messages": [x.as_dict() for x in row.messages]}


@api.post("/chat/{conversation_id}/cancel")
async def cancel(conversation_id: str):
    return {"cancelled": orchestrator.cancel(conversation_id)}


@api.delete("/chat/{conversation_id}")
async def delete_conversation(conversation_id: str):
    orchestrator.cancel(conversation_id)
    with db() as s:
        s.delete(found(s.get(m.Conversation, conversation_id), "conversation"))
    return {"ok": True}


# --- providers and models ---
class ProviderBody(BaseModel):
    enabled: bool | None = None
    base_url: str | None = Field(None, pattern=r"^https?://")
    api_key: str | None = Field(None, min_length=8, max_length=400)


class NewProvider(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9-]{2,30}$")
    base_url: str = Field(pattern=r"^https?://")


class BrainBody(BaseModel):
    brain: Literal["claude", "local"]


@api.get("/brain")
async def brain():
    return {"brain": get_pref("brain", "local"), "claude": await claude_code.account()}


@api.post("/brain")
async def choose_brain(body: BrainBody):
    """Claude means every question goes to Claude, through the user's own Claude Code sign-in."""
    await brain_choice.switch(body.brain)
    return await brain()


class ModelBody(BaseModel):
    input_cost: float | None = Field(None, ge=0)
    output_cost: float | None = Field(None, ge=0)


@api.get("/providers")
def providers():
    return [{**p, "has_key": bool(secrets.get_key(p["name"]))} for p in rows(m.AIProvider, order=m.AIProvider.created_at)]


@api.post("/providers")
def add_provider(body: NewProvider):
    from urllib.parse import urlsplit
    host = urlsplit(body.base_url).hostname
    local = host in {"127.0.0.1", "localhost", "::1"}
    if not local and not body.base_url.startswith("https://"):
        raise HTTPException(422, "Remote providers must use https")
    with db() as s:
        if s.scalar(select(m.AIProvider).where(m.AIProvider.name == body.name)):
            raise HTTPException(409, "That name is taken")
        row = m.AIProvider(name=body.name, kind="openai", base_url=body.base_url, local=local, enabled=True)
        s.add(row)
        s.flush()
        return row.as_dict()


@api.patch("/providers/{name}")
def edit_provider(name: str, body: ProviderBody):
    with db() as s:
        row = found(s.scalar(select(m.AIProvider).where(m.AIProvider.name == name)), "provider")
        if body.base_url:
            if not row.local and not body.base_url.startswith("https://"):
                raise HTTPException(422, "Cloud providers must use https")
            if body.base_url != row.base_url:
                secrets.delete_key(name)  # never send a saved key to a newly entered address
            row.base_url = body.base_url
        if body.enabled is not None:
            row.enabled = body.enabled
    if body.api_key:
        secrets.set_key(name, body.api_key)
        audit.record("provider.key_saved", provider=name)
    return {"ok": True}


@api.delete("/providers/{name}/key")
def remove_key(name: str):
    secrets.delete_key(name)
    audit.record("provider.key_removed", provider=name)
    return {"ok": True}


@api.post("/providers/{name}/test")
async def test_provider(name: str):
    """Contacts the provider and refreshes its model list."""
    found_models = await ai.refresh(name)
    return {"ok": True, "models": len(found_models)}


@api.get("/models")
def list_models():
    with db() as s:
        return [{**x.as_dict(), "provider": p.name, "local": p.local, "enabled": p.enabled, "key": f"{p.name}/{x.name}"}
                for p, x in s.execute(select(m.AIProvider, m.AIModel).join(m.AIModel))]


@api.patch("/models/{model_id}")
def edit_model(model_id: str, body: ModelBody):
    with db() as s:
        row = found(s.get(m.AIModel, model_id), "model")
        row.input_cost, row.output_cost = body.input_cost, body.output_cost
    return {"ok": True}


@api.get("/models/usage")
def usage():
    u = m.UsageRecord
    with db() as s:
        out = s.execute(select(u.provider, u.model, func.count(), func.sum(u.input_tokens), func.sum(u.output_tokens),
                               func.sum(u.cost_usd), func.sum(u.cost_usd.is_(None))).group_by(u.provider, u.model)).all()
    return [dict(zip(("provider", "model", "requests", "input_tokens", "output_tokens", "cost_usd", "unpriced"), r, strict=True)) for r in out]


# --- memory ---
class MemoryBody(BaseModel):
    content: str
    category: Literal["personal", "project", "conversation", "technical"]
    project_id: str | None = None


@api.get("/memory")
def memories():
    return rows(m.Memory, exclude=("embedding",), limit=1000)


@api.get("/memory/search")
async def search_memory(q: str):
    return await memory.recall(q, limit=20)


@api.get("/memory/export")
def export_memory():
    return Response(json.dumps(memories(), ensure_ascii=False, indent=2), media_type="application/json",
                    headers={"Content-Disposition": "attachment; filename=cy3er-cat-memory.json"})


@api.post("/memory")
async def add_memory(body: MemoryBody):
    return await memory.save(body.content, body.category, body.project_id)


@api.put("/memory/{memory_id}")
async def edit_memory(memory_id: str, body: MemoryBody):
    return await memory.save(body.content, body.category, body.project_id, memory_id=memory_id)


@api.delete("/memory/{memory_id}")
def delete_memory(memory_id: str):
    with db() as s:
        s.delete(found(s.get(m.Memory, memory_id), "memory"))
    return {"ok": True}


@api.get("/learning")
def learning():
    with db() as s:
        count = s.scalar(select(func.count()).where(m.Memory.source == learn.SOURCE))
    return {"learned": count, "habits": learn.habits()}


@api.delete("/learning")
def forget_learning():
    learn.forget()
    return {"ok": True}


# --- connected apps ---
class GmailBody(BaseModel):
    address: str = Field(max_length=200)
    app_password: str = Field(max_length=60)


class TelegramBody(BaseModel):
    token: str = Field(max_length=100)


@api.get("/connections")
def connections():
    return {"gmail": get_pref("gmail"), "telegram": bot.status(), "apps": hub.status()}


class KeyBody(BaseModel):
    key: str = Field(min_length=8, max_length=400)


@api.post("/connections/apps/{app_id}")
async def connect_app(app_id: str):
    awake()
    return {"text": await hub.connect(found(CATALOG.get(app_id), "app")), **connections()}


@api.post("/connections/apps/{app_id}/key")
async def connect_app_key(app_id: str, body: KeyBody):
    await hub.connect_key(found(CATALOG.get(app_id), "app"), body.key)
    return connections()


@api.delete("/connections/apps/{app_id}")
async def disconnect_app(app_id: str):
    await hub.disconnect(found(CATALOG.get(app_id), "app"))
    return connections()


@api.post("/connections/gmail")
async def connect_gmail(body: GmailBody):
    await asyncio.to_thread(gmail.connect, body.address, body.app_password)
    return connections()


@api.delete("/connections/gmail")
def disconnect_gmail():
    gmail.disconnect()
    return connections()


@api.post("/connections/telegram")
async def connect_telegram(body: TelegramBody):
    await bot.connect(body.token)
    return {**connections(), "code": bot.pairing.create()}


@api.post("/connections/telegram/code")
def telegram_code():
    if not bot.status()["username"]:
        raise HTTPException(409, "Connect the bot first")
    return {"code": bot.pairing.create()}


@api.delete("/connections/telegram")
async def disconnect_telegram():
    await bot.disconnect()
    return connections()


# --- projects and tasks ---
class ProjectBody(BaseModel):
    path: str
    name: str | None = None
    trusted: bool = False


class ProjectPatch(BaseModel):
    trusted: bool | None = None
    status: Literal["active", "paused", "done"] | None = None
    notes: str | None = None


class TaskBody(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    project_id: str | None = None
    due_at: datetime | None = None


class TaskPatch(BaseModel):
    status: Literal["todo", "doing", "blocked", "done"]


MARKERS = {"package.json": "Node.js", "tsconfig.json": "TypeScript", "pyproject.toml": "Python", "requirements.txt": "Python",
           "manage.py": "Django", "Cargo.toml": "Rust", "pom.xml": "Java", "Dockerfile": "Docker", "go.mod": "Go"}


@api.get("/projects")
def projects():
    return rows(m.Project)


@api.post("/projects")
def add_project(body: ProjectBody):
    path = paths.validate_project_root(body.path)
    with db() as s:
        if s.scalar(select(m.Project).where(m.Project.path == str(path))):
            raise HTTPException(409, "That folder is already registered")
        row = m.Project(name=body.name or path.name, path=str(path), trusted=body.trusted,
                        stack=sorted({v for k, v in MARKERS.items() if (path / k).exists()}))
        s.add(row)
        s.flush()
        out = row.as_dict()
    audit.record("project.added", path=str(path), trusted=body.trusted)
    return out


@api.patch("/projects/{project_id}")
def edit_project(project_id: str, body: ProjectPatch):
    with db() as s:
        row = found(s.get(m.Project, project_id), "project")
        for key, value in body.model_dump(exclude_none=True).items():
            setattr(row, key, value)
    audit.record("project.changed", id=project_id, **body.model_dump(exclude_none=True, exclude={"notes"}))
    return {"ok": True}


@api.delete("/projects/{project_id}")
def remove_project(project_id: str):
    """Forgets the project. Its files are not touched."""
    with db() as s:
        s.delete(found(s.get(m.Project, project_id), "project"))
    audit.record("project.removed", id=project_id)
    return {"ok": True}


@api.get("/tasks")
def tasks():
    return rows(m.ProjectTask)


@api.post("/tasks")
def add_task(body: TaskBody):
    with db() as s:
        row = m.ProjectTask(title=body.title, project_id=body.project_id, due_at=utc(body.due_at))
        s.add(row)
        s.flush()
        return row.as_dict()


@api.patch("/tasks/{task_id}")
def edit_task(task_id: str, body: TaskPatch):
    with db() as s:
        found(s.get(m.ProjectTask, task_id), "task").status = body.status
    return {"ok": True}


@api.delete("/tasks/{task_id}")
def delete_task(task_id: str):
    with db() as s:
        s.delete(found(s.get(m.ProjectTask, task_id), "task"))
    return {"ok": True}


# --- agents and history ---
@api.get("/agents")
def agents():
    return [{"id": a.id, "name": a.name, "description": a.prompt, "tools": a.tools, "max_level": a.max_level} for a in AGENTS.values()]


@api.get("/agents/tasks")
def agent_tasks():
    return rows(m.AgentTask)


@api.get("/automation/history")
def tool_history():
    return rows(m.ToolExecution, limit=200)


# --- approvals ---
class Decision(BaseModel):
    approve: bool


@api.get("/approvals")
def approvals(status: str = "pending"):
    return rows(m.ApprovalRequest, m.ApprovalRequest.status == status, exclude=("digest",))


@api.post("/approvals/{approval_id}")
async def decide(approval_id: str, body: Decision):
    gateway.decide(approval_id, body.approve)
    return {"ok": True}


# --- computer ---
class ToolBody(BaseModel):
    tool: str
    args: dict = Field(default_factory=dict)


@api.get("/computer/permissions")
def permissions():
    try:
        return adapter.permissions()
    except Unsupported as exc:
        return {"unsupported": str(exc)}


@api.post("/computer/permissions")
def request_permissions():
    return adapter.request_permissions()


@api.post("/computer/run")
async def run_tool(body: ToolBody):
    """Run one tool directly from the UI, under the same gateway rules as the AI."""
    return {"output": await gateway.execute(body.tool, body.args, Context(reason="Started from the desktop app"))}


# --- voice ---
class VoiceBody(BaseModel):
    mode: Literal["off", "wake", "conversation", "asleep"]
    conversation_id: str | None = None


class SpeakBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@api.get("/voice")
async def voice_status():
    try:
        mics = await asyncio.to_thread(microphones)
    except Exception as exc:
        return {**engine.status(), "microphones": [], "voices": await system_voices(), "error": str(exc)}
    return {**engine.status(), "microphones": mics, "voices": await system_voices()}


@api.post("/voice")
async def voice_mode(body: VoiceBody):
    if body.mode == "off":
        await engine.stop()
    elif body.mode == "asleep":
        if not gateway.stopped:
            raise HTTPException(409, "I'm already awake, Chief")
        await engine.start("asleep")
    else:
        awake()
        set_pref("listen_mode", body.mode)  # used again the next time the app is opened
        await engine.start(body.mode, body.conversation_id)
    return engine.status()


@api.post("/voice/mute")
async def mute(body: dict):
    engine.muted = bool(body.get("muted"))
    audit.record("microphone.muted", muted=engine.muted)
    return engine.status()


@api.post("/voice/interrupt")
async def interrupt():
    engine.interrupt()
    return {"ok": True}


@api.post("/voice/speak")
async def speak(body: SpeakBody):
    engine.speaker.say(body.text)
    return {"ok": True}


# --- remote ---
class RemoteBody(BaseModel):
    enabled: bool
    address: str | None = None


class DeviceBody(BaseModel):
    max_level: int = Field(ge=1, le=4)  # level 5 can only be approved at the computer


@api.get("/remote")
def remote_status():
    return {**remote.status(), "addresses": addresses()}


@api.post("/remote")
async def set_remote(body: RemoteBody):
    if body.enabled:
        return await remote.start(body.address or "")
    await remote.stop()
    return remote.status()


@api.post("/remote/pairing")
async def new_code():
    if not remote.status()["running"]:
        raise HTTPException(409, "Turn on remote access first")
    return {"code": pairing.create(), "expires_in": 300}


@api.get("/devices")
def devices():
    with db() as s:
        active = dict(s.execute(select(m.RemoteSession.device_id, func.count()).where(
            m.RemoteSession.revoked.is_(False), m.RemoteSession.expires_at > m.now()).group_by(m.RemoteSession.device_id)).all())
    return [{**d, "active_sessions": active.get(d["id"], 0)} for d in rows(m.RemoteDevice, exclude=("secret_hash",))]


@api.post("/devices/{device_id}/approve")
def approve(device_id: str, body: DeviceBody):
    approve_device(device_id, body.max_level)
    return {"ok": True}


@api.delete("/devices/{device_id}")
def revoke(device_id: str):
    revoke_device(device_id)
    return {"ok": True}


# --- research and security ---
@api.get("/research")
def research():
    return rows(m.ResearchDocument)


@api.delete("/research/{doc_id}")
def delete_research(doc_id: str):
    with db() as s:
        s.delete(found(s.get(m.ResearchDocument, doc_id), "document"))
    return {"ok": True}


@api.get("/security/findings")
def findings():
    return rows(m.SecurityFinding, limit=500)


@api.get("/security/audit")
def audit_log():
    with db() as s:
        return {"integrity": audit.verify(), "entries": [a.as_dict("prev_hash") for a in s.scalars(
            select(m.AuditLog).order_by(m.AuditLog.seq.desc()).limit(200))]}


@api.get("/skills")
def skills(q: str = ""):
    found = [s for _, s in library.search(q, 30)] if q.strip() else list(library.skills().values())[:30]
    return {"total": len(library.skills()), "folders": [str(f) for f in folders()],
            "skills": [{"name": s.name, "description": s.description} for s in found]}


# --- system and settings ---
class StartupBody(BaseModel):
    enabled: bool
    app_path: str = ""


@api.get("/system")
def system():
    return {"version": VERSION, "stopped": gateway.stopped, "voice": engine.status(), "remote": remote.status(),
            "running": len(orchestrator.active), "service": service.status(), **system_status()}


@api.post("/system/stop")
async def stop():
    await power.sleep()
    return {"stopped": True}


@api.post("/system/resume")
async def resume():
    await power.wake_up()
    return {"stopped": False}


@api.post("/system/open")
async def opened():
    await power.opened()
    return engine.status()


@api.post("/system/backup")
def make_backup():
    return {"path": str(backup())}


@api.post("/system/startup")
def startup(body: StartupBody):
    return service.set_start_at_login(body.enabled, body.app_path)


@api.get("/system/notifications")
def notifications():
    return rows(m.Notification, limit=50)


@api.get("/settings")
def settings():
    return {**{key: get_pref(key) for key in SETTINGS}, "brain": get_pref("brain", "local")}


@api.patch("/settings")
async def change_settings(body: dict):
    for key, value in body.items():
        if key not in SETTINGS or not SETTINGS[key](value):
            raise HTTPException(422, f"Invalid setting: {key}")
    for key, value in body.items():
        set_pref(key, value)
    if body.get("cat_silent"):
        engine.speaker.stop()
    audit.record("settings.changed", keys=sorted(body))
    return settings()


__all__ = ["Denied", "ProviderError", "api"]
