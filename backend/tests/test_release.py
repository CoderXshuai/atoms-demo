"""v2 release gates. No real model or external API required."""

import copy
import json
import os
import shutil

import pytest
from sqlalchemy import func, select

from app import acceptance, executor, pipeline, stages, storage
from app.config import Settings
from app.db import Candidate, Run, Version, uid
from app.engine import Flow
from app.journal import Stale
from app.workspace import assemble, signature
from checks.qa_script import Runner, validate


def plan():
    return dict(
        goal="校验三个阶段",
        tasks=["库存", "订单", "页面"],
        controls=["title"],
        acceptance=["有库存", "能下单", "展示订单"],
        clarification=None,
        work=dict(
            scope=["app"],
            defaults=[],
            needs_script=False,
            stages=[
                dict(
                    title=f"阶段{i}",
                    goal=f"生成第{i}个模块",
                    focus="验证",
                    id=i,
                    depends_on=[i - 1] if i > 1 else [],
                    rules=[i],
                )
                for i in range(1, 4)
            ],
        ),
    )


def test_plan_verification():
    p = plan()
    assert stages.validate_plan(p) == p["work"]["stages"]
    with pytest.raises(Exception, match="前置"):
        stages.current({"plan": p, "stages": [{"id": 3, "passed": True}]}, 0)
    for invalid in [dict(rules=[4]), dict(depends_on=[3]), dict(depends_on=[]), dict(rules=[1])]:
        candidate = copy.deepcopy(p)
        candidate["work"]["stages"][1].update(invalid)
        with pytest.raises(ValueError):
            stages.validate_plan(candidate)


def program(source):
    return dict(
        source=source,
        routes=["GET stock", "POST orders", "GET orders/{id}", "POST login"],
        tables={"orders": ["price"]},
    )


@pytest.mark.parametrize(
    "code",
    [
        "import os\nassert False",
        "assert get('stock')['status']==200",
        "x=get('stock')['data']\nassert x==x",
        "while True: pass",
        "x=get('stock')['data']\nassert x.secret",
        "x=get('stock')['data']\nassert open('file')",
    ],
)
def test_restrict_scripts(code):
    with pytest.raises(ValueError):
        validate(code)


def test_script_business_and_identity():
    code = """r=post('login',{'name':'a'})
identify('a',r['data']['token'])
for qty in [1,2]:
    x=post('orders',{'qty':qty},'a')
    assert x['status']==201
    assert x['data']['price']==qty*20
assert count('orders')==2"""

    def api(path, method, body, token):
        if path == "login":
            return dict(code=200, data={"token": "private_synthetic"})
        assert token == "private_synthetic"
        return dict(code=201, data=dict(price=body["qty"] * 20))

    for script, expected in (
        (code, "pass"),
        (code.replace("qty*20", "qty*21"), "business"),
        (code.replace("'orders'", "'../invalid'"), "evidence"),
    ):
        runner = Runner(program(script), api, lambda table, where: 2)
        assert runner.run()[1] == expected
        assert "private_synthetic" not in json.dumps(runner.events)
    assert (
        Runner(
            program("x=get('stock')\nassert x['status']==200\nif False:assert count('orders')==0"),
            lambda *args: dict(code=200, data=[]),
            None,
        ).run()[1]
        == "evidence"
    )


@pytest.mark.skipif(os.getenv("ATOMS_LINUX_TESTS") != "1", reason="Requires isolated Linux")
def test_real_python_cases(tmp_path):
    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    files = assemble(["collection"])
    source = """for title in ['a','b']:
    result=post('entries',{'title':title})
    assert result['data']['title']==title
assert count('entries')==2
assert len(get('entries')['data'])==2"""
    cases = acceptance.compile_programs(
        acceptance.Programs(
            scripts=[acceptance.TestProgram(title="两条记录", rules=[1], source=source)]
        ),
        {
            "routes": {"GET entries": {}, "POST entries": {}},
            "tables": {"entries": {"title": "text"}},
        },
        ["两条记录"],
    )
    res = executor.execute(cfg, files, "qa", cases=cases)["checks"]
    assert res[0]["passed"], res
    cases[0]["source"] = source.replace("entries')==2", "entries')==3")
    assert not executor.execute(cfg, files, "qa", cases=cases)["checks"][0]["passed"]


