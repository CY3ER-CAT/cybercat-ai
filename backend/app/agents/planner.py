"""Bigger jobs: make a plan, carry out each step with the right agent and skill, then report honestly."""
import json
import re

from sqlalchemy import select

from app.agents.specs import AGENTS, INSIDE, LINK, Agent
from app.core.events import bus
from app.database.models import ToolExecution
from app.database.session import db
from app.intelligence import router
from app.intelligence.providers import ProviderError
from app.security.gateway import Context, gateway
from app.security.paths import workspace
from app.security.secrets import redact
from app.skills.library import RULES, library

MAX_PLAN = 5
STEP_LIMIT = 12  # tool rounds per step, so one step cannot wander off
MAX_BLOCKED = 2  # one blocked step may not matter to the rest; two mean the job is going nowhere
WORKERS = ["software", "security", "research", "sysadmin", "data", "devops", "finance", "productivity", "apps"]
_ASKED = re.compile(r"\b(plan (it|and|this|then)|make a plan|step by step|execute (it|the plan|this))\b", re.IGNORECASE)
_CHAIN = re.compile(r"\b(and then|then|after that|finally|next,)\b|\b1[.)] .*\b2[.)] ", re.IGNORECASE | re.DOTALL)
_BIG = re.compile(r"\b(build|create|develop|make|design|implement|write|set ?up|refactor|migrate|research|analy[sz]e|compare|audit|"
                  r"review|organi[sz]e|prepare|investigate|summari[sz]e|convert|translate|extract)\b", re.IGNORECASE)
_STATUS = re.compile(r"\n*\W*STATUS:\s*(DONE|BLOCKED)\b[:\s-]*(.*)\W*$", re.IGNORECASE | re.DOTALL)


_FILES = re.compile(r"\b(files?|folders?|workspace|transcript|document|notes)\b|\b[\w/-]+\.(txt|md|pdf|csv|json|html|docx?|py|js)\b", re.IGNORECASE)


def needs_plan(text: str, agent: Agent) -> bool:
    words = len(text.split())
    if agent.id == "communication" or INSIDE.search(text) or LINK.search(text):
        return False  # a few quick steps with its own tools, and each send is confirmed anyway
    if words >= 7 and _FILES.search(text) and _BIG.search(text):
        return True  # file work needs an agent with file tools, whoever the wording points to
    if _ASKED.search(text) and words >= 5:
        return True
    if agent.id not in WORKERS or agent.id in {"productivity", "finance"}:
        return False
    return bool((_CHAIN.search(text) and words >= 8) or (_BIG.search(text) and words >= 9))


def _schema(skills: list[str]) -> dict:
    return {"type": "object", "required": ["steps"], "properties": {"steps": {
        "type": "array", "minItems": 1, "maxItems": MAX_PLAN, "items": {
            "type": "object", "required": ["title", "agent", "task", "skill"], "properties": {
                "title": {"type": "string"}, "agent": {"type": "string", "enum": WORKERS}, "task": {"type": "string"},
                "skill": {"type": "string", "enum": ["none", *skills]}}}}}}


async def make_plan(text: str, history: list[dict], role: str, pinned: str | None) -> list[dict]:
    found = [s for _, s in library.search(text, 6)]
    agents = "\n".join(f"- {a}: {AGENTS[a].prompt.split('. ')[0]}" for a in WORKERS)
    guides = "\n".join(f"- {s.name}: {s.description[:160]}" for s in found) or "- none available"
    earlier = "\n".join(f"{m['role']}: {m['content'][:300]}" for m in history[-5:-1])
    prompt = (f"Plan this job for Chief in the fewest steps that do it properly (1 to {MAX_PLAN}).\n\nJob: {text}\n\n"
              f"Earlier messages:\n{earlier or 'none'}\n\nAgents:\n{agents}\n\nSkill guides (choose one only if it clearly fits the "
              f"step, otherwise \"none\"):\n{guides}\n\nRules: each task must be complete on its own and name exact files or folders. "
              f"New files go in {workspace()}. Keep writing code and testing it in the same step or the next one. Do not add steps "
              "Chief did not ask for, such as deployment or publishing. Titles are at most 6 words.\n"
              "Most jobs need 2 or 3 steps. Never make a separate step for creating a folder, choosing a design, or combining files: "
              "the software agent does all of that while writing the code. Example for a small website: 1) software writes the "
              "complete page with its styles, 2) software checks the files and fixes problems.")
    raw = await router.complete(router.candidates(role, pinned), [{"role": "user", "content": prompt}],
                                _schema([s.name for s in found]))
    names = {s.name for s in found}
    steps = []
    try:
        for item in json.loads(raw)["steps"][:MAX_PLAN]:
            if item["agent"] in WORKERS and item["task"].strip():
                steps.append({"title": redact(item["title"])[:80], "agent": item["agent"], "task": item["task"],
                              "skill": item["skill"] if item["skill"] in names else None, "status": "waiting"})
    except (ValueError, KeyError, TypeError, AttributeError):
        return []
    return steps


