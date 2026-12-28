"""Opt in with ATOMS_LINUX_TESTS=1. Every test operates on private disposable data."""

import os

import pytest

from app.config import Settings
from app.executor import execute
from app.runtime import BuildError
from app.workspace import assemble

pytestmark = pytest.mark.skipif(
    os.getenv("ATOMS_LINUX_TESTS") != "1", reason="Requires prepared isolated Linux runtime"
)


def test_application_migration_recovery(tmp_path):
    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    files = assemble(["collection"])
    db = execute(cfg, files, "upgrade", baseline={})

    def invoke(app, state, method="GET", body=None):
        return execute(
            cfg,
            app,
            "invoke",
            snapshot=state["snapshot"],
            request={"method": method, "path": "entries", "body": body},
            reads=["health"] if method == "GET" else [],
        )

    first = invoke(files, db, "POST", dict(title="old"))
    updated = invoke(files, first, "POST", dict(title="during QA"))
    new = dict(files)
    change = "backend/migrations/versions/priority.py"
    new["backend/app/collection.py"] = new["backend/app/collection.py"].replace(
        "notes:Mapped[str]",
        "notes:Mapped[str]\n    priority:Mapped[int]=mapped_column(server_default='0')",
    )
    new[change] = """from alembic import op
import sqlalchemy as sa
revision="priority"
down_revision="list_v1"
def upgrade():
    op.add_column("entries",sa.Column("priority",sa.Integer(),nullable=False,server_default="0"))
def downgrade():
    op.drop_column("entries","priority")
"""
    upgraded = execute(cfg, new, "upgrade", baseline=db["schema"], snapshot=updated["snapshot"])
    assert upgraded["preservedRows"] == 2 and "entries" in upgraded["verifiedTables"]
    destructive = {
        **new,
        change: new[change].replace(
            "def upgrade():",
            "def upgrade():\n    op.execute(\"UPDATE entries SET title='corrupted'\")",
        ),
    }
    with pytest.raises(BuildError, match="Migration changed or removed"):
        execute(cfg, destructive, "upgrade", baseline=db["schema"], snapshot=updated["snapshot"])
    current = invoke(new, upgraded)
    assert current["reads"][0]["data"]["ok"]
    assert [(row["title"], row["priority"]) for row in current["data"]] == [
        ("old", 0),
        ("during QA", 0),
    ]
    restored = execute(
        cfg,
        files,
        "upgrade",
        baseline=upgraded["schema"],
        snapshot=upgraded["snapshot"],
        restore=True,
    )
    with pytest.raises(BuildError, match="historical column type"):
        mismatch = dict(files)
        mismatch["backend/app/collection.py"] = mismatch["backend/app/collection.py"].replace(
            "notes:Mapped[str]", "notes:Mapped[int]"
        )
        execute(
            cfg,
            mismatch,
            "upgrade",
            baseline=upgraded["schema"],
            snapshot=upgraded["snapshot"],
            restore=True,
        )
    latest = invoke(files, restored, "POST", dict(title="legacy"))
    assert len(invoke(files, latest)["data"]) == 3
    broken = {**new, change: new[change].replace(',server_default="0"', "")}
    with pytest.raises(BuildError):
        execute(cfg, broken, "upgrade", baseline=db["schema"], snapshot=updated["snapshot"])
    assert len(invoke(files, updated)["data"]) == 2


def test_immutable_visual_edit(tmp_path):
    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    files = assemble([])
    path = "frontend/src/App.tsx"
    files[path] = "export default function App(){return <h1>商品</h1>}"
    selection = dict(
        file=path, line=1, col=files[path].index("<h1>") + 1, tag="h1", replacement="订单"
    )
    result = execute(cfg, files, "style", target=selection, prompt="")
    assert "订单" in result["source"]
    edited = {**files, path: result["source"]}
    twice = execute(
        cfg, edited, "style", target={**selection, "replacement": "商品详情"}, prompt=""
    )
    assert "商品详情" in twice["source"]
    files[path] = files[path].replace("商品", "{12*2}")
    with pytest.raises(BuildError):
        execute(cfg, files, "style", target=selection, prompt="")
    selection.update(replacement=None, font_size=31)
    result = execute(cfg, files, "style", target=selection, prompt="")
    assert "fontSize:31" in result["source"] and "{12*2}" in result["source"]
