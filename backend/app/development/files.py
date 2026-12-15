import asyncio
import difflib
import os
import shutil
from pathlib import Path

from pydantic import BaseModel, Field
from send2trash import send2trash

from app.core.config import data_dir
from app.database.models import new_id
from app.security import paths
from app.security.gateway import Assessment, Context, Tool, gateway

MAX_READ = 1_000_000
SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "target", ".next"}


class PathArg(BaseModel):
    path: str = Field(description="Absolute path, or relative to the workspace")


class SearchArgs(PathArg):
    query: str = Field(min_length=1, description="Text to find in file names and contents")


class WriteArgs(PathArg):
    content: str


class EditArgs(PathArg):
    old: str = Field(min_length=1, description="Exact text to replace; must occur once")
    new: str


class MoveArgs(BaseModel):
    source: str
    destination: str


def _read(path: Path) -> str:
    if path.stat().st_size > MAX_READ:
        raise ValueError("File is larger than 1 MB")
    return path.read_text(encoding="utf-8")


def _diff(path: Path, new: str) -> str:
    old = _read(path) if path.is_file() else ""
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), str(path), str(path)))


def _backup(path: Path) -> None:
    if path.is_file():
        folder = data_dir() / "file-backups" / new_id()
        folder.mkdir(parents=True, mode=0o700)
        shutil.copy2(path, folder / path.name)
        (folder / "origin.txt").write_text(str(path))


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _backup(path)
    temp = path.with_name(f".{path.name}.{new_id()[:8]}")
    try:
        temp.write_text(content, encoding="utf-8")
        if path.exists():
            shutil.copymode(path, temp)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _edited(args: EditArgs, path: Path) -> str:
    text = _read(path)
    if text.count(args.old) != 1:
        raise ValueError(f"'old' must occur exactly once, found {text.count(args.old)}")
    return text.replace(args.old, args.new)


def _reads(verb: str):
    def assess(args, _ctx: Context) -> Assessment:
        path, _ = paths.check(args.path)
        return Assessment(1, f"{verb} {path}", str(path))
    return assess


async def list_files(args: PathArg, _ctx) -> str:
    path, _ = paths.check(args.path)
    rows = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    return "\n".join(p.name + ("/" if p.is_dir() else "") for p in rows[:500]) or "(empty)"


async def read_file(args: PathArg, _ctx) -> str:
    return _read(paths.check(args.path)[0])


def _search(root: Path, query: str) -> str:
    hits, needle = [], query.lower()
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP]
        for name in files:
            path = Path(folder, name)
            if paths.is_secret(path) or path.is_symlink():
                continue
            if needle in name.lower():
                hits.append(str(path))
            try:
                for number, line in enumerate(_read(path).splitlines(), 1):
                    if needle in line.lower():
                        hits.append(f"{path}:{number}: {line.strip()[:200]}")
            except (ValueError, OSError):
                pass
            if len(hits) >= 100:
                return "\n".join(hits[:100]) + "\n(more results omitted)"
    return "\n".join(hits) or "No matches"


async def search_files(args: SearchArgs, _ctx) -> str:
    return await asyncio.to_thread(_search, paths.check(args.path)[0], args.query)


def assess_write(args: WriteArgs, _ctx) -> Assessment:
    path, trusted = paths.check(args.path, write=True)
    return Assessment(3, f"{'Overwrite' if path.exists() else 'Create'} {path}", str(path), [str(path)],
                      preview=_diff(path, args.content), expected="File saved; the previous version is backed up",
                      trusted=trusted)


async def write_file(args: WriteArgs, _ctx) -> str:
    path, _ = paths.check(args.path, write=True)
    _atomic_write(path, args.content)
    return f"Wrote {len(args.content)} characters to {path}"


def assess_edit(args: EditArgs, _ctx) -> Assessment:
    path, trusted = paths.check(args.path, write=True)
    try:
        preview = _diff(path, _edited(args, path))
    except (ValueError, OSError) as exc:
        preview = f"This edit will fail: {exc}"
    return Assessment(3, f"Edit {path}", str(path), [str(path)], preview=preview,
                      expected="File updated; the previous version is backed up", trusted=trusted)


async def edit_file(args: EditArgs, _ctx) -> str:
    path, _ = paths.check(args.path, write=True)
    new = _edited(args, path)
    diff = _diff(path, new)
    _atomic_write(path, new)
    return diff


def assess_mkdir(args: PathArg, _ctx) -> Assessment:
    path, trusted = paths.check(args.path, write=True)
    return Assessment(3, f"Create folder {path}", str(path), [str(path)], trusted=trusted)


async def make_dir(args: PathArg, _ctx) -> str:
    path, _ = paths.check(args.path, write=True)
    path.mkdir(parents=True, exist_ok=True)
    return f"Created {path}"


def assess_move(args: MoveArgs, _ctx) -> Assessment:
    source, a = paths.check(args.source, write=True)
    dest, b = paths.check(args.destination, write=True)
    return Assessment(3, f"Move {source} to {dest}", str(dest), [str(source), str(dest)], trusted=a and b)


async def move_file(args: MoveArgs, _ctx) -> str:
    source, dest = paths.check(args.source, write=True)[0], paths.check(args.destination, write=True)[0]
    if any(source == root for root, _ in paths.roots()):
        raise ValueError("Cannot move a project root")
    if dest.exists():
        raise ValueError(f"{dest} already exists")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(source, dest)
    return f"Moved to {dest}"


def assess_trash(args: PathArg, _ctx) -> Assessment:
    path, _ = paths.check(args.path, write=True)
    if any(path == root for root, _ in paths.roots()):
        raise paths.PathDenied("Cannot delete a project root")
    return Assessment(5, f"Move {path} to the Trash", str(path), [str(path)], expected="Recoverable from the Trash")


async def trash(args: PathArg, _ctx) -> str:
    path, _ = paths.check(args.path, write=True)
    await asyncio.to_thread(send2trash, str(path))
    return f"Moved {path} to the Trash"


def register() -> None:
    for spec in [
        Tool("list_files", "List a folder", PathArg, _reads("List"), list_files),
        Tool("read_file", "Read a text file", PathArg, _reads("Read"), read_file),
        Tool("search_files", "Search names and contents under a folder", SearchArgs, _reads("Search"), search_files),
        Tool("write_file", "Create or replace a text file", WriteArgs, assess_write, write_file),
        Tool("edit_file", "Replace one exact piece of text in a file", EditArgs, assess_edit, edit_file),
        Tool("make_folder", "Create a folder", PathArg, assess_mkdir, make_dir),
        Tool("move_file", "Move or rename a file or folder", MoveArgs, assess_move, move_file),
        Tool("trash", "Move a file or folder to the Trash", PathArg, assess_trash, trash),
    ]:
        gateway.register(spec)
