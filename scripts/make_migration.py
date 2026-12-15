"""Usage (from backend/): uv run python ../scripts/make_migration.py "message" """
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(root))
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402

cfg = Config()
cfg.set_main_option("script_location", str(root / "app/database/migrations"))
with tempfile.TemporaryDirectory() as tmp:
    with create_engine(f"sqlite:///{tmp}/m.db").begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
        command.revision(cfg, sys.argv[1], autogenerate=True)
