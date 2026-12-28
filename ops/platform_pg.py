"""Initialize the local control database, retaining any existing SQLite file."""

import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from sqlalchemy import create_engine, func, inspect, select

backend = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(backend))
from app.db import Base  # noqa: E402

data = backend / ".atoms"
url = dotenv_values(data / ".env.postgres")["PLATFORM_URL"]
os.environ["DATABASE_URL"] = url
cfg = Config(str(backend / "alembic.ini"))
cfg.set_main_option("script_location", str(backend / "migrations"))
command.upgrade(cfg, "head")
source = data / "platform.sqlite3"
flag = data / "platform-pg.enabled"
if source.exists() and not flag.exists():
    local = create_engine("sqlite:///" + source.as_posix())
    target = create_engine(url, hide_parameters=True)
    with local.connect() as old, target.begin() as new:
        for table in Base.metadata.sorted_tables:
            if not inspect(old).has_table(table.name):
                continue
            if new.scalar(select(func.count()).select_from(table)):
                raise RuntimeError(
                    "Existing PostgreSQL project detected. Preserving both databases."
                )
            records = old.execute(select(table)).mappings().all()
            if records:
                new.execute(table.insert(), [dict(x) for x in records])
            if len(records) != new.scalar(select(func.count()).select_from(table)):
                raise RuntimeError("Record count mismatch")
            print(table.name, len(records))
flag.touch()
