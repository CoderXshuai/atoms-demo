"""Platform regressions. No generated projects, model calls or test rewrites."""

import pytest

from app.acceptance import bind_browser_checks, coverage
from app.agents import clauses, link_requirements
from app.coding import choose_project


def test_clauses_keep_quoted_copy_and_report_all_omissions():
    assert clauses('标题「下雨了吗？」与“晴，转阴”，按钮"好！"。刷新后保留。') == [
        "标题「下雨了吗？」与“晴，转阴”",
        '按钮"好！"',
        "刷新后保留",
    ]
    assert clauses("名称「未闭合，点击确认。刷新") == ["名称「未闭合", "点击确认", "刷新"]
    parts = clauses("点击标签，切换面板，关闭上一个，刷新时还原")
    plan = {"acceptance": ["点击标签切换面板"], "requirements": [{"sources": [1, 2]}]}
    with pytest.raises(ValueError, match="3、4"):
        link_requirements(plan, parts)


def test_linking_cannot_drop_a_clause_or_change_a_decimal():
    raw = clauses("1. 上限 4.25，2. 负值拒绝。")
    plan = {"acceptance": ["上限 4.25"], "requirements": [{"sources": [1]}]}
    with pytest.raises(ValueError, match="遗漏"):
        link_requirements(plan, raw)
    plan["requirements"][0]["sources"].append(2)
    link_requirements(plan, raw)
    plan["acceptance"][0] = "上限 4.2，负值拒绝"
    with pytest.raises(ValueError, match="4.25"):
        link_requirements(plan, raw)


def test_static_labels_and_http_status_cannot_prove_a_calculation():
    plan = {"requirements": [{"proof": "calculation"}]}
    label = dict(title="计算", target="header", expected="100", rules=[1], steps=[])
    status = dict(
        kind="scenario", rules=[1], requests=[{"method": "GET"}], expected='[{"status":[200]}]'
    )
    assert coverage([label, status], plan) == [[]]
    action = dict(label, steps=[{"action": "fill"}], target="total")
    assert coverage([label, status, action], plan) == [[3]]


def test_disappearance_requires_the_actual_prior_state_and_an_action():
    old = dict(action="wait", target="result", value="old")
    change = dict(action="fill", target="text", value="new")
    gone = dict(old, action="gone")
    for steps in ([gone], [old, gone], [old, change, dict(gone, target="typo")]):
        with pytest.raises(ValueError, match="gone"):
            bind_browser_checks([{"steps": steps}], {})
    cases = [{"steps": [old, change, gone], "rules": [1]}]
    assert coverage(
        bind_browser_checks(cases, {}), {"requirements": [{"proof": "disappearance"}]}
    ) == [[1]]


def test_incomplete_reference_never_finishes_a_custom_request():
    choice = dict(
        strategy="console", domain="product_orders", delivery="persistent", extra_changes=["custom"]
    )
    assert choose_project(choice, "新增自定义流程")["strategy"] == "custom"


def test_failed_plan_returns_previous_links_without_waiving_numbers():
    from types import SimpleNamespace

    from app.agents import Agents

    feedback = []

    def ask(_, __, data):
        feedback.append(data.get("需修正的上次对应关系"))
        return SimpleNamespace(
            model_dump=lambda: {
                "clarification": None,
                "acceptance": ["单价 6 元"],
                "requirements": [{"sources": [1]}],
            }
        )

    with pytest.raises(ValueError, match="6.8"):
        Agents.architect(SimpleNamespace(ask=ask), {"用户": "单价 6.8 元"})
    assert feedback == [None, {"acceptance": ["单价 6 元"], "requirements": [{"sources": [1]}]}]