def test_three_stage_recovery_and_reject_stale_report(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from pydantic import SecretStr

    from app.db import Assignment
    from app.main import create_app

    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path,
        database_url="",
        hosted=False,
        secure_cookie=False,
        openai_api_key=SecretStr("mock"),
        openai_model="mock",
        demo_access_key="unit-test",
    )
    app = create_app(cfg, start_worker=False)
    with TestClient(
        app, headers={"X-Atoms-Client": "workbench", "Authorization": "Bearer unit-test"}
    ) as c:
        c.get("/api/session")
        data = c.post(
            "/api/projects", json={"text": "三个独立阶段", "mode": "build", "request_id": uid()}
        ).json()
        rid = data["run"]
        journal = app.state.journal

        class Roles:
            def __init__(self, config):
                self.usage = {"calls": 0}

            def architect(self, ctx):
                self.usage["calls"] += 1
                return plan()

        completed = []
        scripts = []

        def edit(role, req, files, *args):
            stage = req["当前阶段"]
            i = stage["id"] if stage else 4
            role.usage["calls"] += 1
            completed.append(i)
            files["frontend/src/App.tsx"] = (
                f'export default function App(){{return <p data-test="title">stage {i}</p>}}'
            )
            return True, "edit", []

        def check(config, files, action, **kw):
            if action == "build":
                return {
                    "elapsed": 1,
                    "dist": {
                        "index.html": '<script src="/assets/index-script.js"></script>',
                        "assets/index-script.js": "void 0",
                    },
                }
            if action == "qa":
                scripts.append(signature(kw["cases"]))
                checks = [
                    dict(
                        title=t["title"], expected=t["expected"], actual=t["expected"], passed=True
                    )
                    for t in kw["cases"]
                ]
                if len(scripts) == 1:
                    checks[0].update(actual="failed", passed=False, category="business")
                return {"elapsed": 1, "checks": checks}
            assert action == "upgrade"
            return dict(schema={}, snapshot="UEdETVA=", elapsed=1)

        state = {}
        monkeypatch.setattr(pipeline, "Agents", Roles)
        monkeypatch.setattr(
            pipeline.coding, "route", lambda *a: dict(intent="create", scope="test")
        )
        monkeypatch.setattr(
            pipeline.coding, "direct", lambda *a: dict(strategy="custom", delivery="ui")
        )
        monkeypatch.setattr(pipeline.coding, "edit", edit)
        monkeypatch.setattr(
            pipeline.coding,
            "independent",
            lambda *a: [
                dict(
                    title=str(a[-1]),
                    target="title",
                    steps=[],
                    contains=True,
                    expected="stage",
                    rules=[1, 2, 3],
                )
            ],
        )
        monkeypatch.setattr(executor, "execute", check)
        monkeypatch.setattr(
            storage, "store", lambda cfg, key, payload: state.update({key: payload})
        )
        monkeypatch.setattr(storage, "load", lambda cfg, key: state[key])
        monkeypatch.setattr("app.instances.save_data", lambda *_: uid())
        cfg.hosted = True
        verified = False
        seen = []
        for _ in range(32):
            job = journal.claim()
            if not job:
                break
            assert job["id"] == rid and journal.claim() is None
            res = job["result"]
            if res.get("_phase") == "publish":
                assert job["repairs"] == 1
                previous = res["reports"][-1]
                sealed = res["_sealed"]
                for field in (
                    "commit",
                    "executionId",
                    "candidateId",
                    "suiteId",
                    "testRevision",
                    "environment",
                ):
                    corrupt = {**previous, field: "old"}
                    with pytest.raises(Stale):
                        journal.update(
                            job,
                            seq=job["seq"] + 1,
                            actor="QA",
                            kind="wrong",
                            message="wrong",
                            details={"reports": [corrupt]},
                            status="delivered",
                            publication=sealed,
                        )
                verified = True
            if len(res.get("stages", [])) == 1 and not seen:
                with pytest.raises(Exception, match="检查点摘要"):
                    Flow(
                        cfg, journal, {**job, "result": {**res, "_workManifest": "stale"}}
                    ).execute()
                seen.append(job["id"])
            Flow(cfg, journal, job).execute()
            with pytest.raises(Stale):
                journal.update(
                    job, seq=job["seq"] + 1, actor="Engineer", kind="late", message="stale"
                )
            for key in state:
                path = tmp_path / key
                if path.exists():
                    shutil.rmtree(path)
        assert verified and seen and completed == [1, 2, 3, 4]
        assert len(scripts) == 2 and len(set(scripts)) == 1
        with journal.sessions() as db:
            r = db.get(Run, rid)
            assert r.status == "delivered" and r.repairs == 1 and len(r.result["stages"]) == 3
            assert r.result["usage"]["calls"] == 5
            assert db.scalar(select(func.count()).select_from(Version)) == 1
            assert (
                db.scalar(select(func.count()).select_from(Candidate).where(Candidate.attempt == 0))
                == 1
            )
            assert db.get(Assignment, (rid, "qa-1-0")).evidence["reportId"] == signature(
                r.result["reports"][-1]
            )


