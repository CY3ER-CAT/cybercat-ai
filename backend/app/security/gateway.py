"""The single path through which any tool runs.

Policy: level 1-2 run directly, level 3 runs directly only in a trusted folder, and level 4-5 always
need a human decision. An approval is bound to a digest of the exact tool and arguments and is used once.
"""
import asyncio
import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, ValidationError
from sqlalchemy import update

from app.core.events import bus
from app.database.models import ApprovalRequest, ToolExecution, now
from app.database.session import db, get_pref, set_pref
from app.security import audit
from app.security.secrets import redact

APPROVAL_TIMEOUT = 600
MAX_OUTPUT = 20_000


class Denied(Exception):
    """Raised when policy, the user, or an emergency stop blocks an action."""


@dataclass
class Assessment:
    level: int
    action: str
    target: str = ""
    files: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    preview: str = ""
    expected: str = ""
    trusted: bool = False  # only relevant to level 3
    always_ask: bool = False


@dataclass
class Context:
    origin: str = "local"  # "local" or a remote device id
    max_level: int = 5
    task_id: str | None = None
    reason: str = ""
    known_urls: set[str] = field(default_factory=set)
    depth: int = 0


@dataclass
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    assess: Callable[[BaseModel, Context], Assessment]
    run: Callable[[BaseModel, Context], Awaitable[str]]
    timeout: float = 120

    def schema(self) -> dict:
        schema = self.args.model_json_schema()
        schema.pop("title", None)
        return {"name": self.name, "description": self.description, "parameters": schema}


