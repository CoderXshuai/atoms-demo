"""Deterministic orchestration checks. These tests never use model credentials or paid resources."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app import engine
from app.agents import Case, Code, Intent, Plan, RecordSpec, Suite
from app.artifacts import template
from app.config import Settings
from app.db import Run
from app.journal import Stale
from app.main import create_app
from app.runtime import BuildError, ExecutionError

HEAD = {"X-Atoms-Client": "workbench", "Authorization": "Bearer unit-demo"}


@pytest.fixture()
def lab(tmp_path, monkeypatch):
    cfg = Settings(
        fullstack=False,  # Replays the original single-page format.
        _env_file=None,
        demo_access_key=SecretStr("unit-demo"),
        data_dir=tmp_path,
        database_url="",
        openai_api_key=SecretStr("mock"),
        openai_model="synthetic",
        worker_url="",
        hosted=False,
        secure_cookie=False,
        vercel_token=SecretStr("mock"),
        vercel_team_id="unit",
        vercel_project_id="unit",
    )
    app = create_app(cfg, start_worker=False)
    test = TestClient(app, headers=HEAD)
    test.state = {"build": [], "qa": [], "pairs": [], "gate": threading.Event()}
    with test as c:
        c.get("/api/session")

        class Roles:
            def __init__(self, config):
                pass

            def route(self, request):
                return Intent(intent="create", scope="fixture")

            def plan(self, request):
                return Plan(
                    goal="screen",
                    tasks=["code"],
                    controls=["status"],
                    acceptance=["ok"],
                    clarification=None,
                )

            def design(self, request):
                test.state["gate"].set()
                return Suite(
                    cases=[Case(title="flow", steps=[], target="status", expected="ok", width=1280)]
                )

            def review(self, request):
                return Suite(
                    cases=[
                        Case(title="mobile", steps=[], target="status", expected="ok", width=390)
                    ]
                )

            def implement(self, request):
                assert test.state["gate"].wait(2), "QA design did not start in parallel"
                return Code(
                    tsx=template()["src/App.tsx"],
                    css="body{}",
                    records=RecordSpec(entity="items", fields=["id", "value"]),
                )

        def compile_app(config, files):
            if test.state["build"] and not test.state["build"].pop(0):
                raise BuildError("type mismatch")
            return "<html>passed</html>"

        def verify(config, html, cases, **kwargs):
            test.state["pairs"].append(json.dumps(cases))
            actual = test.state["qa"].pop(0) if test.state["qa"] else "ok"
            if actual == "env":
                raise ExecutionError("environment")
            return [
                dict(title=x["title"], expected=x["expected"], passed=actual == "ok", actual=actual)
                for x in cases
            ]

        monkeypatch.setattr(engine, "Agents", Roles)
        monkeypatch.setattr(engine.runtime, "build_remote", compile_app)
        monkeypatch.setattr(engine.runtime, "run_browser", verify)
        c.log = app.state.journal
        c.cfg = cfg
        yield c


def submit(c, pid=None, **overrides):
    op = {"mode": "build", "text": "make a list", "request_id": uuid4().hex, **overrides}
    endpoint = "/api/projects" + ("/" + pid + "/operations" if pid else "")
    result = c.post(endpoint, json=op)
    assert result.status_code == 200, result.text
    return result.json()


def execute(c, result):
    job = c.log.claim()
    assert job["id"] == result["run"]
    engine.Flow(c.cfg, c.log, job).run()
    return c.get("/api/projects/" + result["id"]).json()


@pytest.mark.parametrize(
    ("build", "evidence", "status", "repairs"),
    [
        ([], [], "delivered", 0),
        ([False, False, True], [], "delivered", 0),
        ([False, False, False], [], "failed", 0),
        ([], ["env", "ok"], "delivered", 0),
        ([], ["env", "env"], "failed", 0),
        ([], ["a", "ok"], "delivered", 1),
        ([], ["a", "b", "ok"], "delivered", 2),
        ([], ["a", "b", "c"], "failed", 2),
        ([], ["a", "a"], "failed", 1),
    ],
)
def test_qa_budget_and_freeze(lab, build, evidence, status, repairs):
    exhausted = build == [False, False, False]
    lab.state.update(build=build, qa=evidence)
    project = execute(lab, submit(lab))
    r = project["runs"][0]
    assert r["repairs"] == repairs
    assert r["status"] == status
    assert project["version"] == int(status == "delivered")
    assert not project["active"]
    assert len(set(lab.state["pairs"])) <= 1
    if exhausted:
        assert not lab.state["pairs"]
    elif not r["base_version"]:
        assert lab.get("/api/runs/" + r["id"] + "/draft").json()["number"] == 0


def test_version_isolation_restore_and_session(lab):
    c = lab
    first = execute(c, submit(c))
    pid = first["id"]
    url = "/api/projects/" + pid
    lab.state["qa"] = ["fail", "fail"]
    second = execute(c, submit(c, pid))
    assert second["version"] == 1
    assert c.get(url + "/versions/2").status_code == 404
    assert c.get(url + "/versions/1?download=true").content[:2] == b"PK"
    other = TestClient(lab.app, headers=HEAD)
    other.get("/api/session")
    for path in [
        url,
        url + "/versions/1",
        url + "/records?number=1",
        "/api/runs/" + first["runs"][0]["id"] + "/events",
    ]:
        assert other.get(path).status_code == 404
    assert other.post("/api/runs/" + first["runs"][0]["id"] + "/cancel").status_code == 404
    rows = [{"id": "1", "value": "saved"}]
    assert c.put(url + "/records?number=1", json={"rows": rows, "rev": 0}).status_code == 200
    assert c.put(url + "/records?number=1", json={"rows": [], "rev": 0}).status_code == 409
    assert (
        c.put(
            url + "/records?number=1", json={"rows": [{"id": "x", "extra": 1}], "rev": 1}
        ).status_code
        == 422
    )
    restored = execute(c, submit(c, pid, mode="restore", restore=1))
    assert restored["version"] == 2
    assert c.get(url + "/records?number=2").json()["rows"] == rows
    assert c.get(url + "/records?number=1").json()["rows"] == []
    assert c.put(url + "/records?number=1", json={"rows": [], "rev": 1}).status_code == 409
    assert c.get(url + "/versions/1").json()["files"] == c.get(url + "/versions/2").json()["files"]


def test_duplicate_dispatch_cancel_and_queue(lab):
    key = uuid4().hex
    first = submit(lab, request_id=key)
    assert first == submit(lab, request_id=key)
    following = submit(lab, first["id"])
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [j for j in pool.map(lambda _: lab.log.claim(), range(3)) if j]
    assert len(jobs) == 1
    assert lab.post("/api/runs/" + first["run"] + "/cancel").status_code == 200
    with pytest.raises(Stale):
        engine.Flow(lab.cfg, lab.log, jobs[0]).emit("Engineer", "late", "late")
    assert execute(lab, following)["version"] == 1


def test_amend_stale_lease_and_stream(lab):
    first = submit(lab)
    old = lab.log.claim()
    revised = submit(lab, first["id"], amend=True, text="add a counter")
    with pytest.raises(Stale):
        engine.Flow(lab.cfg, lab.log, old).emit("Engineer", "late", "late")
    cur = lab.log.claim()
    assert cur["ticket"] == old["ticket"]
    with lab.app.state.sessions.begin() as db:
        db.get(Run, cur["id"]).expiry = 0
    new = lab.log.claim()
    assert cur["lease"] != new["lease"]
    with pytest.raises(Stale):
        engine.Flow(lab.cfg, lab.log, cur).emit("Engineer", "late", "late")
    engine.Flow(lab.cfg, lab.log, new).run()
    output = lab.get("/api/runs/" + revised["run"] + "/events?after=2")
    data = json.loads(output.text.split("data: ")[1])
    assert data["events"][0]["seq"] == 3 and data["status"] == "delivered"


def test_plan_and_origin_guard(lab):
    detail = execute(lab, submit(lab, mode="plan"))
    assert detail["version"] == 0 and detail["runs"][0]["status"] == "planned"
    assert not lab.state["pairs"]
    assert TestClient(lab.app).post("/api/projects", json={}).status_code == 403
    assert lab.post("/api/internal/claim", json={}).status_code == 404
    request = {
        "request_id": uuid4().hex,
        "text": "modify",
        "selection": {"tag": "button", "target": "send", "label": "send", "version": 1},
    }
    assert (
        lab.post("/api/projects/" + detail["id"] + "/operations", json=request).status_code == 409
    )


@pytest.mark.parametrize("tamper", ["missing", "different-source", "changed-expected", "attempt"])
def test_reject_non_matching_acceptance_evidence(lab, tamper):
    item = submit(lab)
    job = lab.log.claim()
    flow = engine.Flow(lab.cfg, lab.log, job)
    case = {"title": "net total", "expected": "1180"}
    check = {**case, "passed": True, "actual": "1180"}
    report = {"checks": [check], "manifest": "original", "attempt": 0}
    if tamper == "missing":
        report["checks"] = []
    if tamper == "different-source":
        report["manifest"] = "different"
    if tamper == "changed-expected":
        check["expected"] = "1080"
    if tamper == "attempt":
        report["attempt"] = 1
    flow.emit(
        "QA", "report", "completed", "testing", details={"reports": [report], "suite": [case]}
    )
    with pytest.raises(Stale):
        flow.emit("system", "version", "ready", "delivered", publication={"manifest": "original"})
    assert lab.get("/api/projects/" + item["id"]).json()["version"] == 0


def test_project_policy_is_versioned_with_sources(lab):
    first = execute(lab, submit(lab, rules="Use short component names"))
    pid = first["id"]
    second = execute(lab, submit(lab, pid, rules="Use descriptive names"))
    original = lab.get("/api/projects/" + pid + "/versions/1").json()
    latest = lab.get("/api/projects/" + pid + "/versions/2").json()
    assert original["files"]["AGENTS.md"] == "Use short component names"
    assert latest["files"]["AGENTS.md"] == "Use descriptive names"
    assert first["versions"][0]["commit"] != second["versions"][0]["commit"]
    assert first["runs"][0]["result"]["manifest"] == engine.manifest(original["files"])
    assert second["runs"][-1]["result"]["manifest"] == engine.manifest(latest["files"])
    with lab.app.state.sessions() as db:
        assert "rules" not in db.get(Run, second["runs"][-1]["id"]).scope
