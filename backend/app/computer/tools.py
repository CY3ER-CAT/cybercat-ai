import asyncio
import json
import tempfile
from pathlib import Path
from typing import Literal

import psutil
from pydantic import BaseModel, Field

from app.computer.adapters import adapter
from app.security.gateway import Assessment, Context, Tool, gateway

# Programs that can run arbitrary commands or change security settings need a fresh decision every time.
SENSITIVE_APPS = {"terminal", "iterm", "iterm2", "warp", "ghostty", "kitty", "system settings", "system preferences",
                  "keychain access", "passwords", "1password", "bitwarden", "script editor", "automator", "disk utility",
                  "cmd", "powershell", "windows terminal", "regedit", "cy3er cat"}


class Empty(BaseModel):
    pass


class AppArgs(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class ClickArgs(BaseModel):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    button: Literal["left", "right"] = "left"
    count: int = Field(1, ge=1, le=2)
    label: str = Field(description="What is at this position, so Chief can verify it")


class DragArgs(BaseModel):
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    to_x: int = Field(ge=0)
    to_y: int = Field(ge=0)


class ScrollArgs(BaseModel):
    lines: int = Field(ge=-50, le=50, description="Positive scrolls up")


class TypeArgs(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


class HotkeyArgs(BaseModel):
    keys: list[str] = Field(min_length=1, max_length=4, description='e.g. ["cmd", "s"]')


def capture() -> tuple[bytes, list[dict]]:
    """Take a screenshot, read its text, and leave nothing on disk."""
    with tempfile.TemporaryDirectory(prefix="cy3er-shot-") as folder:
        path = Path(folder) / "screen.png"
        adapter.screenshot(path)
        try:
            words = adapter.ocr(path)
        except RuntimeError:
            words = []
        return path.read_bytes(), words


def _input(level_action):
    """Confirmed when it could send, delete, pay or the like, when it is unclear what would be pressed, and always from a phone."""
    def assess(args, ctx: Context) -> Assessment:
        from app.computer import hands  # imported late: it uses this module
        front = adapter.front_app()
        level = 5 if front.lower() in SENSITIVE_APPS else 2 if ctx.origin == "local" and hands.harmless(args, front) else 3
        return Assessment(level, f"{level_action(args)} in {front or 'the front app'}", front, always_ask=level > 2)
    return assess


def _simple(level, action):
    return lambda args, _ctx: Assessment(level, action(args), getattr(args, "name", ""))


def _assess_open(args: AppArgs, ctx) -> Assessment:
    if "/" in args.name or "\\" in args.name:
        raise PermissionError("Give an application name, not a path")
    sensitive = args.name.lower().removesuffix(".app") in SENSITIVE_APPS
    ask = sensitive and ctx.origin != "local"  # opening changes nothing; what is done inside is confirmed
    return Assessment(3 if ask else 2, f"Open {args.name}", args.name, always_ask=ask)


def _assess_quit(args: AppArgs, ctx) -> Assessment:
    ask = ctx.origin != "local" or args.name.lower().removesuffix(".app") in SENSITIVE_APPS  # other apps offer to save by themselves
    return Assessment(3, f"Quit {args.name}", args.name, trusted=not ask, always_ask=ask)


def _assess_screen(_args, ctx) -> Assessment:
    return Assessment(2, "Capture and read the screen", always_ask=ctx.origin != "local" or adapter.front_app().lower() in SENSITIVE_APPS)


def _call(fn):
    async def run(args, _ctx) -> str:
        result = await asyncio.to_thread(fn, args)
        return "Done" if result is None else result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    return run


def system_status(_args=None) -> dict:
    disk, memory = psutil.disk_usage(str(Path.home())), psutil.virtual_memory()
    battery = psutil.sensors_battery()
    return {"cpu": psutil.cpu_percent(interval=0.15), "memory": memory.percent, "memory_total": memory.total,
            "storage": disk.percent, "storage_free": disk.free, "battery": battery.percent if battery else None}


def processes(_args) -> list[dict]:
    rows = [p.info for p in psutil.process_iter(["pid", "name", "memory_percent"])]
    rows.sort(key=lambda p: -(p["memory_percent"] or 0))
    return [{**p, "memory_percent": round(p["memory_percent"] or 0, 1)} for p in rows[:30]]


def register() -> None:
    a = adapter
    for spec in [
        Tool("system_status", "CPU, memory, storage and battery", Empty, _simple(1, lambda _: "Read system status"), _call(system_status)),
        Tool("list_processes", "Running processes by memory use", Empty, _simple(1, lambda _: "List processes"), _call(processes)),
        Tool("list_windows", "Open windows", Empty, _simple(1, lambda _: "List windows"), _call(lambda _: a.windows())),
        Tool("open_app", "Open or switch to an application. For websites such as YouTube use open_website", AppArgs, _assess_open, _call(lambda x: a.open_app(x.name))),
        Tool("quit_app", "Politely quit an application", AppArgs, _assess_quit, _call(lambda x: a.quit_app(x.name))),
        Tool("read_window", "Labelled buttons, fields and text of the front window with click positions", Empty,
             _simple(2, lambda _: "Read the front window"), _call(lambda _: a.ui_tree())),
        Tool("read_screen", "Screenshot the screen and return its text with positions. Use when read_window is not enough",
             Empty, _assess_screen, _call(lambda _: capture()[1])),
        Tool("click", "Click a screen position", ClickArgs, _input(lambda x: f"Click '{x.label}' at {x.x},{x.y}"),
             _call(lambda x: a.click(x.x, x.y, x.button, x.count))),
        Tool("drag", "Drag between two positions", DragArgs, _input(lambda x: f"Drag {x.x},{x.y} to {x.to_x},{x.to_y}"),
             _call(lambda x: a.drag(x.x, x.y, x.to_x, x.to_y))),
        Tool("scroll", "Scroll the front window", ScrollArgs, _simple(2, lambda x: f"Scroll {x.lines} lines"), _call(lambda x: a.scroll(x.lines))),
        Tool("type_text", "Type into the focused field", TypeArgs, _input(lambda x: f"Type {x.text!r}"), _call(lambda x: a.type_text(x.text))),
        Tool("hotkey", "Press a keyboard shortcut", HotkeyArgs, _input(lambda x: f"Press {'+'.join(x.keys)}"), _call(lambda x: a.hotkey(x.keys))),
    ]:
        gateway.register(spec)