class Gateway:
    def __init__(self) -> None:
        self.tools: dict[str, Tool] = {}
        self.stopped = False
        self._waiting: dict[str, asyncio.Future] = {}
        self._running: set[asyncio.Task] = set()

    @property
    def waiting(self) -> bool:
        """True while Chief is being asked about something."""
        return bool(self._waiting)

    @property
    def working(self) -> bool:
        return bool(self._running)

    def register(self, tool: Tool) -> None:
        if tool.name in self.tools:
            raise ValueError(f"duplicate tool {tool.name}")
        self.tools[tool.name] = tool

    @staticmethod
    def digest(tool: str, args: BaseModel) -> str:
        return hashlib.sha256(json.dumps([tool, args.model_dump(mode="json")], sort_keys=True).encode()).hexdigest()

    async def execute(self, name: str, raw_args: dict, ctx: Context) -> str:
        if self.stopped:
            raise Denied("Emergency STOP is active")
        tool = self.tools.get(name)
        if tool is None:
            raise Denied(f"Unknown tool: {name}")
        try:
            args = tool.args.model_validate(raw_args)
        except ValidationError as exc:
            raise Denied(f"Invalid arguments: {exc.errors(include_url=False, include_input=False)}") from exc
        try:
            plan = tool.assess(args, ctx)
        except PermissionError as exc:
            audit.record("tool.blocked", ctx.origin, tool=name, reason=str(exc))
            raise Denied(str(exc)) from exc
        if plan.level > ctx.max_level:
            audit.record("tool.blocked", ctx.origin, tool=name, level=plan.level, cap=ctx.max_level)
            raise Denied(f"Needs level {plan.level} but this session is limited to level {ctx.max_level}")
        if plan.level >= 4 or plan.always_ask or (plan.level == 3 and not plan.trusted):
            await self._ask(tool, args, plan, ctx)
            # The world may have changed while waiting: re-check the same arguments.
            try:
                if tool.assess(args, ctx).level > plan.level:
                    raise Denied("Risk increased while waiting for approval. Ask again.")
            except PermissionError as exc:
                raise Denied(str(exc)) from exc
        if self.stopped:
            raise Denied("Emergency STOP is active")
        return await self._run(tool, args, plan, ctx)

    async def _ask(self, tool: Tool, args: BaseModel, plan: Assessment, ctx: Context) -> None:
        digest = self.digest(tool.name, args)
        with db() as s:
            row = ApprovalRequest(
                tool=tool.name, digest=digest, level=plan.level, action=redact(plan.action), target=plan.target,
                files=plan.files, commands=redact(plan.commands), preview=redact(plan.preview)[:MAX_OUTPUT],
                expected=plan.expected, reason=redact(ctx.reason), origin=ctx.origin)
            s.add(row)
        future = asyncio.get_running_loop().create_future()
        self._waiting[row.id] = future
        audit.record("approval.requested", ctx.origin, id=row.id, tool=tool.name, level=plan.level)
        bus.publish("approval", approval=row.as_dict())
        status = "cancelled"
        try:
            status = await asyncio.wait_for(future, APPROVAL_TIMEOUT)
        except TimeoutError:
            status = "expired"
        finally:
            self._waiting.pop(row.id, None)
            if status in {"expired", "cancelled"}:
                with db() as s:
                    s.execute(update(ApprovalRequest).where(
                        ApprovalRequest.id == row.id, ApprovalRequest.status == "pending").values(status=status))
                bus.publish("approval_resolved", id=row.id, status=status)
        if status != "approved":
            raise Denied(f"Approval {status}")
        with db() as s:  # single use
            used = s.execute(update(ApprovalRequest).where(
                ApprovalRequest.id == row.id, ApprovalRequest.status == "approved",
                ApprovalRequest.digest == self.digest(tool.name, args)).values(status="used")).rowcount
        if used != 1:
            raise Denied("Approval does not match this action")

    def decide(self, approval_id: str, approve: bool, actor: str = "local", max_level: int = 5) -> None:
        future = self._waiting.get(approval_id)
        with db() as s:
            row = s.get(ApprovalRequest, approval_id)
            if row is None or row.status != "pending" or future is None or future.done():
                raise Denied("This approval is no longer pending")
            if approve and row.level > max_level:
                raise Denied(f"This device cannot approve level {row.level} actions")
            row.status = "approved" if approve else "rejected"
            row.decided_by, row.decided_at = actor, now()
            status = row.status
        audit.record(f"approval.{status}", actor, id=approval_id)
        future.set_result(status)
        bus.publish("approval_resolved", id=approval_id, status=status)

    async def _run(self, tool: Tool, args: BaseModel, plan: Assessment, ctx: Context) -> str:
        started, status, output = time.monotonic(), "error", ""
        task = asyncio.ensure_future(tool.run(args, ctx))
        self._running.add(task)
        bus.publish("tool", tool=tool.name, status="running", action=redact(plan.action), task_id=ctx.task_id)
        try:
            output = redact(str(await asyncio.wait_for(task, tool.timeout)))[:MAX_OUTPUT]
            status = "ok"
            return output
        except asyncio.CancelledError:
            status = "cancelled"
            if self.stopped:
                raise Denied("Emergency STOP is active") from None
            raise
        except TimeoutError:
            output = f"Timed out after {tool.timeout:.0f}s"
            raise RuntimeError(output) from None
        except Exception as exc:
            output = redact(str(exc))
            raise
        finally:
            self._running.discard(task)
            with db() as s:
                s.add(ToolExecution(task_id=ctx.task_id, tool=tool.name, level=plan.level, status=status,
                                    args=redact(args.model_dump(mode="json")), output=output,
                                    duration_ms=int((time.monotonic() - started) * 1000)))
            audit.record("tool.run", ctx.origin, tool=tool.name, level=plan.level, status=status, target=plan.target)
            bus.publish("tool", tool=tool.name, status=status, action=redact(plan.action), task_id=ctx.task_id)

    def stop(self, actor: str = "local") -> None:
        self.stopped = True
        for future in list(self._waiting.values()):
            if not future.done():
                future.set_result("cancelled")
        for task in list(self._running):
            task.cancel()
        set_pref("stopped", True)
        audit.record("emergency.stop", actor)
        bus.publish("stopped", value=True)

    def restore(self) -> None:
        """A stop holds across restarts until someone resumes at the computer."""
        self.stopped = bool(get_pref("stopped", False))

    def resume(self) -> None:
        self.stopped = False
        set_pref("stopped", False)
        audit.record("emergency.resume")
        bus.publish("stopped", value=False)


gateway = Gateway()
