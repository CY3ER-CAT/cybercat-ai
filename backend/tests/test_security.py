import asyncio
import sys

import pytest
from sqlalchemy import select, text

from app.database.models import ApprovalRequest, AuditLog, Project
from app.database.session import backup, db
from app.development.terminal import classify
from app.security import audit, paths
from app.security.gateway import Context, Denied, gateway
from app.security.secrets import contains_secret, redact

mac = pytest.mark.skipif(sys.platform != "darwin", reason="macOS sandbox")


async def pending():
    for _ in range(200):
        with db() as s:
            row = s.scalar(select(ApprovalRequest).where(ApprovalRequest.status == "pending"))
        if row:
            return row
        await asyncio.sleep(0.01)
    raise AssertionError("no approval was requested")


def add_project(path, trusted=False):
    path.mkdir(exist_ok=True)
    with db() as s:
        s.add(Project(name=path.name, path=str(path), trusted=trusted))


async def test_write_read_edit_in_workspace(ws):
    ctx = Context()
    await gateway.execute("write_file", {"path": "a/x.txt", "content": "hello chief"}, ctx)
    await gateway.execute("edit_file", {"path": "a/x.txt", "old": "chief", "new": "Chief"}, ctx)
    assert await gateway.execute("read_file", {"path": "a/x.txt"}, ctx) == "hello Chief"


@pytest.mark.parametrize("path", ["/etc/passwd", "../outside.txt", "~/.ssh/id_rsa", ".env", "a/credentials.toml"])
async def test_paths_outside_boundary_are_denied(ws, path):
    with pytest.raises(Denied):
        await gateway.execute("read_file", {"path": path}, Context())


async def test_symlink_escape_is_denied(ws, home):
    (home / "private.txt").write_text("x")
    (ws / "link").symlink_to(home / "private.txt")
    with pytest.raises(Denied):
        await gateway.execute("read_file", {"path": "link"}, Context())


async def test_cannot_modify_own_source_even_if_registered(home):
    with db() as s:
        s.add(Project(name="self", path=str(paths.APP_ROOT), trusted=True))
    with pytest.raises(Denied, match="own source"):
        await gateway.execute("write_file", {"path": str(paths.APP_ROOT / "x.py"), "content": ""}, Context())


def test_broad_project_roots_are_refused(home):
    for bad in [home, home.parent, "/"]:
        with pytest.raises(paths.PathDenied):
            paths.validate_project_root(str(bad))


async def test_untrusted_project_needs_approval_and_it_is_single_use(home):
    add_project(home / "proj")
    args = {"path": str(home / "proj/f.txt"), "content": "v1"}
    task = asyncio.create_task(gateway.execute("write_file", args, Context()))
    row = await pending()
    assert not (home / "proj/f.txt").exists()
    gateway.decide(row.id, True)
    await task
    assert (home / "proj/f.txt").read_text() == "v1"
    with pytest.raises(Denied):
        gateway.decide(row.id, True)
    again = asyncio.create_task(gateway.execute("write_file", args, Context()))
    assert (await pending()).id != row.id
    gateway.decide((await pending()).id, False)
    with pytest.raises(Denied, match="rejected"):
        await again


async def test_level_caps_apply_to_running_and_approving(ws):
    with pytest.raises(Denied, match="limited to level 1"):
        await gateway.execute("write_file", {"path": "x", "content": ""}, Context(max_level=1))
    (ws / "x").write_text("keep")
    task = asyncio.create_task(gateway.execute("trash", {"path": "x"}, Context()))
    row = await pending()
    with pytest.raises(Denied, match="cannot approve"):
        gateway.decide(row.id, True, actor="phone", max_level=3)
    gateway.decide(row.id, False)
    with pytest.raises(Denied):
        await task
    assert (ws / "x").exists()


