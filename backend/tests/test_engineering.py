"""Shared delivery guarantees, independent of any one generated application."""

import json
import os
import threading
from types import SimpleNamespace

import pytest

from app import coding
from app.agents import Agents
from app.engineering import context, design
from app.workspace import base


def brief(style="organic"):
    return dict(
        style=style,
        layout="主图和标题；手机先显示主操作",
        background=None,
        foreground=None,
        accent="#445566",
    )


def test_project_design_roundtrip_and_no_markup_in_css():
    files = base()
    theme = design.install(files, brief(), {}, True)
    assert (
        theme["tokens"]["accent"] == "#445566" and "--atoms-accent: #445566" in files[design.SHEET]
    )
    original = dict(files)
    assert design.install(files, None, {}, False) == theme
    assert files == original
    other = design.install(files, brief("workspace"), {}, False)
    assert other["tokens"]["radius"] != theme["tokens"]["radius"]
    assert files[design.ENTRY].count(design.IMPORT) == 1
    assert design.reference(original) == theme
    with pytest.raises(ValueError):
        design.install(files, dict(brief(), accent="red; @import url(tracker)"), {}, False)
    with pytest.raises(ValueError, match="Read-only|Invalid"):
        coding.feedback(
            files, coding.Tool(tool="delete", path=design.SHEET, find="", value=""), {}, []
        )
    design.install(files, dict(brief(), layout="</style><script>"), {}, False)
    assert "</style>" not in files[design.SHEET]


def test_purpose_scoped_inputs_keep_requirements_and_remove_stale_source():
    files = base()
    files["backend/app/models.py"] = "PRIVATE_UNUSED_MODEL" * 400
    files["frontend/src/Panel.tsx"] = "\n" * 84 + "targeted current component"
    plan = {"requirements": [{"proof": "visible"}], "acceptance": ["不得超过 300"]}
    req = {
        "用户": "调整局部颜色",
        "计划": plan,
        "当前接口": {"GET /private": "prior API detail"},
        "页面": "Old snapshot",
        "已有项目": True,
        "项目规则": "old",
        "定位": {"file": "src/Panel.tsx", "line": 85},
    }
    data = context.prepare(req, files, files, [], True)
    assert data["上下文模式"] == "edit"
    encoded = json.dumps(data)
    assert "targeted current component" in encoded
    assert all(
        t not in encoded for t in ["PRIVATE_UNUSED_MODEL", "Old snapshot", "prior API detail"]
    )
    assert data["项目规则"] == files["AGENTS.md"]
    assert data["任务"]["计划"] == plan and "read" in data["可用工具"]
    assert "计划" not in context.routing(req) and "页面" not in context.routing(req)
    failed = [{"expected": "300", "actual": "301"}]
    repair = context.prepare({**req, "当前失败证据": failed}, files, files, [], True)
    assert repair["上下文模式"] == "repair"
    assert repair["任务"]["当前失败证据"] == failed
    assert "prior API detail" in json.dumps(repair)
    assert "PRIVATE_UNUSED_MODEL" in json.dumps(repair)


def test_tool_window_preserves_error_and_most_recent_read():
    earlier = {"tool": "search", "result": ["a" * 9000]}
    latest = {"tool": "read", "result": "b" * 8000}
    error = {"tool": "patch", "error": "missing text"}
    rows = context.tool_results([earlier, error, latest])
    assert rows[-1] == latest and rows[1] == error and rows[0] != earlier
    assert "省略" in rows[0]["result"] and len(earlier["result"][0]) == 9000


def test_role_model_denial_is_metered_and_not_retried_on_resume(monkeypatch):
    import httpx
    from openai import NotFoundError

    monkeypatch.setenv("ATOMS_LEADER_MODEL", "strong")
    calls = []

    def parse(**kwargs):
        calls.append(kwargs["model"])
        if kwargs["model"] == "strong":
            raise NotFoundError(
                "model unavailable",
                response=httpx.Response(404, request=httpx.Request("POST", "https://example.org")),
                body={"code": "model_not_found"},
            )
        return SimpleNamespace(output_parsed=coding.Advice(answer="ok"), usage=None)

    agent = Agents.__new__(Agents)
    agent.api = SimpleNamespace(responses=SimpleNamespace(parse=parse))
    agent.config = SimpleNamespace(openai_model="regular", hosted=True)
    agent.lock = threading.Lock()
    agent.usage = dict(calls=0, input_tokens=0, output_tokens=0)
    for _ in range(2):
        assert agent.ask(coding.Advice, "", {}).answer == "ok"
    assert calls == ["strong", "regular", "regular"]
    assert agent.usage["calls"] == 3 and agent._pending_tokens == 0
    assert not agent._unavailable(SimpleNamespace(code="insufficient_quota"), "strong")


@pytest.mark.skipif(os.getenv("ATOMS_LINUX_TESTS") != "1", reason="Requires isolated Chromium")
def test_final_check_runs_real_mobile_and_desktop_and_keeps_script_navigation(tmp_path):
    from app.config import Settings
    from app.executor import execute
    from app.runtime import BuildError

    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    files = base()
    design.install(files, brief(), {}, True)
    path = "frontend/src/App.tsx"
    files[path] = """
import { useState } from 'react'
export default function App(){
 const [open,show]=useState(false)
 return <main><h1>Studio</h1><a href="#details">Details</a>
 <a href="#" onClick={e=>{e.preventDefault();show(true)}}>Open</a>
 <p id="details">{open?'View':'Start'}</p></main>
}"""
    result = execute(cfg, files, "build", integrity=True)
    report = result["surface"]["integrity"]
    assert report["widths"] == [1280, 390] and report["probes"] == 2
    assert not report["defects"] and result["checks"]["页面完整性"] == "passed"
    files[path] = (
        'export default function App(){return <main><a href="#missing">Lost</a><img src="data:image/png,broken" alt="Banner" /></main>}'
    )
    files["frontend/src/styles.css"] = "@media(max-width:480px){main{min-width:800px}}"
    with pytest.raises(BuildError) as error:
        execute(cfg, files, "build", integrity=True)
    for term in ("无效导航", "无法加载图片", "390px 页面横向溢出"):
        assert term in str(error.value)


def test_version_context_stops_at_restore_and_limits_to_one_project(tmp_path):
    from app.config import Settings
    from app.db import Base, Project, Run, Version, database

    sessions = database(Settings(_env_file=None, data_dir=tmp_path, hosted=False, database_url=""))
    Base.metadata.create_all(sessions.kw["bind"])
    with sessions.begin() as db:
        for pid in ("one", "two"):
            db.add(Project(id=pid, title=pid, owner=pid))
            db.flush()
            for n in range(1, 6):
                r = Run(
                    owner=pid,
                    project_id=pid,
                    request_id=f"{pid}-{n}",
                    text="old",
                    mode="restore" if n == 3 else "build",
                    base_version=n - 1,
                    scope={"restore": 1} if n == 3 else {},
                    result={"plan": {"goal": pid}},
                )
                db.add(r)
                db.flush()
                db.add(Version(project_id=pid, number=n, run_id=r.id, commit=str(n), artifact=pid))
        rows = context.recent_versions(db, "one", 4)
        assert [e["version"] for e in rows] == [4, 3]
        assert rows[-1]["restoredFrom"] == 1 and all(r["goal"] == "one" for r in rows)