MAKERS = {"software", "devops", "data", "productivity"}
_MAKES = re.compile(r"\b(create|build|write|make|generate|implement|add|develop|code|fix|edit|refactor|save)\b", re.IGNORECASE)
# A check that finds nothing to fix rightly changes nothing.
_CHECKS = re.compile(r"\b(check|validat\w+|verif\w+|review|test|inspect|confirm)\b", re.IGNORECASE)
CHANGING = {"write_file", "edit_file", "move_file", "run_command"}


def nothing_saved(step: dict, task_id: str | None) -> bool:
    """Small models sometimes describe a file instead of writing it. Trust the tool log, not the claim."""
    if step["agent"] not in MAKERS or not _MAKES.search(step["title"]) or _CHECKS.search(step["title"]):
        return False
    with db() as s:
        used = set(s.scalars(select(ToolExecution.tool).where(ToolExecution.task_id == task_id, ToolExecution.status == "ok")))
    return not used & CHANGING


def parse_status(reply: str) -> tuple[bool, str, str]:
    """(finished, report without the status line, reason if blocked)"""
    match = _STATUS.search(reply)
    if not match:
        return True, reply.strip(), ""
    return match[1].upper() == "DONE", reply[: match.start()].strip(), match[2].strip()


async def run_plan(text: str, steps: list[dict], ctx: Context, *, conversation_id: str, role: str | None, pinned: str | None,
                   voice: bool) -> str:
    from app.agents.orchestrator import run_agent

    def show() -> None:
        bus.publish("plan", conversation_id=conversation_id, steps=[{k: s[k] for k in ("title", "agent", "skill", "status")} for s in steps])

    reports: list[str] = []
    for number, step in enumerate(steps, 1):
        step["status"] = "running"
        show()
        guide = f"\n\nFollow this skill guide where it helps. {RULES}\n\n{library.read(step['skill'])}" if step["skill"] else ""
        done_so_far = "\n\n".join(reports)[-6000:] or "Nothing yet."
        blocked = ""
        for _attempt in range(2):
            prompt = (f"You are doing step {number} of {len(steps)} of a larger job.\nWhole job: {text}\n\nResults of earlier steps:\n"
                      f"{done_so_far}\n\nYour step: {step['title']}\n{step['task']}"
                      + (f"\n\nYour last attempt was blocked: {blocked}. Try a different way." if blocked else "")
                      + "\n\nIf an earlier step was blocked, use your own judgement to fill the gap. Do only this step, using your tools, and check the result. Then report in under 120 words what you did, with "
                        "exact paths and real results. End with one line: STATUS: DONE, or STATUS: BLOCKED and why." + guide)
            child = Context(origin=ctx.origin, max_level=ctx.max_level, known_urls=ctx.known_urls, depth=1)
            reply = await run_agent(AGENTS[step["agent"]], [{"role": "user", "content": prompt}], child,
                                    goal=f"{text}\nStep {number}: {step['title']}", conversation_id=conversation_id, pinned=pinned, role=role, max_steps=STEP_LIMIT)
            finished, report, blocked = parse_status(reply)
            if finished and nothing_saved(step, child.task_id):
                finished, blocked = False, "you described the work but saved nothing; call write_file with the full content"
            if finished or gateway.stopped:
                break
        step["status"] = "done" if finished and not gateway.stopped else "blocked"
        reports.append(f"Step {number} ({step['title']}): {'done' if finished else 'BLOCKED: ' + blocked}\n{report[:2500]}")
        show()
        if gateway.stopped or sum(s["status"] == "blocked" for s in steps) >= MAX_BLOCKED:
            for later in steps[number:]:
                later["status"] = "skipped"
            show()
            break
    if gateway.stopped:
        return "Stopped, Chief. The plan is on hold."
    length = "two or three short spoken sentences without markdown or paths" if voice else "under 150 words"
    try:
        return await router.complete(router.candidates(role or "fast", pinned), [{"role": "user", "content":
            f"You are CY3ER CAT. Tell Chief the outcome of this job in {length}. State only what the step reports show. If a step was "
            f"blocked or untested, say so plainly first.\n\nJob: {text}\n\n" + "\n\n".join(reports)}])
    except ProviderError:
        return "\n\n".join(reports)
