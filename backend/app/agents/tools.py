"""Tools for tasks, memory, research notes and delegation."""
import json
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.database.models import Project, ProjectTask, ResearchDocument
from app.database.session import db
from app.memory import service as memory
from app.security.gateway import Assessment, Context, Tool, gateway


class Empty(BaseModel):
    pass


class TaskArgs(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    project: str | None = Field(None, description="Project name, if any")
    due: datetime | None = Field(None, description="Reminder time, ISO 8601 with UTC offset")


class TaskUpdate(BaseModel):
    task_id: str
    status: Literal["todo", "doing", "blocked", "done"]


class RememberArgs(BaseModel):
    content: str
    category: Literal["personal", "project", "conversation", "technical"]


class RecallArgs(BaseModel):
    query: str


class DocArgs(BaseModel):
    title: str
    body: str = Field(description="Markdown. Separate verified findings from inference.")
    sources: list[str] = Field(description="URLs actually read")


class DelegateArgs(BaseModel):
    agent: Literal["software", "security", "research", "project", "sysadmin", "data", "devops", "finance", "productivity", "communication", "apps"]
    goal: str = Field(description="Complete, self-contained instruction")


def utc(value: datetime | None) -> datetime | None:
    return value.astimezone(UTC).replace(tzinfo=None) if value else None


def _dump(rows) -> str:
    return json.dumps(rows, ensure_ascii=False, default=str)


async def list_projects(_a, _c) -> str:
    with db() as s:
        return _dump([p.as_dict("created_at") for p in s.scalars(select(Project))])


async def list_tasks(_a, _c) -> str:
    with db() as s:
        return _dump([t.as_dict("created_at") for t in s.scalars(select(ProjectTask).where(ProjectTask.status != "done"))])


async def add_task(args: TaskArgs, _c) -> str:
    with db() as s:
        project = s.scalar(select(Project).where(Project.name == args.project)) if args.project else None
        if args.project and not project:
            raise ValueError(f"No project named {args.project}")
        row = ProjectTask(title=args.title, project_id=project.id if project else None, due_at=utc(args.due))
        s.add(row)
        s.flush()
        return f"Added task {row.id}"


async def update_task(args: TaskUpdate, _c) -> str:
    with db() as s:
        row = s.get(ProjectTask, args.task_id)
        if not row:
            raise ValueError("No such task")
        row.status = args.status
    return "Updated"


async def remember(args: RememberArgs, _c) -> str:
    return "Remembered: " + (await memory.save(args.content, args.category, source="assistant"))["content"]


async def recall(args: RecallArgs, _c) -> str:
    return _dump([{k: m[k] for k in ("content", "category")} for m in await memory.recall(args.query)]) or "Nothing stored"


async def save_research(args: DocArgs, ctx: Context) -> str:
    unknown = [u for u in args.sources if u not in ctx.known_urls]
    with db() as s:
        s.add(ResearchDocument(title=args.title, body=args.body, sources=[u for u in args.sources if u in ctx.known_urls]))
    return "Saved" + (f". Dropped sources that were never retrieved: {unknown}" if unknown else "")


async def delegate(args: DelegateArgs, ctx: Context) -> str:
    from app.agents.orchestrator import run_agent
    from app.agents.specs import AGENTS
    if ctx.depth:
        raise ValueError("A delegated agent cannot delegate again")
    child = Context(origin=ctx.origin, max_level=ctx.max_level, known_urls=ctx.known_urls, depth=ctx.depth + 1)
    return await run_agent(AGENTS[args.agent], [{"role": "user", "content": args.goal}], child, goal=args.goal)


def register() -> None:
    def level(n, text):
        return lambda args, _c: Assessment(n, text(args) if callable(text) else text)

    for t in [
        Tool("list_projects", "Registered projects with folders and stacks", Empty, level(1, "List projects"), list_projects),
        Tool("list_tasks", "Open tasks and reminders", Empty, level(1, "List tasks"), list_tasks),
        Tool("add_task", "Add a task, optionally with a reminder time", TaskArgs, level(2, lambda a: f"Add task: {a.title}"), add_task),
        Tool("update_task", "Change a task's status", TaskUpdate, level(2, "Update task"), update_task),
        Tool("remember", "Save a lasting fact or preference Chief stated. Never credentials", RememberArgs,
             level(2, lambda a: f"Remember: {a.content}"), remember),
        Tool("recall", "Search long-term memory", RecallArgs, level(1, "Search memory"), recall),
        Tool("save_research", "Save a cited research report", DocArgs, level(2, lambda a: f"Save report: {a.title}"), save_research),
        Tool("delegate", "Hand a multi-step job to a specialist agent", DelegateArgs,
             level(2, lambda a: f"Delegate to {a.agent}: {a.goal}"), delegate, 3600),
    ]:
        gateway.register(t)
