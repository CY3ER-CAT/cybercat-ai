"""Opening an installed app straight away when Chief plainly asks for it, without asking a model."""
import difflib
import re
from pathlib import Path

from app.computer.sites import _END, _START
from app.computer.tools import SENSITIVE_APPS
from app.core.config import IS_MAC
from app.security.gateway import Context, gateway

FOLDERS = ("/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities", "~/Applications")
ALIASES = {"appletv": "tv", "vscode": "visualstudiocode", "code": "visualstudiocode", "brave": "bravebrowser", "chrome": "googlechrome",
           "edge": "microsoftedge", "word": "microsoftword", "excel": "microsoftexcel", "settings": "systemsettings", "quicktime": "quicktimeplayer"}
_OPEN = re.compile(rf"{_START}(?:i (?:told|asked|want)(?: you)? to )?(?:open(?: up)?|launch|start)\s+(?:the\s+|my\s+)?(?P<app>[\w &'-]{{2,40}}?)(?:\s+(?:in|on) (?:my |the |this )?(?:desktop|mac|macbook|computer|laptop))?{_END}", re.IGNORECASE)


def installed() -> dict[str, str]:
    """Names of installed apps by their spelling without spaces. Looked up each time, so new apps are found; it takes about 1 ms."""
    if not IS_MAC:
        return {}
    return {_plain(p.stem): p.stem for folder in FOLDERS for p in Path(folder).expanduser().glob("*.app")}


def _plain(name: str) -> str:
    return re.sub(r"[^\w]", "", name.lower())


def find(text: str) -> str | None:
    match = _OPEN.match(text)
    if not match:
        return None
    apps, spoken = installed(), _plain(match["app"])
    without = re.sub(r"app(lication)?$", "", spoken)
    for name in (spoken, without):
        if found := apps.get(ALIASES.get(name, name)):
            return found
    # Speech recognition bends names ("VARTS app" for WhatsApp). Never guess at an app that can do damage.
    safe = [key for key, name in apps.items() if name.lower() not in SENSITIVE_APPS]
    close = difflib.get_close_matches(spoken, safe, 1, 0.72) if len(spoken) >= 5 else []
    return apps[close[0]] if close else None


async def open_directly(text: str, ctx: Context) -> str | None:
    name = find(text)
    if not name:
        return None
    ctx.reason = text[:1000]
    try:
        await gateway.execute("open_app", {"name": name}, ctx)
    except Exception as exc:
        return f"I couldn't open {name}, Chief. {exc}"
    return f"Opened {name}, Chief."