def test_finish_keeps_edits_and_requests_the_missing_test_dependency():
    from types import SimpleNamespace

    from app.coding import Batch, edit
    from app.workspace import base

    before = base()
    files = before.copy()
    name = "frontend/src/Page.test.tsx"
    actions = [
        dict(tool="write", path=name, value="// @vitest-environment jsdom\n", find=""),
        dict(tool="finish", path="", value="", find=""),
    ]
    roles = SimpleNamespace(ask=lambda *_: Batch(progress="test", actions=actions))
    ready, _, log = edit(roles, {}, files, before, [], None)
    assert not ready and name in files and "npm" in log[-1]["error"] and "jsdom" in log[-1]["error"]
    files["frontend/package.json"] = '{"devDependencies":{"jsdom":"26.1.0"}}'
    assert edit(roles, {}, files, before, log, None)[0]


def test_qa_rejects_impossible_script_observations_before_freezing():
    from app.acceptance import Programs, TestProgram, compile_programs

    surface = {"routes": {"GET items": {}}, "tables": {}}

    def compile_check(source):
        programs = Programs(scripts=[TestProgram(title="检查记录", rules=[1], source=source)])
        return compile_programs(programs, surface, ["核对记录"])

    no_table = "r = get('items')\nassert len(r['data']) == count('sqlite_master')"
    with pytest.raises(ValueError, match="无业务表"):
        compile_check(no_table)
    assert compile_check("r = get('items')\nassert r['data'] == []")
    surface["tables"] = {"items": {"name": "text"}}
    with pytest.raises(ValueError, match="禁止系统表"):
        compile_check(no_table)
    with pytest.raises(ValueError, match="字段"):
        compile_check("r = get('items')\nassert len(r['data']) == count('items', {'cost': 5})")
    with pytest.raises(ValueError, match="业务路径"):
        compile_check("r = post('hidden', {})\nassert r['data'] == []")
    good = "r = get('items')\nassert len(r['data']) == count('items')"
    assert compile_check(good)[0]["source"] == good


def test_dom_preflight_lists_imported_packages_once_without_subpaths():
    from app.coding import missing_dom_dependency

    name = "frontend/src/Panel.spec.tsx"
    files = {
        name: """// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest'
import {render} from '@testing-library/react'
import userEvent from "@testing-library/user-event"
// import '@testing-library/ignored'
import './Panel'
"""
    }
    files["frontend/package.json"] = '{"devDependencies":{"@testing-library/react":"16.0.0"}}'
    assert missing_dom_dependency(files) == (
        name,
        ["@testing-library/jest-dom", "@testing-library/user-event", "jsdom"],
    )


def test_engineer_read_accepts_lines_and_excerpt_anchors_and_surfaces_failure_context():
    from app.coding import frontend_hint, read_excerpt

    source = "\n".join(["prelude"] * 140 + ["locate the button", "check amount"])
    assert read_excerpt(source, "141") == "locate the button\ncheck amount"
    assert read_excerpt(source, "  locate the button").startswith("匹配第 141 行")
    with pytest.raises(ValueError, match="search"):
        read_excerpt(source, "no such selector")
    path = "frontend/src/Panel.test.tsx"
    lines = "FAIL src/Panel.test.tsx > form\n❯ src/Panel.test.tsx:142:3"
    for request, previous in (({"反馈": lines}, []), ({}, [dict(error=lines)])):
        snippet = frontend_hint({path: source}, request, previous)["失败位置附近的源码"][path]
        assert "check amount" in snippet and len(snippet) < 3601
    assert not frontend_hint({path: source}, {"反馈": "not frontend"}, [])


def test_retry_offers_failing_project_fixture_and_migrated_database_contract():
    from app.coding import backend_hint

    path = "backend/tests/test_store.py"
    files = {path: "engine = create_engine('sqlite://')", "backend/tests/test_other.py": "other"}
    assert not backend_hint(files, {"反馈": "frontend tests failed"}, [])
    error = "sqlite3.OperationalError: no such table: products"
    for request, previous in (({"反馈": error}, []), ({}, [{"error": error}])):
        hint = backend_hint(files, request, previous)
        assert hint["当前测试文件"] == {path: files[path]}
        assert "PostgreSQL" in hint["已迁移的测试数据库"]
        assert "TestClient(app)" in hint["已迁移的测试数据库"]


