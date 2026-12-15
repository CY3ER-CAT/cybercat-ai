"""Start-at-login. Nothing is installed until the user turns this on."""
import plistlib
import subprocess
import sys
from pathlib import Path

from app.core.config import IS_MAC, IS_WINDOWS
from app.security import audit

LABEL = "com.cy3ercat.assistant"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _plist() -> Path:
    return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def status() -> dict:
    enabled = False
    if IS_MAC:
        enabled = _plist().exists()
    elif IS_WINDOWS:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                winreg.QueryValueEx(key, LABEL)
                enabled = True
        except FileNotFoundError:
            pass
    return {"start_at_login": enabled, "supported": IS_MAC or IS_WINDOWS}


def set_start_at_login(enabled: bool, app_path: str) -> dict:
    """`app_path` is the desktop app, which owns the tray icon and starts this backend itself."""
    if enabled and not Path(app_path).exists():
        raise ValueError("Install the desktop app first; start at login launches it")
    if IS_MAC:
        if enabled:
            _plist().parent.mkdir(exist_ok=True)
            _plist().write_bytes(plistlib.dumps({
                "Label": LABEL, "ProgramArguments": ["/usr/bin/open", "-g", "-a", app_path, "--args", "--background"],
                "RunAtLoad": True}))
        else:
            _plist().unlink(missing_ok=True)
            subprocess.run(["/bin/launchctl", "remove", LABEL], capture_output=True)
    elif IS_WINDOWS:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, LABEL, 0, winreg.REG_SZ, f'"{app_path}" --background')
            else:
                try:
                    winreg.DeleteValue(key, LABEL)
                except FileNotFoundError:
                    pass
    else:
        raise ValueError(f"Not supported on {sys.platform}")
    audit.record("service.start_at_login", enabled=enabled)
    return status()
