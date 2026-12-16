"""New pages in the Notion Mac app with its own shortcut, so nothing has to be thought about or signed in to."""
import asyncio
import re
import subprocess
import time

from pydantic import BaseModel, Field

from app.computer.adapters import adapter, with_access
from app.computer.sites import _END, _START
from app.core.config import IS_MAC
from app.security.gateway import Assessment, Context, Tool, gateway
from app.security.secrets import contains_secret

_WANT = re.compile(_START + r"(?:and\s+)?(?:(?:open|go to|in)\s+(?:the\s+)?notions?\W+(?:and\W+|then\W+)*)?(?:create|make|add|open|start)\s+(?:a\s+|an\s+|the\s+)?(?:new\s+|another\s+|empty\s+)?page"
                   r"(?:\s+(?:in|on)\s+(?:the\s+|my\s+)?notions?)?(?:\s+(?:called|named|titled|with the title)\s+(?P<title>.+?))?"
                   r"(?:\W+and\s+(?:write|type)\s+(?P<text>.+?))?" + _END, re.IGNORECASE)


class PageArgs(BaseModel):
    title: str = Field("", max_length=200)
    text: str = Field("", max_length=5000, description="What to write in the page")


def parse(said: str) -> dict | None:
    match = _WANT.match(said)
    if not match or not re.search(r"\bnew\b|\bnotions?\b|\bcreate\b", said, re.IGNORECASE):
        return None
    return {"title": (match["title"] or "").strip(" ."), "text": (match["text"] or "").strip()}


def _work(args: PageArgs) -> str:
    if not adapter.permissions()["accessibility"]:
        adapter.request_permissions()
        adapter.open_url("x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_Accessibility", None)
        raise PermissionError("Turn on CY3ER CAT in the Accessibility list I opened, then ask again")
    if subprocess.run(["/usr/bin/open", "-a", "Notion"], capture_output=True, timeout=20).returncode:
        raise ValueError("The Notion app is not installed")
    end = time.monotonic() + 12
    while "Notion" not in adapter.front_app():
        if time.monotonic() > end:
            raise ValueError("Notion did not open")
        time.sleep(0.05)
    time.sleep(0.15)
    adapter.hotkey(["cmd", "n"])
    if args.title or args.text:
        time.sleep(1.2)  # the new page needs a moment before it takes text
        for part in (args.title, args.text):
            if "Notion" not in adapter.front_app():  # never type into another app
                raise ValueError("Notion lost the focus, so I stopped typing")
            if part:
                adapter.type_text(part)
            adapter.hotkey(["enter"])
    return "Created a new page in Notion" + (f" called {args.title}" if args.title else "")


def _assess(args: PageArgs, _ctx) -> Assessment:
    if not IS_MAC:
        raise PermissionError("This works only with the Notion Mac app")
    if contains_secret(args.title + args.text):
        raise PermissionError("The text appears to contain a password or key")
    return Assessment(2, "Create a new page in Notion", "notion")


async def _run(args: PageArgs, _ctx) -> str:
    return await asyncio.to_thread(with_access, _work, args)


async def create_directly(said: str, ctx: Context) -> str | None:
    if not IS_MAC or ctx.origin != "local" or not (found := parse(said)):
        return None
    ctx.reason = said[:1000]
    try:
        return f"{await gateway.execute('notion_new_page', found, ctx)}, Chief."
    except Exception as exc:
        return f"I couldn't create the page, Chief. {exc}."


def register() -> None:
    gateway.register(Tool("notion_new_page", "Create a page in the Notion app at once, optionally with a title and text. Prefer this for a simple new page", PageArgs, _assess, _run, 60))