def test_preflight_limits_only_new_literal_migration_revisions():
    from app.coding import long_revision

    key = "backend/migrations/versions/0001_add_a_very_long_descriptive_migration_name.py"
    long = {key: 'revision: str = "' + "a" * 33 + '"'}
    assert long_revision(long, {}) == key
    assert long_revision(long, long) is None
    assert long_revision({key: 'revision = "' + "b" * 32 + '"'}, {}) is None
    assert long_revision({key: '# revision = "' + "b" * 40 + '"'}, {}) is None


def test_cloud_queue_respects_deployment_across_checkpoints_and_recovery(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.db import Run, uid
    from app.journal import Journal
    from app.main import create_app

    code = uid()
    app = create_app(
        Settings(
            _env_file=None,
            hosted=False,
            data_dir=tmp_path,
            database_url="",
            secure_cookie=False,
            demo_access_key=code,
        ),
        start_worker=False,
    )
    current = app.state.journal
    cloud = SimpleNamespace(hosted=True, ai=True)
    monkeypatch.setenv("VERCEL_DEPLOYMENT_ID", "old")
    prior = Journal(current.sessions, cloud)
    monkeypatch.setenv("VERCEL_DEPLOYMENT_ID", "new")
    current.deployment = Journal(current.sessions, cloud).deployment
    with TestClient(
        app, headers={"X-Atoms-Client": "workbench", "Authorization": "Bearer " + code}
    ) as c:
        c.get("/api/session")
        res = c.post("/api/projects", json={"mode": "store", "text": "样例", "request_id": uid()})
        res.raise_for_status()
        pid, rid = res.json()["id"], res.json()["run"]
        assert c.get(f"/api/projects/{pid}").json()["runs"][-1]["status"] == "queued"
        assert prior.claim() is None
        job = current.claim()
        assert job["id"] == rid
        current.update(
            job, seq=job["seq"] + 1, actor="Engineer", kind="task", message="checkpoint", pause=True
        )
        with current.sessions() as db:
            assert db.get(Run, rid).status != "queued"
        assert prior.claim() is None
        fresh = current.claim()
        with current.sessions.begin() as db:
            db.get(Run, rid).expiry = 1
        assert prior.claim() is None
        assert current.claim()["lease"] != fresh["lease"]


def test_dom_matchers_respect_existing_template_and_explicit_versions(monkeypatch):
    from types import SimpleNamespace

    from app import executor, packages
    from app.workspace import base

    packages_seen = []

    def resolve(_, locks, kind, name):
        packages_seen.append(name)
        return locks

    monkeypatch.setattr(executor, "resolve", resolve)
    project = base()
    cfg = SimpleNamespace(hosted=True)
    package = "@testing-library/jest-dom"
    packages.add(project, "npm", package, cfg)
    packages.add(project, "npm", package + "@6.9.0", cfg)
    project["frontend/package.json"] = '{"devDependencies":{"vitest":"5.0.0"}}'
    packages.add(project, "npm", package, cfg)
    assert packages_seen == [package + "@6.9.1", package + "@6.9.0", package]


def test_diagnostics_keep_assertions_and_source_frames_when_dom_is_large():
    from checks.box import diagnostics

    cases = []
    for index in (1, 2):
        cases.append(
            f"\x1b[31m FAIL \x1b[39m src/Panel.test.tsx > case {index}\n"
            f"AssertionError: expected {index} but received 0\n"
            "Ignored nodes: comments\n<body>\n"
            + "<div>huge</div>\n" * 500
            + f"</body>\n ❯ src/Panel.test.tsx:{index}:42\n"
        )
    summary = diagnostics("".join(cases))
    assert len(summary) <= 1800 and "huge" not in summary and "\x1b" not in summary
    for index in (1, 2):
        assert f"expected {index} but received 0" in summary
        assert f"src/Panel.test.tsx:{index}:42" in summary
    assert diagnostics("x" * 5000 + "last") == "x" * 1796 + "last"
