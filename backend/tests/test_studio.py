"""Contract tests for new projects, including the split-function queue consumer."""

import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import executor, history, storage
from app.config import Settings
from app.db import Assignment, Candidate, Run, Version, uid
from app.engine import Flow
from app.journal import Stale
from app.main import create_app
from app.pipeline import verdict
from app.workspace import allowed, assemble, signature


def test_bundle_independent_git(tmp_path):
    a = assemble(["console"])
    commit = history.save(tmp_path, "v1", a, "preview")
    b = dict(a)
    b["AGENTS.md"] = "Version 2"
    history.save(tmp_path, "v2", b, "preview", tmp_path / "v1")
    restored = history.checkout(tmp_path / "v1", commit)
    history.save(tmp_path, "v3", restored, "restored", tmp_path / "v2")
    assert signature(history.checkout(tmp_path / "v3")) == signature(a)
    if shutil.which("git"):
        subprocess.run(
            [
                "git",
                "clone",
                "--quiet",
                str(tmp_path / "v3/history.bundle"),
                str(tmp_path / "work"),
            ],
            check=True,
        )
        assert (
            subprocess.check_output(
                ["git", "rev-list", "--count", "HEAD"], cwd=tmp_path / "work"
            ).strip()
            == b"3"
        )
    with pytest.raises(ValueError):
        history.checkout(tmp_path / "v3", commit)


@pytest.mark.parametrize(
    "path",
    [
        "AGENTS.md",
        "../api/index.py",
        "backend/app/../db.py",
        "backend/app/.env",
        "checks/probe.py",
        "frontend/package.json",
        "backend/migrations/env.py",
        "D:/project.txt",
        "frontend/src//file.ts",
    ],
)
def test_no_write_escape(path):
    assert not allowed(path, True)


def test_verdict_requires_progress():
    def bad(label, kind="business"):
        return dict(title=label, passed=False, category=kind)

    a, b = bad("price"), bad("stock")
    assert verdict([a, b], [], 0) == "repair"
    assert verdict([a], [{"checks": [a, b]}], 1) == "repair"
    assert verdict([b], [{"checks": [a]}], 1) == "stop"
    assert verdict([a], [{"checks": [a, b]}], 2) == "limit"
    assert verdict([bad("price", "locator")], [], 0) == "verify"
    assert verdict([dict(passed=True)], [], 2) == "publish"


@pytest.fixture
def setup(tmp_path):
    cfg = Settings(
        _env_file=None,
        demo_access_key="unit-demo",
        data_dir=tmp_path,
        database_url="",
        hosted=False,
        worker_url="",
        secure_cookie=False,
    )
    app = create_app(cfg, start_worker=False)
    headers = {"X-Atoms-Client": "workbench", "Authorization": "Bearer unit-demo"}
    with TestClient(app, headers=headers) as c:
        c.get("/api/session")
        yield c, app.state.journal, cfg


def test_native_reentry(setup, monkeypatch):
    c, journal, cfg = setup
    request = {"text": "库存", "mode": "store", "request_id": uid()}
    pid = c.post("/api/projects", json=request).json()["id"]
    assert c.post("/api/projects", json=request).json()["id"] == pid
    assert journal.claim("model") is None
    state = {}

    def run(config, files, action, **kw):
        if action == "build":
            return {
                "dist": {
                    "index.html": '<script src="/assets/index-script.js"></script>',
                    "assets/index-script.js": "void 0",
                },
                "elapsed": 1,
            }
        if action == "qa":
            return {
                "checks": [
                    dict(
                        title=t["title"], expected=t["expected"], actual=t["expected"], passed=True
                    )
                    for t in kw["cases"]
                ],
                "elapsed": 1,
            }
        assert action == "upgrade"
        return dict(schema={}, snapshot="UEdETVA=", elapsed=1)

    monkeypatch.setattr(executor, "execute", run)
    monkeypatch.setattr(storage, "store", lambda cfg, key, payload: state.update({key: payload}))
    monkeypatch.setattr(storage, "load", lambda cfg, key: state[key])
    monkeypatch.setattr("app.instances.save_data", lambda *_: uid())
    cfg.hosted = True
    for _ in range(16):
        job = journal.claim("native")
        if job is None:
            break
        assert journal.claim("native") is None
        Flow(cfg, journal, job).execute()
        with pytest.raises(Stale):
            journal.update(job, seq=job["seq"] + 1, actor="Engineer", kind="late", message="late")
        for k in state:
            if (cfg.data_dir / k).is_dir():
                shutil.rmtree(cfg.data_dir / k)
    with journal.sessions() as db:
        assert db.scalar(select(Run.status)) == "delivered"
        assert db.scalar(select(func.count()).select_from(Version)) == 1
        assert db.scalar(select(func.count()).select_from(Candidate)) == 1
        assert db.scalar(select(func.count()).select_from(Assignment)) >= 5


