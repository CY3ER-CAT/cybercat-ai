import sqlite3
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.config import data_dir
from app.database.models import UserPreference, now

Session = sessionmaker(expire_on_commit=False)
_engine = None


def init_db():
    """Open the database and apply any pending migrations."""
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = create_engine(f"sqlite:///{data_dir() / 'cy3er.db'}", connect_args={"timeout": 15})

    @event.listens_for(_engine, "connect")
    def _pragmas(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")

    Session.configure(bind=_engine)
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    with _engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    return _engine


@contextmanager
def db():
    with Session.begin() as session:
        yield session


def get_pref(key: str, default=None):
    with db() as s:
        row = s.get(UserPreference, key)
        return default if row is None else row.value


def set_pref(key: str, value) -> None:
    with db() as s:
        s.merge(UserPreference(key=key, value=value))


def backup() -> Path:
    folder = data_dir() / "backups"
    folder.mkdir(exist_ok=True, mode=0o700)
    target = folder / f"cy3er-{now():%Y%m%d-%H%M%S-%f}.db"
    source, dest = sqlite3.connect(data_dir() / "cy3er.db"), sqlite3.connect(target)
    with dest:
        source.backup(dest)
    source.close()
    dest.close()
    target.chmod(0o600)
    return target