def test_capabilities_and_atomic_patch_groups():
    from types import SimpleNamespace

    from app import coding, toolkit
    from app.workspace import base

    files = base()
    before = dict(files)
    assert "write" not in toolkit.register("QA")
    assert "reference" not in toolkit.register("Engineer", True)
    assert "Trend" in toolkit.guide("dashboard")
    assert "button" in toolkit.guide("landing")
    with pytest.raises(ValueError):
        toolkit.guide("../../config")
    with pytest.raises(ValueError):
        toolkit.allow("Leader", "write")
    path = "frontend/src/styles.css"
    actions = [
        dict(tool="patch", path=path, find=files[path], value="body {color:maroon}"),
        dict(tool="patch", path="frontend/src/App.tsx", find="absent-marker", value="ok"),
        dict(tool="finish", path="", find="", value=""),
    ]
    actions.insert(1, dict(tool="write", path="backend/app/new.py", find="", value="answer=42"))
    roles = SimpleNamespace(ask=lambda *_: coding.Batch(progress="修改", actions=actions))
    ready, _, obs = coding.edit(roles, {}, files, before, [], None)
    assert not ready and files == before and obs[0]["path"].endswith("App.tsx")
    actions[2]["find"] = files["frontend/src/App.tsx"]
    assert coding.edit(roles, {}, files, before, [], None)[0]
    assert files["backend/app/new.py"] == "answer=42"
    assert files[path] == "body {color:maroon}" and files["frontend/src/App.tsx"] == "ok"


def test_persistent_rules_are_explicit_and_bound_to_project():
    from app.toolkit import project_rules

    start = "# Rules"
    assert project_rules(start, "本次只改标题。") == start
    assert project_rules(start, "是否今后都要删除记录？") == start
    request = "请今后商品全部逻辑删除。标题先保持原样。"
    new = project_rules(start, request)
    assert "商品全部逻辑删除" in new and "标题" not in new
    assert project_rules(new, request) == new


def test_role_budget_counts_inflight_and_prior_attempts(monkeypatch):
    from threading import Lock
    from types import SimpleNamespace

    from app import meter
    from app.coding import Batch

    monkeypatch.setenv("ATOMS_ENGINEER_MODEL", "model-engineer")
    a = SimpleNamespace(
        lock=Lock(),
        config=SimpleNamespace(openai_model="fallback"),
        prior={"calls": 32, "output_tokens": 78000},
        usage={"calls": 1, "input_tokens": 4, "output_tokens": 77840},
    )
    model, limit, entry, start = meter.reserve(a, Batch, 1000)
    assert model == "model-engineer" and limit == 160
    with pytest.raises(ValueError, match="budget"):
        meter.reserve(a, Batch, 1000)
    meter.finish(a, entry, start, SimpleNamespace(input_tokens=1, output_tokens=10), limit)
    assert entry["calls"] == 1 and a.usage["roles"]["Engineer"]["input_tokens"] == 1
    a.prior["calls"] = 54
    with pytest.raises(ValueError, match="budget"):
        meter.reserve(a, Batch, 500)


def test_one_additional_repair_requires_improved_evidence():
    first = dict(
        title="账单核对", passed=False, category="business", observations=["第 2 行断言通过"]
    )
    second = {**first, "observations": ["第 2 行断言通过", "第 4 行断言通过"]}
    history = [{"checks": [first]}]
    assert pipeline.verdict([first], history, 1) == "stop"
    assert pipeline.verdict([second], history, 1) == "repair"
    assert pipeline.verdict([second], history, 2) == "limit"