def test_preferences_and_supplement(setup):
    c, journal, cfg = setup
    assert c.put("/api/preferences", json={"rules": "blue"}).json()["rules"] == "blue"
    result = c.post("/api/projects", json={"text": "first", "request_id": uid()}).json()
    job = journal.claim("model")
    assert job["scope"]["preferences"] == "blue"
    journal.update(
        job,
        seq=job["seq"] + 1,
        actor="QA",
        kind="clarify",
        message="data?",
        status="clarify",
        details={"usage": {"calls": 2}},
    )
    body = dict(request_id=uid(), text="steps", supplement=True)
    for _ in range(2):
        new = c.post("/api/projects/" + result["id"] + "/operations", json=body).json()
        assert new["run"] == job["id"]
    fresh = journal.claim()
    assert fresh["result"]["usage"]["calls"] == 2 and fresh["text"].count("steps") == 1
    with pytest.raises(Stale):
        journal.fetch(job, "missing")


def test_explicit_retry_and_input(setup):
    c, journal, _ = setup
    receipt = c.post("/api/projects", json={"text": "add list", "requestId": uid()}).json()
    prefix = "/api/runs/" + receipt["runId"]
    job = journal.claim()
    assert c.get(prefix).json()["ticket"] == receipt["ticketId"]
    journal.update(
        job, seq=job["seq"] + 1, actor="QA", kind="clarify", message="details", status="clarify"
    )
    follow = dict(requestId=uid(), text="buyer only", baseVersionId=0)
    for _ in range(2):
        assert c.post(prefix + "/input", json=follow).json()["run"] == job["id"]
    job = journal.claim()
    assert job["text"].count("buyer only") == 1
    journal.update(
        job, seq=job["seq"] + 1, actor="Engineer", kind="error", message="stop", status="failed"
    )
    key = {"requestId": uid()}
    assert c.post(prefix + "/retry", json={**key, "baseVersionId": 99}).status_code == 409
    replay = c.post(prefix + "/retry", json=key).json()
    assert replay["run"] != job["id"] and replay["ticketId"] == receipt["ticketId"]
    assert replay == c.post(prefix + "/retry", json=key).json()
    assert c.get("/api/runs/" + replay["run"]).json()["retryOf"] == job["id"]
    cancel = {"requestId": uid()}
    for _ in range(2):
        assert c.post("/api/runs/" + replay["run"] + "/cancel", json=cancel).status_code == 200
    assert c.post(prefix + "/cancel", json=cancel).status_code == 409
    assert (
        c.post(
            "/api/projects/" + receipt["id"] + "/operations",
            json={"text": "another", "requestId": uid(), "baseVersionId": 3},
        ).status_code
        == 409
    )


