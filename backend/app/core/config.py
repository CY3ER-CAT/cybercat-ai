"""Process-level configuration. User-facing settings live in the database."""
import os
import secrets
import sys
from pathlib import Path

from platformdirs import user_data_dir

VERSION = "0.1.0"
IS_MAC = sys.platform == "darwin"
IS_WINDOWS = sys.platform == "win32"


def data_dir() -> Path:
    path = Path(os.environ.get("CY3ER_HOME") or user_data_dir("CY3ER-CAT", appauthor=False))
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path.resolve()


def port() -> int:
    return int(os.environ.get("CY3ER_PORT", "8737"))


def local_token() -> str:
    """Token the desktop UI uses. Created once, readable only by the current user."""
    path = data_dir() / "local.token"
    if not path.exists():
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as handle:
            handle.write(secrets.token_urlsafe(32))
    return path.read_text().strip()