def test_preference_history_is_private_and_idempotent(tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app

    cfg = Settings(
        _env_file=None, data_dir=tmp_path, database_url="", hosted=False, secure_cookie=False
    )
    app = create_app(cfg, start_worker=False)
    with TestClient(app, headers={"X-Atoms-Client": "workbench"}) as c:
        c.get("/api/session")
        for rule in ["blue", "blue", "green"]:
            assert c.put("/api/preferences", json={"rules": rule}).status_code == 200
        rows = c.get("/api/preferences/history").json()
        assert [(x["revision"], x["rules"]) for x in rows] == [(2, "green"), (1, "blue")]
        c.cookies.clear()
        c.get("/api/session")
        assert c.get("/api/preferences/history").json() == []


def test_bounded_id_accumulation():
    src = """items=get("stock")
seen=[]
for row in items["data"]:
    seen=seen+[row["id"]]
assert sorted(seen)==[1,2]"""
    runner = Runner(program(src), lambda *args: dict(code=200, data=[{"id": 2}, {"id": 1}]), None)
    assert runner.run()[1] == "pass"


def test_native_tool_and_compatibility_gateway(monkeypatch):
    import threading
    from types import SimpleNamespace

    from app.agents import Agents
    from app.coding import Batch
    from app.toolkit import guide

    assert "APIRouter" in guide("stock/backend/app/catalog.py")
    with pytest.raises(ValueError):
        guide("stock/../../.env")

    expected = Batch(
        progress="read",
        actions=[dict(tool="read", path="frontend/src/App.tsx", find="1", value="")],
    )
    data = {"可用工具": ["read"]}

    def invoke(**params):
        tool = params["tools"][0]
        assert tool["parameters"]["$defs"]["Tool"]["properties"]["tool"]["enum"] == ["read"]
        assert params["tool_choice"]["name"] == tool["name"] == "workspace_tools"
        return SimpleNamespace(
            usage=None,
            output=[
                SimpleNamespace(
                    type="function_call", name=tool["name"], arguments=expected.model_dump_json()
                )
            ],
        )

    role = Agents.__new__(Agents)
    role.api = SimpleNamespace(responses=SimpleNamespace(create=invoke))
    role.config = SimpleNamespace(openai_model="mock")
    role.lock = threading.Lock()
    role.usage = dict(calls=0, input_tokens=0, output_tokens=0)
    monkeypatch.setenv("ATOMS_TOOL_MODE", "auto")
    assert role.ask(Batch, "read", data) == expected
    assert role.usage["nativeCalls"] == 1 and role._pending_tokens == 0
    role.api.responses.create = lambda **kw: SimpleNamespace(usage=None, output=[])
    role.api.responses.parse = lambda **kw: SimpleNamespace(usage=None, output_parsed=expected)
    assert role.ask(Batch, "read", data) == expected
    assert (
        role.usage["structuredFallback"] and role.usage["calls"] == 3 and role._pending_tokens == 0
    )
    assert role.ask(Batch, "read", data) == expected and role.usage["calls"] == 4


def test_check_commands_cannot_run_arbitrary_text():
    from types import SimpleNamespace

    from app.coding import Batch, edit
    from app.workspace import base

    files = base()
    actions = [
        dict(tool="command", path="anything-else", find="", value=""),
        dict(tool="finish", path="", find="", value=""),
    ]
    role = SimpleNamespace(ask=lambda *_: Batch(progress="check", actions=actions))
    calls = []
    assert not edit(role, {}, files, files.copy(), [], lambda: calls.append(1))[0]
    assert not calls
    actions[0]["path"] = "frontend-tests"
    assert edit(role, {}, files, files.copy(), [], lambda: calls.append(1))[0]
    assert calls == [1]


def test_role_model_selection_keeps_planning_and_qa_independent():
    from threading import Lock
    from types import SimpleNamespace

    from app import meter
    from app.agents import ProjectPlan
    from app.coding import Advice, Batch, Routing
    from app.config import Settings

    cfg = Settings(
        _env_file=None,
        hosted=True,
        router_model="quick",
        openai_model="base",
        leader_model="planner",
        light_leader_model="base",
        engineer_model="builder",
        qa_model="checker",
    )
    a = SimpleNamespace(lock=Lock(), config=cfg, usage={"calls": 0, "output_tokens": 0})
    edit = {"已有项目": True, "定位": {"node": "h1"}, "原文条目": [(1, "标题")]}
    assert meter.reserve(a, Routing, 200)[0] == "quick"
    assert meter.reserve(a, ProjectPlan, 200, {})[0] == "planner"
    assert meter.reserve(a, ProjectPlan, 200, edit)[0] == "base"
    assert meter.reserve(a, ProjectPlan, 200, {**edit, "上次计划错误": "missing"})[0] == "planner"
    assert meter.reserve(a, Advice, 200)[0] == "base"
    cfg.light_leader_model = ""
    assert meter.reserve(a, Advice, 200)[0] == "planner"
    assert meter.reserve(a, Batch, 200)[0] == "builder"
    assert meter.reserve(a, dict, 200)[0] == "checker"
    assert set(a.usage["roles"]) == {"Router", "Leader", "Engineer", "QA"}
    a.usage["unavailableModels"] = ["checker"]
    assert meter.reserve(a, dict, 200)[0] == "base"
