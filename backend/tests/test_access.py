"""Authentication checks without a worker, model, or hosted database."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

CODE = "test-only-credential"
HEAD = {"X-Atoms-Client": "workbench"}


def client(tmp_path, code=CODE):
    settings = Settings(
        _env_file=None,
        demo_access_key=code,
        data_dir=tmp_path,
        database_url="",
        hosted=False,
        secure_cookie=False,
    )
    return TestClient(create_app(settings, start_worker=False), headers=HEAD)


@pytest.mark.parametrize("code", [None, "", "   "])
def test_unconfigured_fails_closed(tmp_path, code):
    with client(tmp_path, code) as c:
        c.get("/api/session")
        response = c.post("/api/projects", json={"request_id": uuid4().hex, "text": "new"})
        assert response.status_code == 503
        assert not c.get("/api/projects").json()


def test_enter_without_starting_a_task(tmp_path):
    with client(tmp_path) as c:
        assert c.post("/api/session").status_code == 401
        assert c.post("/api/session", headers={"Authorization": "Bearer wrong"}).status_code == 401
        result = c.post("/api/session", headers={"Authorization": f"Bearer {CODE}"})
        assert result.status_code == 200 and CODE not in result.text
        assert c.get("/api/projects").json() == []


def test_reject_before_side_effects(tmp_path):
    with client(tmp_path) as c:
        assert CODE not in c.get("/api/session").text
        item = {"request_id": uuid4().hex, "text": "new"}
        paths = {
            "/api/projects": item,
            "/api/projects/unknown/operations": item,
            "/api/projects/unknown/restore": {**item, "restore": 1},
            "/api/runs/unknown/retry": item,
            "/api/runs/unknown/input": item,
        }
        for path, body in paths.items():
            for header in ["", "Bearer incorrect", "Basic " + CODE]:
                response = c.post(path, json=body, headers={"Authorization": header})
                assert response.status_code == 401
                assert response.headers["www-authenticate"] == 'Bearer realm="atoms-demo"'
                assert CODE not in response.text
        assert not c.get("/api/projects").json()


def test_shared_code_no_task_quota_or_session_bypass(tmp_path):
    with client(tmp_path) as c:
        c.get("/api/session")
        headers = {"Authorization": "Bearer " + CODE}
        for i in range(22):
            body = {"request_id": uuid4().hex, "text": f"app {i}"}
            response = c.post("/api/projects", json=body, headers=headers)
            assert response.status_code == 200
        assert len(c.get("/api/projects").json()) == 22
        assert c.post("/api/projects", json=body).status_code == 401
        c.cookies.clear()
        c.get("/api/session")
        assert c.get("/api/projects", headers=headers).json() == []
        assert c.post("/api/internal/claim", json={}, headers=headers).status_code == 404