@pytest.mark.parametrize("approve", [True, False])
def test_confirmation_is_candidate_bound(setup, approve):
    c, journal, _ = setup
    rid = c.post("/api/projects", json={"text": "visual", "requestId": uid()}).json()["run"]
    prefix = "/api/runs/" + rid
    job = journal.claim()
    candidate = uid()
    journal.update(
        job,
        seq=job["seq"] + 1,
        actor="QA",
        kind="confirm",
        message="check",
        status="confirming",
        details={
            "draft": candidate,
            "_phase": "publish",
            "requiresConfirmation": True,
            "_pictures": {candidate: "YWJj"},
            "reports": [{"checks": [{"passed": True}]}],
        },
    )
    assert journal.claim() is None
    assert "_pictures" not in c.get(prefix).json()["result"]
    assert c.get(prefix + "/evidence/" + candidate).content == b"abc"
    with TestClient(c.app, headers={"X-Atoms-Client": "workbench"}) as stranger:
        stranger.get("/api/session")
        assert stranger.get(prefix + "/evidence/" + candidate).status_code == 404
    data = dict(requestId=uid(), candidate=candidate, approve=approve)
    assert c.post(prefix + "/input", json={**data, "candidate": uid()}).status_code == 409
    for _ in range(2):
        assert c.post(prefix + "/input", json=data).json()["run"] == rid
    assert c.get(prefix).json()["status"] == ("queued" if approve else "cancelled")
    assert bool(journal.claim()) == approve


def test_tool_errors_preserve_writable_progress():
    from types import SimpleNamespace

    from app.coding import Batch, edit
    from app.workspace import base

    actions = [
        dict(tool="patch", path="frontend/src/http.ts", find="fetch", value="replaced"),
        dict(tool="write", path="frontend/src/styles.css", find="", value="body{color:blue}"),
        dict(tool="finish", path="", find="", value=""),
    ]
    roles = SimpleNamespace(ask=lambda *args: Batch(progress="run", actions=actions))
    files = base()
    original = dict(files)
    ready, _, obs = edit(roles, {}, files, original, [], None)
    assert not ready and "Read-only" in obs[0]["error"]
    assert files["frontend/src/http.ts"] == original["frontend/src/http.ts"]
    assert files["frontend/src/styles.css"] == "body{color:blue}"


def test_working_source_and_recovery_of_abandoned_lease(setup):
    from time import time

    from app.workspace import base

    c, journal, cfg = setup
    rid = c.post("/api/projects", json=dict(requestId=uid(), text="build")).json()["run"]
    job = journal.claim()
    files = base()
    key = uid()
    payload = storage.draft(cfg, key, files, "")
    journal.update(
        job,
        seq=job["seq"] + 1,
        actor="Engineer",
        kind="tools",
        message="edit",
        status="developing",
        details={"_phase": "code", "_step": 1},
        checkpoint={"artifact": key, "payload": payload},
    )
    url = f"/api/runs/{rid}/draft"
    assert c.get(url).status_code == 404
    assert c.get(url + "?source=true").json()["files"] == files
    with journal.sessions.begin() as db:
        row = db.get(Run, rid)
        row.expiry = time() - 1
    new = journal.claim()
    assert new["id"] == rid and new["result"]["_work"] == key and new["lease"] != job["lease"]
    assert new["result"]["_phase"] == "code" and new["repairs"] == 0
    with pytest.raises(Stale):
        journal.update(job, seq=job["seq"] + 2, actor="Engineer", kind="late", message="old lease")
    assert journal.claim() is None


def test_static_failure_is_routed_to_model_before_repair(setup):
    c, journal, _ = setup
    rid = c.post("/api/projects", json=dict(requestId=uid(), mode="store", text="sample")).json()[
        "run"
    ]
    job = journal.claim("native")
    assert job["id"] == rid
    journal.update(
        job,
        seq=job["seq"] + 1,
        actor="QA",
        kind="result",
        status="testing",
        message="bad",
        details={"_phase": "repair"},
        pause=True,
    )
    assert journal.claim("native") is None
    repair = journal.claim("model")
    assert repair["id"] == rid and repair["repairs"] == 0