async def test_emergency_stop_cancels_waiting_and_blocks_new(ws):
    (ws / "x").write_text("keep")
    task = asyncio.create_task(gateway.execute("trash", {"path": "x"}, Context()))
    await pending()
    gateway.stop()
    with pytest.raises(Denied):
        await task
    with pytest.raises(Denied, match="STOP"):
        await gateway.execute("list_files", {"path": "."}, Context())


def test_stop_survives_a_restart():
    gateway.stop()
    gateway.stopped = False  # what a new process starts with
    gateway.restore()
    assert gateway.stopped
    gateway.resume()
    gateway.restore()
    assert not gateway.stopped


@pytest.mark.parametrize("argv,level", [
    (["git", "status"], 2), (["git", "push"], 4), (["git", "reset", "--hard"], 5), (["sudo", "ls"], 5),
    (["rm", "-rf", "x"], 5), (["bash", "-c", "ls"], 5), (["/bin/rm", "x"], 5), (["npm", "publish"], 4),
    (["python", "x.py"], 3), (["./run.sh"], 3), (["curl", "http://x"], 4), (["pytest"], 2),
    (["git", "diff", "--output=/tmp/x"], 3), (["git", "-c", "alias.x=!sh", "x"], 3),
])
def test_command_classification(argv, level):
    assert classify(argv)[0] == level


async def test_untrusted_project_tests_need_approval(home):
    add_project(home / "proj")
    task = asyncio.create_task(gateway.execute("run_command", {"command": ["pytest"], "cwd": str(home / "proj")}, Context()))
    assert (await pending()).level == 3
    task.cancel()


@mac
async def test_sandbox_confines_commands(ws, home):
    code = "\n".join([
        "import socket,pathlib", "pathlib.Path('ok.txt').write_text('1')",
        "def t(f):\n  try: f(); print('ALLOWED')\n  except OSError: print('blocked')",
        f"t(lambda: pathlib.Path({str(home / 'evil.txt')!r}).write_text('1'))",
        f"t(lambda: pathlib.Path({str(home.parent / 'data/cy3er.db')!r}).read_bytes())",
        "t(lambda: socket.create_connection(('127.0.0.1', 8737), 1))"])
    (ws / "p.py").write_text(code)
    out = await gateway.execute("run_command", {"command": ["python3", "p.py"], "cwd": str(ws)}, Context())
    assert out.startswith("exit code 0"), out
    assert (ws / "ok.txt").exists() and out.count("blocked") == 3 and "ALLOWED" not in out
    assert not (home / "evil.txt").exists()


@mac
async def test_stop_kills_running_command(ws):
    (ws / "s.py").write_text("import time,pathlib\ntime.sleep(2)\npathlib.Path('late').touch()")
    task = asyncio.create_task(gateway.execute("run_command", {"command": ["python3", "s.py"], "cwd": str(ws)}, Context()))
    await asyncio.sleep(0.7)
    gateway.stop()
    with pytest.raises(Denied):
        await task
    await asyncio.sleep(2)
    assert not (ws / "late").exists()


async def test_audit_chain_detects_tampering(ws):
    await gateway.execute("list_files", {"path": "."}, Context())
    audit.record("second")
    assert audit.verify()["ok"]
    with db() as s:
        s.execute(text("update audit_logs set actor='mallory' where seq=1"))
    assert audit.verify() == {"ok": False, "broken_at": 1}


def test_secrets_are_redacted_everywhere():
    fake = "sk-" + "a1B2" * 8
    assert contains_secret(f"my key {fake}") and contains_secret("password is hunter22")
    assert fake not in str(redact({"a": [fake]}))
    assert not contains_secret("Chief prefers dark mode and Django")
    audit.record("x", note=fake)
    with db() as s:
        assert fake not in str(s.scalar(select(AuditLog)).detail)


def test_backup_is_a_usable_database():
    import sqlite3
    tables = sqlite3.connect(backup()).execute("select count(*) from sqlite_master where type='table'").fetchone()[0]
    assert tables >= 20
