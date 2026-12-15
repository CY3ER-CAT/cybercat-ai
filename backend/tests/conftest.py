import pytest

from app.database import session
from app.security import paths
from app.security.gateway import gateway


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """Every test gets its own home folder and database. Real user data is never touched."""
    root = tmp_path / "home"
    root.mkdir()
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("USERPROFILE", str(root))  # Windows
    monkeypatch.setenv("CY3ER_HOME", str(tmp_path / "data"))
    session.init_db()
    gateway.tools.clear()
    gateway.stopped = False
    from app.development import files, terminal
    files.register()
    terminal.register()
    return root.resolve()


@pytest.fixture
def ws(home):
    return paths.workspace()
