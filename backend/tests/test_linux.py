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


def test_visible_cells_and_order_are_asserted_in_a_real_browser(tmp_path):
    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    html = """<div id="root"><input data-test="quantity" value="12"><table data-test="history">
        <thead><tr><th>Name</th><th>Rate</th></tr></thead>
        <tbody><tr><td>A</td><td>12.00</td></tr><tr><td>B</td><td>24.00</td></tr></tbody>
    </table></div>"""
    rows = [
        'TABLE:[["A","12.00"],["B","24.00"]]',
        "仅两行；首行两列为“A”“12.00”，次行两列为“B”“24.00”",
        'TABLE:[["B","24.00"],["A","12.00"]]',
        'TABLE:[["A","12.00"]]',
        'TABLE:[["A","2.00"],["B","24.00"]]',
    ]
    cases = [
        dict(
            title=str(n),
            steps=[dict(action="wait", target="quantity", value="12")],
            target="history",
            contains=True,
            expected=t,
            width=1280,
        )
        for n, t in enumerate(rows)
    ]
    result = execute(cfg, assemble([]), "qa", html=html, cases=cases)
    assert [r["passed"] for r in result["checks"]] == [True, True, False, False, False]


def test_cookie_roles_and_concurrent_buyers(tmp_path):
    from app import acceptance

    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    files = assemble([])
    files["backend/app/api.py"] = """
from fastapi import APIRouter,Request,Response
router=APIRouter()
@router.post("/login")
def login(body: dict,response:Response):
    response.set_cookie("app_user", body["name"], httponly=True,path="/api")
    return {"ready":True}
@router.get("/me")
def me(request:Request):
    return {"name":request.cookies.get("app_user","guest")}
@router.post("/checkout")
def checkout(body:dict, request:Request):
    if body["owner"] != request.cookies.get("app_user"):
        return Response(status_code=403)
    return {"paid": True}
@router.post("/logout")
def logout(response:Response):
    response.delete_cookie("app_user",path="/api")
    return {"ok":True}
"""
    routes = {"POST login": {}, "GET me": {}, "POST checkout": {}, "POST logout": {}}

    def step(name):
        return acceptance.Step(
            method="POST",
            path="login",
            statuses=[200],
            actor=name,
            body_json='{"name":"' + name + '"}',
            field="",
            value_json="",
        )

    a = acceptance.Step(
        method="POST",
        path="checkout",
        actor="a",
        concurrent_actor="b",
        statuses=[200, 200],
        body_json='{"owner":"a"}',
        concurrent_body_json='{"owner":"b"}',
        field="paid",
        value_json="true",
    )
    suite = acceptance.BackendSuite(
        cases=[
            acceptance.Scenario(
                title="两人购买", rules=[1], requests=[step("a"), step("b"), a], observations=[]
            )
        ]
    )
    surface = {"tables": {}, "routes": routes}
    cases = acceptance.compile_cases(suite, surface, ["分开登录"])
    source = """post('login',{'name':'buyer-a'},'a')
post('login',{'name':'buyer-b'},'b')
assert get('me',None,'a')['data']['name']=='buyer-a'
assert get('me',None,'b')['data']['name']=='buyer-b'
post('logout',{},'a')
assert get('me',None,'a')['data']['name']=='guest'
assert get('me',None,'b')['data']['name']=='buyer-b'"""
    cases += acceptance.compile_programs(
        acceptance.Programs(
            scripts=[acceptance.TestProgram(title="登录隔离", rules=[1], source=source)]
        ),
        surface,
        ["分开登录"],
    )
    result = execute(cfg, files, "qa", cases=cases)
    assert len(result["checks"]) == 2 and all(r["passed"] for r in result["checks"]), result[
        "checks"
    ]
    first = execute(
        cfg, files, "invoke", request=dict(path="login", method="POST", body={"name": "Ada"})
    )
    second = execute(
        cfg,
        files,
        "invoke",
        snapshot=first["snapshot"],
        cookies=first["cookies"],
        request=dict(path="me", method="GET"),
    )
    assert second["data"]["name"] == "Ada"


def test_fixture_teardown_cannot_erase_the_migrated_schema_seen_by_qa(tmp_path):
    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    files = assemble(["collection"])
    files["backend/tests/test_fixture_teardown.py"] = """import os

from sqlalchemy import text

from app.db import engine


def test_fixture_cleanup():
    assert os.environ['PGDATABASE'] == engine.url.database == 'engineer_tests'
    with engine.begin() as conn:
        conn.execute(text('ALTER TABLE entries RENAME TO temporary_entries'))
"""
    report = execute(cfg, files, "build")
    assert "entries" in report["surface"]["tables"]
    assert "temporary_entries" not in report["surface"]["tables"]


