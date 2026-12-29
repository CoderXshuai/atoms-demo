"""Exercise the same ordered tools and serializable state used across queue deliveries."""

import json
from types import SimpleNamespace

import pytest

from app import coding
from app.engineering import context, turns
from app.workspace import base, signature

APP = "frontend/src/App.tsx"
CSS = "frontend/src/styles.css"


class Session:
    def __init__(self):
        self.files = base()
        self.original = dict(self.files)
        self.previous = []
        self.memory = {}
        self.calls = 0

    def check(self):
        self.calls += 1

    def next(self, *actions):
        def ask(contract, instruction, dialogue):
            self.dialogue = dialogue
            return contract(
                progress="工作中",
                actions=[dict(tool=t, path=p, find=q, value=v) for t, p, q, v in actions],
            )

        before = turns.revisions(self.files)
        ready, _, results = coding.edit(
            SimpleNamespace(ask=ask),
            {"_turn": self.memory},
            self.files,
            self.original,
            self.previous,
            self.check,
        )
        assert not ready
        turn = turns.record(self.memory, before, self.files, results)
        self.memory = json.loads(json.dumps(turn))
        self.previous = list(turns.current_results(results, self.files))
        return turn


def test_alternating_reads_and_equivalent_windows_stop_but_new_evidence_resets():
    s = Session()
    a = ("read", APP, "", "")
    b = ("read", CSS, "", "")
    assert s.next(a, b)["stalled"] == 0
    assert s.next(b, ("read", APP, "1", ""))["repeated"] == 2
    stalled = s.next(a)
    assert stalled["stalled"] == 2 and not stalled["handoff"]
    assert "暂停" in s.dialogue["操作提示"]
    assert not s.next(("write", APP, "", "a\nb\nc"))["stalled"]
    assert s.next(a)["repeated"] == 0
    assert s.next(("read", APP, "2", ""))["stalled"] == 0
    assert s.next(("search", "", "missing-one", ""))["stalled"] == 0
    assert s.next(("search", "", "missing-two", ""))["stalled"] == 0


def test_self_check_reused_after_read_only_gap_until_source_changes():
    s = Session()
    check = ("check", "", "", "")
    read = ("read", CSS, "", "")
    s.next(("write", CSS, "", "body{color:red}"), check)
    assert not s.next(read)["handoff"]
    assert s.next(("command", "frontend-tests", "", ""))["handoff"]
    assert s.calls == 1 and s.previous[0]["reused"]
    assert s.memory["checked"] == signature(s.files)
    edited = s.next(("write", CSS, "", "body{color:blue}"))
    assert not edited["checked"] and not edited["handoff"]
    s.next(check)
    assert s.calls == 2
    assert not s.next(("patch", CSS, "missing", "new"))["checked"]
    assert not s.next(read)["handoff"]


def test_unchanged_stage_or_reverted_edit_cannot_auto_finish():
    for revert in (True, False):
        s = Session()
        if revert:
            s.next(("write", APP, "", "updated"))
            s.next(("write", APP, "", s.original[APP]))
        s.next(("check", "", "", ""))
        for _ in range(3):
            last = s.next(("read", APP, "", ""))
        assert not last["handoff"] and last["stalled"] == 2


def test_novel_reads_continue_and_old_windows_follow_the_live_tree():
    s = Session()
    s.next(("write", APP, "", "first\nsecond\nlast"), ("check", "", "", ""))
    s.next(("read", APP, "second", ""))
    second = s.next(("read", CSS, "", ""))
    assert not second["handoff"] and not second["stalled"]
    s.next(("read", APP, "2", ""))
    assert s.dialogue["此前读取的有效片段"] == [{"path": APP, "line": 2, "text": "second\nlast"}]
    assert "second" not in json.dumps(s.memory)
    s.next(("write", APP, "", "current"))
    s.next(("read", CSS, "", ""))
    assert "second" not in json.dumps(s.dialogue)


def test_context_drops_superseded_windows_and_pins_rules_and_failures():
    s = Session()
    s.files[APP] = "old-content" * 500
    s.next(("read", APP, "", ""), ("write", APP, "", "new-content"))
    req = {"用户": "保留需求", "计划": {"acceptance": ["原文要求"]}, "_turn": s.memory}
    reduced = context.prepare(req, s.files, s.original, s.previous, True)
    assert reduced["当前源码节选"] == {APP: "new-content"}
    assert reduced["项目规则"] == s.files["AGENTS.md"]
    assert reduced["任务"]["计划"] == req["计划"]
    assert "_turn" not in reduced["任务"] and "old-content" not in json.dumps(reduced)
    assert "old-content" not in json.dumps(s.memory)
    assert len(json.dumps(reduced)) < len(
        json.dumps(
            context.prepare(
                {"用户": "保留需求", "计划": req["计划"]}, s.files, s.original, s.previous, True
            )
        )
    )
    s.next(("read", APP, "", ""), ("read", APP, "1", ""))
    req.update(_turn=s.memory, 当前失败证据=[{"expected": "z", "actual": "y"}])
    data = context.prepare(req, s.files, s.original, s.previous, True)
    assert len(data["上一次工具结果"]) == 1
    assert data["任务"]["当前失败证据"] == req["当前失败证据"]
    assert data["本轮文件变动"] == [] and not data["当前源码节选"]


@pytest.mark.parametrize("verified", [False, True])
def test_queue_redelivery_keeps_guard_and_only_schedules_independent_build(
    tmp_path, monkeypatch, verified
):
    from app import pipeline

    state = dict(_phase="code", _design=[], plan={}, _direction={"strategy": "custom"})
    job = dict(id="job", scope={}, mode="build", result=state, text="新建页面", previous=[])
    events = []
    work = set()
    config = SimpleNamespace(data_dir=tmp_path, hosted=True, ai=True)

    def emit(actor, kind, message, status, **data):
        job["result"].update(json.loads(json.dumps(data["details"])))
        if "checkpoint" in data:
            job["result"]["_work"] = data["checkpoint"]["artifact"]
            work.add(job["result"]["_work"])
        events.append((kind, status, data["pause"]))

    def edit(roles, request, files, original, previous, build):
        step = job["result"].get("_step", 0)
        if step == 0 and verified:
            files[APP] = "export default function App(){return <h1>Hello</h1>}"
            return False, "self-check", [dict(tool="check", path="", checked=signature(files))]
        paths = [APP, CSS] if step % 2 == 0 else [CSS, APP]
        return False, "review", [dict(tool="read", path=k, result=files[k]) for k in paths]

    monkeypatch.setattr(pipeline, "Agents", lambda cfg: SimpleNamespace(usage={}))
    monkeypatch.setattr(pipeline.coding, "edit", edit)
    for _ in range(3):
        flow = SimpleNamespace(
            job=job, config=config, repairs=0, emit=emit, download=lambda key: tmp_path / key
        )
        pipeline.perform(flow, None)
    assert state["_phase"] == ("build" if verified else "code")
    assert events[-1] == (
        ("tools", "checking", True) if verified else ("no_progress", "blocked", False)
    )
    assert len(work) == 3 and state["toolHistory"][-1]["repeated"] == 2
    assert state["toolHistory"][-1]["handoff"] == verified
    assert not state.get("suite") and "_sealed" not in state
