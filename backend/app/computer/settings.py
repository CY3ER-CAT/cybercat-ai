"""Opening a page of System Settings by name through its own link, which needs no permission to control the screen."""
import asyncio
import re

from pydantic import BaseModel, Field

from app.computer.adapters import adapter
from app.computer.tools import system_status
from app.core.config import IS_MAC
from app.security.gateway import Assessment, Context, Tool, gateway

_P = "com.apple.settings.PrivacySecurity.extension"
PAGES = {
    "storage": "com.apple.settings.Storage", "wi-fi": "com.apple.wifi-settings-extension", "bluetooth": "com.apple.BluetoothSettings",
    "network": "com.apple.Network-Settings.extension", "battery": "com.apple.Battery-Settings.extension", "displays": "com.apple.Displays-Settings.extension",
    "sound": "com.apple.Sound-Settings.extension", "notifications": "com.apple.Notifications-Settings.extension", "focus": "com.apple.Focus-Settings.extension",
    "keyboard": "com.apple.Keyboard-Settings.extension", "trackpad": "com.apple.Trackpad-Settings.extension", "mouse": "com.apple.Mouse-Settings.extension",
    "wallpaper": "com.apple.Wallpaper-Settings.extension", "appearance": "com.apple.Appearance-Settings.extension", "dock": "com.apple.Desktop-Settings.extension",
    "software update": "com.apple.Software-Update-Settings.extension", "about": "com.apple.SystemProfiler.AboutExtension",
    "date and time": "com.apple.Date-Time-Settings.extension", "login items": "com.apple.LoginItems-Settings.extension", "users": "com.apple.Users-Groups-Settings.extension",
    "printers": "com.apple.Print-Scan-Settings.extension", "screen time": "com.apple.Screen-Time-Settings.extension", "sharing": "com.apple.Sharing-Settings.extension",
    "lock screen": "com.apple.Lock-Screen-Settings.extension", "touch id": "com.apple.Touch-ID-Settings.extension", "general": "com.apple.systempreferences.GeneralSettings",
    "privacy": _P, "accessibility access": f"{_P}?Privacy_Accessibility", "microphone access": f"{_P}?Privacy_Microphone",
    "screen recording access": f"{_P}?Privacy_ScreenCapture", "automation access": f"{_P}?Privacy_Automation",
}
ALSO = {"wifi": "wi-fi", "wi fi": "wi-fi", "internet": "wi-fi", "display": "displays", "screen": "displays", "brightness": "displays", "volume": "sound", "notification": "notifications",
        "dark mode": "appearance", "update": "software update", "updates": "software update", "time": "date and time", "date": "date and time", "printer": "printers",
        "password": "users", "accessibility": "accessibility access", "accessibility permission": "accessibility access", "microphone": "microphone access",
        "screen recording": "screen recording access", "automation": "automation access", "privacy and security": "privacy", "security": "privacy"}
_NAMES = re.compile(r"\b(" + "|".join(sorted(map(re.escape, [*PAGES, *ALSO]), key=len, reverse=True)) + r")\b")
_FILLER = set(["open", "up", "launch", "go", "to", "the", "a", "my", "in", "on", "of", "and", "then", "now", "please", "chief", "bro", "hey", "ok", "okay", "so", "just", "can", "could", "you", "show", "me", "find", "search", "for", "type", "select", "click", "it", "page", "pane", "section", "option", "settings", "setting", "system", "preferences", "mac", "macbook", "computer", "app", "what's", "whats", "up", "into", "from", "that", "this"])
_ASKS_SPACE = re.compile(r"\b(how (?:much|many)|available|free|left|remaining|tell me)\b")
_SPACE_WORDS = set(["tell", "how", "much", "many", "available", "free", "space", "is", "are", "there", "left", "remaining", "do", "i", "have", "gb", "gigabytes", "storage"])


class PageArgs(BaseModel):
    page: str = Field(max_length=40, description=f"One of: {', '.join(PAGES)}")


def parse(text: str) -> tuple[str, bool] | None:
    """(page, whether free space was asked) for a plain request. Any word that is not understood leaves it to the assistant."""
    plain = " ".join(re.sub(r"[^\w\s'-]", " ", text.lower()).split())
    if not re.search(r"\b(open|go to|show|launch)\b", plain) or not re.search(r"\b(settings?|preferences)\b|^open (?:the |my )?storage\b", plain):
        return None
    pages = {ALSO.get(n, n) for n in _NAMES.findall(plain)}
    if len(pages) != 1:
        return None
    page = pages.pop()
    space = page == "storage" and bool(_ASKS_SPACE.search(plain))
    rest = set(_NAMES.sub(" ", plain).split()) - _FILLER - (_SPACE_WORDS if space else set())
    return None if rest else (page, space)


async def _run(args: PageArgs, _ctx) -> str:
    page = args.page.lower().strip()
    page = ALSO.get(page, page)
    await asyncio.to_thread(adapter.open_url, f"x-apple.systempreferences:{PAGES[page]}", None)
    return f"Opened {page} in Settings"


def _assess(args: PageArgs, _ctx) -> Assessment:
    page = args.page.lower().strip()
    if not IS_MAC:
        raise PermissionError("This works only on a Mac for now")
    if ALSO.get(page, page) not in PAGES:
        raise PermissionError(f"Unknown page. Use one of: {', '.join(PAGES)}")
    return Assessment(2, f"Open {page} in Settings", "settings")


async def open_directly(text: str, ctx: Context) -> str | None:
    if not (found := parse(text)):
        return None
    ctx.reason = text[:1000]
    try:
        reply = await gateway.execute("open_settings", {"page": found[0]}, ctx)
    except Exception as exc:
        return f"I couldn't open that page, Chief. {exc}"
    if not found[1]:
        return f"{reply}, Chief."
    disk = await asyncio.to_thread(system_status)
    return f"{reply}, Chief. You have {disk['storage_free'] / 1e9:.0f} gigabytes free."


def register() -> None:
    gateway.register(Tool("open_settings", "Open a page of System Settings directly. No permission or clicking is needed. It only opens the page", PageArgs, _assess, _run, 30))
