"""Filesystem boundary: tools may only touch registered project folders and the workspace."""
import fnmatch
from pathlib import Path

from sqlalchemy import select

from app.core.config import data_dir
from app.database.models import Project
from app.database.session import db

APP_ROOT = Path(__file__).resolve().parents[3]
SECRET_NAMES = [".env", ".env.*", "*.pem", "*.key", "*.keys", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*",
                "id_ecdsa*", "credentials", "credentials.*", ".netrc", ".npmrc", ".pypirc", "*.keychain*",
                "wallet.dat", "*.token", "token"]
SAFE_NAMES = {".env.example", ".env.sample", ".env.template"}
SECRET_DIRS = {".ssh", ".aws", ".gnupg", ".kube", ".docker", "keychains", "wallets"}


class PathDenied(PermissionError):
    pass


def workspace() -> Path:
    path = Path.home() / "CY3ER-Workspace"
    path.mkdir(exist_ok=True)
    return path.resolve()


def roots() -> list[tuple[Path, bool]]:
    """(folder, trusted) pairs. The built-in workspace is the assistant's own scratch area."""
    with db() as s:
        projects = [(Path(p.path), p.trusted) for p in s.scalars(select(Project))]
    return [(workspace(), True), *projects]


def is_secret(path: Path) -> bool:
    name = path.name.lower()
    if name not in SAFE_NAMES and any(fnmatch.fnmatch(name, pattern) for pattern in SECRET_NAMES):
        return True
    return any(part.lower() in SECRET_DIRS for part in path.parts)


def _inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def check(raw: str, write: bool = False) -> tuple[Path, bool]:
    """Resolve symlinks and '..' first, then test. Returns (real path, inside a trusted folder)."""
    path = Path(raw).expanduser()
    path = (path if path.is_absolute() else workspace() / path).resolve()
    if _inside(path, data_dir()):
        raise PathDenied("CY3ER CAT's own data folder is off limits")
    if is_secret(path):
        raise PathDenied(f"{path.name} looks like a credential file")
    if write and _inside(path, APP_ROOT):
        raise PathDenied("CY3ER CAT may not modify its own source code")
    if write and ".git" in path.parts:
        raise PathDenied("Git internals can only be changed through git commands")
    matches = [(folder, trusted) for folder, trusted in roots() if _inside(path, folder)]
    if not matches:
        raise PathDenied(f"{path} is outside the approved folders. Register it as a project first.")
    return path, max(matches, key=lambda m: len(m[0].parts))[1]


def validate_project_root(raw: str) -> Path:
    path = Path(raw).expanduser().resolve()
    if not path.is_dir():
        raise PathDenied(f"{path} is not a folder")
    home = Path.home().resolve()
    if path == home or path in home.parents or not _inside(path, home):
        raise PathDenied("Choose a specific folder inside your home directory")
    if path.parent == home and path.name in {"Library", "Documents", "Desktop", "Downloads", "Applications"}:
        raise PathDenied(f"{path.name} is too broad. Choose a project folder inside it.")
    if _inside(path, home / "Library") or is_secret(path) or _inside(data_dir(), path) or _inside(path, data_dir()):
        raise PathDenied("That folder is protected")
    return path


def inside_home(raw: str) -> bool:
    path, home = Path(raw).expanduser().resolve(), Path.home().resolve()
    return path.is_dir() and path != home and home in path.parents and not is_secret(path)