def test_reload_requires_visible_result_then_actual_removal(tmp_path):
    from app.acceptance import bind_browser_checks

    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    html = """<div id="root"><h1 data-test="title">Ready</h1>
        <input data-test="draft"><span data-test="persistent">previous</span></div>"""
    cases = [
        dict(
            title=target,
            steps=[
                dict(action="fill", target="draft", value="previous"),
                dict(action="watchRemoval", target=target, value="previous"),
                dict(action="reload", target="", value=""),
            ],
            target="title",
            contains=True,
            expected="Ready",
            width=390,
        )
        for target in ("draft", "persistent")
    ]
    bound = bind_browser_checks(cases, {})
    rows = execute(cfg, assemble([]), "qa", html=html, cases=bound)["checks"]
    assert [r["passed"] for r in rows] == [True, False], rows
    assert "仍显示旧值" in rows[1]["actual"]
    with pytest.raises(ValueError, match="watchRemoval"):
        bind_browser_checks([dict(cases[0], steps=cases[0]["steps"][:-1])], {})


def test_wait_distinguishes_incorrect_text_from_missing_targets(tmp_path):
    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    html = """<div id="root"><b data-test="shown">15</b><input data-test="empty" value="">
        <div data-test="multiple">15</div><div data-test="multiple">20</div></div>"""
    cases = [
        dict(
            title=target,
            steps=[dict(action="wait", target=target, value="30")],
            target="shown",
            contains=True,
            expected="30",
            width=390,
        )
        for target in ("shown", "empty", "missing", "multiple")
    ]
    rows = execute(cfg, assemble([]), "qa", html=html, cases=cases)["checks"]
    assert not any(r["passed"] for r in rows)
    assert [r["category"] for r in rows] == ["business", "business", "locator", "locator"]
    assert 'observed "15"' in rows[0]["actual"] and 'observed ""' in rows[1]["actual"]


def test_real_preview_fragment_scroll_and_rejected_dead_interaction(tmp_path):
    from app.suite import contract

    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    files = assemble([])
    cases = [row for row in contract(files) if row["kind"] == "preview"]
    assert {row["width"] for row in cases} == {390, 1280}
    html = """<!doctype html><html><head></head><body><main id="root">
        <a href="#section%201"><span>Read</span></a>
        <div style="height:2300px"></div>
        <section id="section 1"><h1>Details</h1></section>
        </main></body></html>"""
    good = execute(cfg, files, "qa", html=html, cases=cases)["checks"]
    assert all(r["passed"] and "Read" in r["observations"][-1] for r in good), good
    # A handler that cancels navigation leaves a valid but unreachable target.
    # Checking the DOM, or auto-scrolling to the assertion, would falsely pass.
    dead = html.replace("<a href", '<a onclick="event.preventDefault()" href')
    bad = execute(cfg, files, "qa", html=dead, cases=cases)["checks"]
    assert all(
        not r["passed"] and r["category"] == "business" and "Read" in r["actual"] for r in bad
    )


def test_preview_business_steps_use_opaque_frame_bridge_and_real_db(tmp_path):
    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    files = assemble([])
    html = """<html><head><meta http-equiv="Content-Security-Policy"
          content="default-src 'none';script-src 'unsafe-inline';style-src 'unsafe-inline'"></head>
      <body><main id="root"><button data-test="try">Try</button><p data-test="result">idle</p></main>
      <script>
        document.querySelector('button').onclick=async(e)=>{
          const [a,b]=await Promise.all([fetch('/api/health'),fetch('/api/health')])
          const info=[e.isTrusted,parent!==window,self.origin,location.href,a.status,(await b.json()).ok]
          document.querySelector('p').textContent=info.join('|')
        }
      </script></body></html>"""
    cases = [
        dict(
            title="isolated",
            target="result",
            width=390,
            steps=[dict(action="click", target="try", value="")],
            fault=dict(method="GET", path="health", occurrence=1),
            expected="true|true|null|about:srcdoc|503|true",
            contains=True,
        )
    ]
    rows = execute(cfg, files, "qa", html=html, cases=cases)["checks"]
    assert rows[0]["passed"], rows
