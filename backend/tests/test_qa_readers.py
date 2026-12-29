"""Checks for the platform's QA compiler and its restricted retry."""

import json
from copy import deepcopy

import pytest

from app import acceptance
from app import observations as qa
from app.runtime import ExecutionError
from app.workspace import signature


def step(action, value, target="data"):
    return dict(action=action, target=target, value=value)


def check(steps, expected="saved"):
    return dict(
        title="verify", steps=steps, target="data", expected=expected, rules=[1], contains=True
    )


def test_prepare_retains_input_and_never_changes_a_declared_default():
    suite = [check([step("wait", "17"), step("fill", "17"), step("click", "", "submit")])]
    before = deepcopy(suite)
    node = dict(test="data", empty=True, type="text")
    revised, changes = qa.prepare(suite, [node], "选择数量")
    assert suite == before and changes[0]["before"] == before[0]["steps"]
    assert [s["action"] for s in revised[0]["steps"]] == ["fill", "wait", "click"]
    assert revised[0]["steps"][1]["value"] == "17"
    for dom, goal in [
        ([node], "要求默认值17"),
        ([node, node], ""),
        ([dict(node, empty=False)], ""),
    ]:
        assert qa.prepare(suite, dom, goal) == (suite, [])


def test_display_readers_keep_literals_and_scope_before_freeze():
    visible = {"requirements": [{"proof": "visible"}]}
    reject = {"requirements": [{"proof": "rejection"}]}
    home = check([], "价格 时间 地点")
    invalid = dict(check([step("click", "", "submit")], "error"), target="form-error")
    goal = "展示价格、时间和地点。"
    before = deepcopy([home, invalid])
    compiled, audit = qa.prepare([home], [], goal, visible)
    assert compiled[0]["readAs"] == "headings" and audit
    error = "非法输入提示错误，不得新增记录。"
    compiled, audit = qa.prepare([invalid], [], error, reject)
    assert compiled[0]["readAs"] == "validation" and audit
    assert compiled[0]["expected"] == "error" and before == [home, invalid]
    for case, text, plan in (
        (home, "标题原样展示价格 时间 地点", visible),
        (home, "展示价格和时间", visible),
        (check([], "1000 8.00"), "1000 克，8.00 元", visible),
        (invalid, "非法输入提示错误，必须显示 error", reject),
        (invalid, "非法输入提示错误「输入不对」", reject),
        (invalid, error, visible),
        (dict(invalid, steps=[]), error, reject),
        (dict(invalid, target="result"), error, reject),
        (dict(invalid, expected="只允许正整数"), error, reject),
    ):
        assert qa.prepare([case], [], text, plan) == ([case], [])


def test_real_browser_distinguishes_titles_and_new_rejections(tmp_path):
    import os

    if os.getenv("ATOMS_LINUX_TESTS") != "1":
        pytest.skip("Requires isolated Chromium")
    from app.config import Settings
    from app.executor import execute
    from app.workspace import assemble

    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    html = """<main data-test="data"><h2>日期</h2>星期一<h2>地点</h2>广场
    <h2 hidden>票价</h2>票价<div data-test="records">old</div>
    <div data-test="form-error" role="alert">请检查输入</div>
    <button data-test="noop">No change</button>
    <button data-test="ok" onclick="document.querySelector('[role=alert]').innerText='已保存'">Save</button>
    <button data-test="reject" onclick="document.querySelector('[role=alert]').innerText='请输入正整数'">Reject</button>
    <button data-test="write" onclick="document.querySelector('[role=alert]').innerText='请输入正整数';document.querySelector('[data-test=records]').innerText='new'">Bad write</button></main>"""
    home, _ = qa.prepare(
        [check([], "日期 地点"), check([], "日期 票价")],
        [],
        "显示日期、地点和票价",
        {"requirements": [{"proof": "visible"}]},
    )
    draft = [
        dict(
            check([step("watchUnchanged", "old", "records"), step("click", "", action)], "error"),
            target="form-error",
        )
        for action in ("reject", "noop", "ok", "write")
    ]
    forms, _ = qa.prepare(
        draft, [], "非法输入提示错误，不得新增记录", {"requirements": [{"proof": "rejection"}]}
    )
    cases = [dict(c, title=str(i)) for i, c in enumerate(home + forms)]
    rows = execute(cfg, assemble([]), "qa", html=html, cases=cases)["checks"]
    assert [r["passed"] for r in rows] == [True, False, True, False, False, False], rows


def test_rebind_new_validation_only_on_fresh_independent_run(tmp_path):
    import os

    if os.getenv("ATOMS_LINUX_TESTS") != "1":
        pytest.skip("Requires isolated Chromium")
    from app.config import Settings
    from app.executor import execute
    from app.workspace import assemble

    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    html = """<main><form><input data-test="name">
      <button type="button" data-test="go" onclick="show()">Confirm</button></form>
      <p data-test="records">original</p><p data-test="local-error"></p>
      <p data-test="other-error"></p><p data-test="prior-error">请输入原有字段</p></main>
      <script>function show() {
        const v=document.querySelector('input').value
        const el=t=>document.querySelector('[data-test='+t+']')
        if(v!=='noop') el('local-error').innerText=v==='network'?'网络连接无效':'请填写有效名称'
        if(v==='ambiguous') el('other-error').innerText='请选择类型'
        if(v==='write') el('records').innerText='original + extra'
      }</script>"""
    draft = [
        dict(
            check(
                [
                    step("watchUnchanged", "original", "records"),
                    step("fill", v, "name"),
                    step("click", "", "go"),
                    step("wait", "NONEMPTY", "remote-error"),
                ],
                "original",
            ),
            target="records",
            title=v,
        )
        for v in ["reject", "ambiguous", "network", "noop", "write"]
    ]
    cases, _ = qa.prepare(draft, [], "非法输入提示错误", {"requirements": [{"proof": "rejection"}]})
    original = deepcopy(cases)

    def verify(batch):
        return execute(cfg, assemble([]), "qa", html=html, cases=batch)["checks"]

    failures = verify(cases)
    assert not any(r["passed"] for r in failures), failures
    fixes = qa.repair_readers(cases, failures)
    assert [item["index"] for item in fixes] == [0, 4], failures
    assert fixes[0]["validationTarget"] == "local-error"
    assert not qa.repair_readers(draft, failures)
    with pytest.raises(ExecutionError):
        qa.executable(cases, [dict(fixes[0], value="changed")])
    again = qa.executable(cases, fixes)
    rows = verify([again[0], again[4]])
    assert rows[0]["passed"] and not rows[1]["passed"], rows
    assert "local-error" in str(rows[0]["observations"])
    assert cases == original


def test_reject_contradictory_or_malformed_readers():
    with pytest.raises(ValueError, match="同时"):
        acceptance.bind_browser_checks(
            [check([step("watchRemoval", "saved"), step("click", "", "add")])], {}
        )
    for expr in ("ROWS:[]", 'ROWS:[["A"]]', 'ROWS:[["A",""]]', "MIN_ROWS:0", "MIN_ROWS:100"):
        with pytest.raises(ValueError):
            acceptance.bind_browser_checks([check([], expr)], {})
    check1 = check([step("watchUnchanged", "saved"), step("click", "", "add")])
    assert acceptance.bind_browser_checks([check1], {}) == [check1]


def test_writing_nothing_is_not_removing_existing_data():
    draft = [
        check(
            [
                step("watchRemoval", "saved"),
                step("click", "", "add"),
                step("wait", "invalid", "error"),
            ]
        )
    ]
    rule = "输入非法时不得写入记录。"
    plan = {"acceptance": [rule]}
    fixed, audit = qa.guard_rejections(draft, plan, rule)
    assert audit[0]["before"] == draft[0]["steps"]
    assert fixed[0]["steps"][0]["action"] == "watchUnchanged"
    assert fixed[0]["expected"] == draft[0]["expected"]
    for text in ("删除后不得写入记录", "显示提示"):
        assert qa.guard_rejections(draft, plan, text) == (draft, [])
    assert qa.guard_rejections(draft, {"acceptance": ["自动隐藏"]}, rule) == (draft, [])


def test_only_agreed_examples_can_be_required_in_a_static_list():
    plan = {"acceptance": ["至少三条"], "requirements": [{"proof": "visible"}]}
    catalog = [{"test": "data", "row": "li"}]
    acceptance.check_display_examples([check([], "MIN_ROWS:3")], plan, "列出书籍", catalog)
    acceptance.check_display_examples([check([], "三国演义")], plan, "包含三国演义", catalog)
    with pytest.raises(ValueError, match="示例文案"):
        acceptance.check_display_examples([check([], "三国演义")], plan, "列出书籍", catalog)


def test_nested_list_does_not_turn_page_or_section_into_records_on_resume():
    plan = {"acceptance": ["展示目录"], "requirements": [{"proof": "visible"}]}
    dom = [
        dict(test="home", tag="main", row="book-item"),
        dict(test="catalog", tag="section", row="book-item"),
        dict(test="book-list", tag="div", row="book-item"),
        dict(test="book-item", tag="article"),
    ]
    draft = dict(
        check(
            [step("wait", "关于我们", "home"), step("wait", "本周推荐", "catalog")], "MIN_ROWS:2"
        ),
        target="book-list",
    )
    acceptance.check_display_examples([draft], plan, "展示目录", dom)
    for target in ["book-list", "book-item"]:
        wrong = dict(draft, steps=[step("wait", "三国演义", target)])
        with pytest.raises(ValueError, match="第 1 步 .*示例文案"):
            acceptance.check_display_examples([wrong], plan, "展示目录", dom)
    with pytest.raises(ValueError, match="最终断言 .*示例文案"):
        acceptance.check_display_examples([dict(draft, expected="红楼梦")], plan, "展示目录", dom)


def test_browser_assigns_rows_only_to_nearest_control(tmp_path):
    import os

    if os.getenv("ATOMS_LINUX_TESTS") != "1":
        pytest.skip("Requires isolated Chromium")
    from app.config import Settings
    from app.executor import execute
    from app.workspace import assemble

    files = assemble([])
    files["frontend/src/App.tsx"] = """export default function App() {
      return <main data-test="home"><section data-test="catalog"><h2>Books</h2>
        <div data-test="titles"><div><article data-test="volume">Story</article></div></div>
        <table data-test="prices"><tbody><tr><td>12</td></tr></tbody></table>
      </section></main>
    }"""
    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    dom = execute(cfg, files, "build")["surface"]["dom"]
    rows = {n["test"]: n["row"] for n in dom if n.get("row")}
    assert rows == {"titles": "volume", "prices": "tr"}


def test_repair_does_not_print_the_checker_language():
    from app.coding import leaked_assertion

    path = "frontend/src/List.tsx"
    ui = {path: '<p>ROWS:[["1","2"]]</p>'}
    assert leaked_assertion(ui, {}, "显示记录") == path
    assert leaked_assertion(ui, ui, "显示记录") is None
    assert leaked_assertion(ui, {}, "解释 ROWS:[[1,2]]") is None
    assert leaked_assertion({path: "<p>{amount} 元</p>"}, {}, "显示记录") is None


def test_initial_visibility_does_not_demand_prefilled_input():
    cases = [check([step("wait", "NONEMPTY", "q")])]
    controls = [dict(test="q", tag="input", type="text", empty=True)]
    plan = {
        "acceptance": ["初始页面存在数量输入框与确认按钮"],
        "requirements": [{"proof": "visible"}],
    }
    prepared, audit = qa.prepare(cases, controls, "填写数量后提交", plan)
    assert prepared[0]["steps"][0]["readAs"] == "editable" and audit
    assert prepared[0]["steps"][0]["value"] == "NONEMPTY"
    for text in ("输入框初始值为 1", "默认填入 42", "必须非空", "自动填入当天日期"):
        assert qa.prepare(cases, controls, text, plan) == (cases, [])
    assert qa.prepare([check([step("wait", "42", "q")])], controls, "", plan)[1] == []
    assert (
        qa.prepare(
            [check([step("click", "", "go"), step("wait", "NONEMPTY", "q")])],
            controls,
            "",
            plan,
        )[1]
        == []
    )
    assert qa.prepare(cases, controls * 2, "", plan) == (cases, [])
    assert qa.prepare(
        cases, controls, "", {**plan, "requirements": [{"proof": "calculation"}]}
    ) == (cases, [])


def test_generic_api_rejection_keeps_status_exact_fields_and_zero_writes():
    from checks.probe import matches_scenario

    def response(text, code=422, count=0):
        return json.dumps(
            [
                {"status": [code], "field": "detail", "value": text},
                {"table": "requests", "count": count},
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        )

    plan = {"requirements": [{"proof": "rejection"}]}
    case = {"rules": [1], "requests": [{"field": "detail"}], "expected": response("错误提示")}
    exact = deepcopy(case)
    acceptance.bind_rejection_messages([exact], plan, "非法输入提示错误「错误提示」")
    assert exact == case
    acceptance.bind_rejection_messages([case], plan, "非法输入提示错误，不得写入记录")
    assert matches_scenario(case, response("数量必须为正数"))
    assert not matches_scenario(exact, response("数量必须为正数"))
    assert case["expected"] == exact["expected"]
    for text in ("已保存", "错误提示", "error", "", None, 17):
        assert not matches_scenario(case, response(text))
    assert not matches_scenario(case, response("数量必须为正数", 400))
    assert not matches_scenario(case, response("数量必须为正数", count=1))


def test_real_browser_requires_operable_input_on_a_blank_form(tmp_path):
    import os

    if os.getenv("ATOMS_LINUX_TESTS") != "1":
        pytest.skip("Requires isolated Chromium")
    from app.config import Settings
    from app.executor import execute
    from app.workspace import assemble

    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    html = """<input data-test="q"><input data-test="off" disabled>
        <input data-test="locked" readonly><div data-test="fake">Edit</div>"""
    plan = {"acceptance": ["可见输入框"], "requirements": [{"proof": "visible"}]}
    targets = ["q", "off", "locked", "fake"]
    dom = [dict(test=t, tag="input", type="text", empty=True) for t in targets]
    draft = [dict(check([], "NONEMPTY"), target=t, title=t) for t in targets]
    cases, _ = qa.prepare(draft, dom, "输入数量", plan)
    cases.append(dict(draft[0], title="explicitly require a nonempty value"))
    rows = execute(cfg, assemble([]), "qa", html=html, cases=cases)["checks"]
    assert [r["passed"] for r in rows] == [True, False, False, False, False], rows


def test_real_browser_checks_bound_units_and_fills_before_nonempty(tmp_path):
    import os

    if os.getenv("ATOMS_LINUX_TESTS") != "1":
        pytest.skip("Requires isolated Chromium")
    from app.config import Settings
    from app.executor import execute
    from app.workspace import assemble

    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    fields = [
        ("11 克", "9.00 元"),
        ("11 千克", "9.00 元"),
        ("11 克", "9.0 元"),
        ("111 克", "9.00 元"),
        ("11 克", "19.00 元"),
    ]
    html = '<input data-test="n">' + "".join(
        f'<ul data-test="r{i}"><li><span>{weight}</span><b>{fee}</b></li></ul>'
        for i, (weight, fee) in enumerate(fields)
    )
    html += '<ul data-test="split"><li><span>11 克</span><b>19.00 元</b></li><li><span>12 克</span><b>9.00 元</b></li></ul>'
    expected = 'ROWS:[["11","9.00"]]'
    cases = [
        dict(
            check([step("wait", "NONEMPTY", "n"), step("fill", "11", "n")], expected),
            title=k,
            target=k,
        )
        for k in ["r0", "r1", "r2", "r3", "r4", "split"]
    ]
    dom = [dict(test="n", tag="input", empty=True, type="text")]
    plan = {"acceptance": ["输入11 克，计算为 9.00 元。"]}
    prepared, changes = qa.prepare(cases, dom, "计费", plan)
    assert changes and prepared[0]["steps"][0]["action"] == "fill"
    assert cases[0]["steps"][0]["action"] == "wait"
    assert "rowUnits" not in qa.prepare(cases, dom, "显示纯数字", plan)[0][0]
    rows = execute(cfg, assemble([]), "qa", html=html, cases=prepared)["checks"]
    assert [r["passed"] for r in rows] == [True, False, False, False, False, False], rows


def test_browser_checks_labelled_measurements_in_one_record(tmp_path):
    import os

    if os.getenv("ATOMS_LINUX_TESTS") != "1":
        pytest.skip("Requires isolated Chromium")
    from app.config import Settings
    from app.executor import execute
    from app.workspace import assemble

    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    samples = [
        ["人数：21 人", "用时: 3.50 小时", "登记：09:18"],
        ["人数：121 人", "用时：3.50 小时"],
        ["人数：21 人", "用时：3.5 小时"],
        ["人数：21 人", "用时：3.50 分钟"],
        ["人数：21 人", "原用时：3.50 小时", "新用时：4.00 小时"],
        ["人数：21 人", "用时：3.50 小时未确认"],
    ]
    html = "".join(
        f'<ul data-test="row{i}"><li>' + "".join(f"<p>{v}</p>" for v in row) + "</li></ul>"
        for i, row in enumerate(samples)
    )
    plan = {"acceptance": ["展示 21 人和 3.50 小时"]}
    bare = 'ROWS:[["21","3.50"]]'
    measured = 'ROWS:[["21 人","3.50 小时"]]'
    draft = [dict(check([], bare), target=f"row{i}", title=str(i)) for i in range(len(samples))]
    draft.append(
        dict(check([step("wait", measured, "row0")], measured), target="row0", title="with units")
    )
    cases, _ = qa.prepare(draft, [], "按人统计", plan)
    assert cases[-1]["expected"] == measured and cases[-1]["steps"] == draft[-1]["steps"]
    cases.extend(qa.prepare([dict(draft[0], title="strict")], [], "逐字显示", plan)[0])
    rows = execute(cfg, assemble([]), "qa", html=html, cases=cases)["checks"]
    assert [r["passed"] for r in rows] == [True, False, False, False, False, False, True, False], (
        rows
    )


def test_explicit_retry_verifies_sealed_build_after_reader_upgrade(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app import executor, history
    from app.config import Settings
    from app.db import Run, uid
    from app.engine import Flow
    from app.main import create_app
    from app.workspace import base

    cfg = Settings(
        _env_file=None,
        data_dir=tmp_path,
        hosted=False,
        database_url="",
        worker_url="",
        openai_api_key="unit-test",
        openai_model="unit-test",
        secure_cookie=False,
        demo_access_key="unit-demo",
    )
    app = create_app(cfg, start_worker=False)
    headers = {"X-Atoms-Client": "workbench", "Authorization": "Bearer unit-demo"}
    goal = "展示 21 人与 3.50 小时"
    spec = 'ROWS:[["21 人","3.50 小时"]]'
    suite = [check([], spec), dict(check([], "ok"), title="unaffected")]
    seen = '[["人数：21 人","用时：3.50 小时"]]'
    files, key = base(), uid()
    commit = history.save(tmp_path, key, files, "<main></main>")
    sealed = dict(artifact=key, commit=commit, manifest=signature(files), schema={"studio": True})
    report = dict(
        attempt=0,
        candidateId=key,
        commit=commit,
        manifest=signature(files),
        executionId=uid(),
        suiteId=signature(suite),
        testRevision=qa.test_revision(suite, {}, []),
        checks=[
            dict(title="verify", expected=spec, actual=seen, passed=False),
            dict(title="unaffected", expected="ok", actual="ok", passed=True),
        ],
    )
    state = dict(
        _sealed=sealed,
        draft=key,
        _phase="build",
        suite=suite,
        suiteId=signature(suite),
        plan={"acceptance": [goal]},
        reports=[report],
        error="failed repair build",
    )
    for mutation in ("unrelated", "wrong revision", "already retried", "new number"):
        bad = deepcopy(state)
        if mutation == "unrelated":
            bad["reports"][0]["checks"][1]["passed"] = False
        elif mutation == "wrong revision":
            bad["reports"][0]["testRevision"] = uid()
        elif mutation == "already retried":
            bad["retryEvidence"] = {"commit": commit}
        else:
            bad["reports"][0]["checks"][0]["actual"] = '[["人数：210 人","用时：3.5 小时"]]'
        assert not qa.measurement_retry(bad, goal, 1)

    executed = []

    def run(config, source, action, **kwargs):
        if action == "upgrade":
            return dict(schema={}, snapshot="UEdETVA=", elapsed=1)
        assert action == "qa" and source == files
        cases = kwargs["cases"]
        executed.append(cases)
        assert cases[0]["rowUnits"] == {"21 人": "人", "3.50 小时": "小时"}
        assert cases[0]["expected"] == spec and cases[1] == suite[1]
        return dict(checks=[{**row, "passed": True} for row in report["checks"]], elapsed=1)

    monkeypatch.setattr(executor, "execute", run)
    monkeypatch.setattr("app.instances.save_data", lambda *_: uid())
    with TestClient(app, headers=headers) as client:
        client.get("/api/session")
        client.post("/api/projects", json=dict(text=goal, request_id=uid())).raise_for_status()
        log = app.state.journal
        job = log.claim()
        log.update(
            job,
            seq=job["seq"] + 1,
            actor="QA",
            kind="freeze",
            message="ready",
            status="testing",
            details=state,
            candidate=sealed,
        )
        log.update(
            job,
            seq=job["seq"] + 2,
            actor="Engineer",
            kind="repair",
            message="repair",
            status="repairing",
            repair=True,
        )
        log.update(
            job,
            seq=job["seq"] + 3,
            actor="Engineer",
            kind="build_failed",
            message="stop",
            status="failed",
        )
        reply = client.post("/api/runs/" + job["id"] + "/retry", json=dict(request_id=uid()))
        reply.raise_for_status()
        retry = log.claim()
        assert retry["repairs"] == 1 and retry["result"]["_phase"] == "recheck"
        assert retry["result"]["suite"] == suite and "reports" not in retry["result"]
        Flow(cfg, log, retry).execute()
        with log.sessions() as db:
            old, new = db.get(Run, job["id"]), db.get(Run, retry["id"])
            assert old.status == "failed" and old.result["reports"] == [report]
            assert new.status == "delivered" and new.repairs == 1 and len(executed) == 1
            latest = new.result["reports"][-1]
            assert latest["commit"] == commit and latest["suiteId"] == report["suiteId"]
            assert latest["testRevision"] != report["testRevision"]
            assert latest["executionId"] != report["executionId"]


def test_browser_checks_painted_background_not_covered_css_or_accent(tmp_path):
    import os

    if os.getenv("ATOMS_LINUX_TESTS") != "1":
        pytest.skip("Requires isolated Chromium")
    from app.config import Settings
    from app.executor import execute
    from app.workspace import assemble

    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    html = """<style>
    body{background:#ffe6cf;margin:0}
    main{min-height:100vh;background:radial-gradient(#ffe6cf,#f6c79b 42%,#e4a36b)}
    h1{margin:0;color:#b26330}
    @media(max-width:600px){main{background:linear-gradient(#cfe6ff,#88aaee)}}
    @media(max-width:430px){main{background:white}}
    </style><main><h1>Example</h1></main>"""
    cases = [
        dict(
            title=str(w),
            width=w,
            selector="body",
            target="page",
            expected="warm",
            contains=True,
            steps=[],
            appearance={"warm": "background"},
        )
        for w in (1280, 540, 390)
    ]
    rows = execute(cfg, assemble([]), "qa", html=html, cases=cases)["checks"]
    assert [r["passed"] for r in rows] == [True, False, False], rows
    assert all("暖色区域占屏幕" in r["actual"] for r in rows)


def test_response_id_must_match_value_and_type_and_cannot_prove_calculation():
    from checks.probe import scenario

    acceptance.validate_id_ref("$1.id", 2)
    for ref in ("$0.id", "$1.tokenId", "$1.total", "$1.id.extra", "$2.id"):
        with pytest.raises(ValueError):
            acceptance.validate_id_ref(ref, 2)
    requests = [
        dict(method="POST", path="x", body={}, parallel=False, field=""),
        dict(method="GET", path="x/$1.id", body=None, parallel=False, field="id"),
    ]
    expected = [{"status": [201]}, {"status": [200], "field": "id", "value": "$1.id"}]
    case = dict(requests=requests, expected=json.dumps(expected), queries=[], kind="scenario")
    assert not acceptance.supports(case, "calculation")
    for result in [17, "17", 18, "$1.id"]:

        def api(path, method, body, result=result):
            if method == "POST":
                return dict(code=201, data={"id": 17})
            assert path == "x/17"
            return dict(code=200, data={"id": result})

        assert (json.loads(scenario(case, api)) == expected) == (result == 17)


def test_single_row_repair_preserves_every_character_and_rejects_cross_matches():
    suite = [check([], "B12.00 元")]
    evidence = dict(target="data", value=suite[0]["expected"], records=[["B", "12:03", "12.00 元"]])
    readings = qa.repair_readers(suite, [dict(passed=False, diagnostic=evidence)])
    assert readings[0]["rows"] == [["B", "12.00元"]]
    assert "readers" not in suite[0]
    assert qa.test_revision(suite, {}, []) == signature([suite, {}])
    assert qa.test_revision(suite, {}, readings) != signature([suite, {}])
    assert qa.executable(suite, readings)[0]["expected"] == suite[0]["expected"]
    with pytest.raises(ExecutionError):
        qa.executable(suite, [dict(readings[0], rows=[["B", "15.00元"]])])
    assert qa.infer_fields("B12.00 元", [["B", "8.00 元"], ["C", "12.00 元"]]) is None
    assert qa.infer_fields("B12.00 元", [["B", "112.00 元"]]) is None
    assert qa.infer_fields("B12.00 元", [["B", "1", "2.00 元"]]) is None
    assert qa.infer_fields("ABC", [["A", "BC"], ["AB", "C"]]) is None
    assert qa.infer_fields("A1元B2元", [["A", "1元"], ["B", "2元"]]) == [["A", "1元"], ["B", "2元"]]


def test_real_browser_uses_dom_and_requires_same_row_and_unchanged_records(tmp_path):
    import os

    if os.getenv("ATOMS_LINUX_TESTS") != "1":
        pytest.skip("Requires isolated Chromium")
    from app.config import Settings
    from app.executor import execute
    from app.workspace import assemble

    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    html = """<div id="root" style="background:#fff2da;color:#502710"><p style="font-size:16px">Readable</p>
    <div data-test="empty">No entries</div><input data-test="q" placeholder="quantity">
    <div data-test="list"><div><h3>Items</h3><small>Latest</small></div>
    <div data-test="data-row"><span>One</span><b>11</b></div>
    <div data-test="data-row"><span>Two</span><b>22</b></div></div>
    <section><h2>Data</h2><div data-test="data"><article><b>B</b><time>12:03</time><strong>12.00</strong></article>
    <article><b>C</b><time>12:05</time><strong>7.00</strong></article></div></section>
    <button data-test="idle">idle</button><button data-test="change" onclick="document.querySelector('strong').innerText='4.00'">change</button></div>"""
    cases = [
        check([step("placeholder", "quantity", "q"), step("heading", "Data")], "MIN_ROWS:2"),
        check([step("wait", 'ROWS:[["C","7.00"]]')], 'ROWS:[["B","12.00"],["C","7.00"]]'),
        check([], 'ROWS:[["B","7.00"]]'),
        check([step("watchUnchanged", "B"), step("click", "", "idle")], "NONEMPTY"),
        check([step("watchUnchanged", "B"), step("click", "", "change")], "NONEMPTY"),
        check([], "B12.00"),
    ]
    plan = {
        "acceptance": ["手机暖色正文清晰，字号至少16px，对比度至少4.5:1"],
        "requirements": [{"proof": "visible"}],
    }
    (visual,) = acceptance.appearance_checks(plan)
    assert visual["width"] == 390
    cases += [
        dict(check([], "MIN_ROWS:1"), target="empty"),
        visual,
        dict(visual, appearance={"contrast": 21}),
        dict(visual, appearance={"readable": 18}),
        dict(
            check(
                [step("wait", 'ROWS:[["One","11"]]', "list")], 'TABLE:[["One","11"],["Two","22"]]'
            ),
            target="list",
        ),
        dict(check([], 'TABLE:[["One","11"]]'), target="list"),
        dict(check([], 'ROWS:[["One","22"]]'), target="list"),
    ]
    cases = [dict(c, title=str(i)) for i, c in enumerate(cases)]
    rows = execute(cfg, assemble([]), "qa", html=html, cases=cases)["checks"]
    assert [r["passed"] for r in rows] == [
        True,
        True,
        False,
        True,
        False,
        False,
        False,
        True,
        False,
        False,
        True,
        False,
        False,
    ], rows
    fixes = qa.repair_readers(cases, rows)
    assert len(fixes) == 1
    compiled = qa.executable(cases, fixes)
    passed = execute(cfg, assemble([]), "qa", html=html, cases=compiled[5:6])["checks"]
    assert passed[0]["passed"] and passed[0]["expected"] == "B12.00"


def test_form_ready_waits_require_a_real_fill_and_keep_later_value_checks():
    dom = [dict(test="field", tag="input", type="text", empty=True)]
    plan = {
        "acceptance": ["显示表单", "填写并提交"],
        "requirements": [{"proof": "visible"}, {"proof": "action"}],
    }
    wait = step("wait", "NONEMPTY", "field")
    cases = [
        dict(check([wait]), rules=[1, 2]),
        dict(check([wait, step("fill", "A", "field"), wait]), rules=[2]),
    ]
    prepared, audit = qa.prepare(cases, dom, "", plan)
    assert len(audit) == 2
    assert all(c["steps"][0]["readAs"] == "editable" for c in prepared)
    assert prepared[1]["steps"][-1] == wait
    assert qa.prepare(cases[:1], dom, "", plan) == (cases[:1], [])
    assert qa.prepare(cases, dom, "已有默认值", plan) == (cases, [])
    assert qa.prepare(cases, dom * 2, "", plan) == (cases, [])


def test_submit_guard_requires_the_same_field_control_and_error_before_freeze():
    def cycle(v):
        return [
            step("fill", v, "name"),
            step("click", "", "confirm"),
            step("wait", "invalid", "feedback-error"),
        ]

    case = dict(
        check(cycle("x") + cycle("y") + [step("fill", "z", "name")], "invalid"),
        target="feedback-error",
    )
    suite = [case]
    original = deepcopy(suite)
    plan = {"acceptance": ["点击确认后显示输入错误"]}
    completed, changes = qa.guard_submissions(suite, plan, "")
    assert suite == original and changes[0]["before"] == case["steps"]
    assert completed == [{**case, "steps": [*case["steps"], step("click", "", "confirm")]}]
    assert qa.guard_submissions(completed, plan, "") == (completed, [])
    for prompt in ("实时校验", "失焦时提示错误", "无需点击也要校验"):
        assert qa.guard_submissions(suite, plan, prompt) == (suite, [])
    for other in [
        dict(case, expected="another error"),
        dict(case, target="name"),
        dict(case, steps=case["steps"][:-1] + [step("select", "z", "location")]),
    ]:
        assert qa.guard_submissions([other], plan, "") == ([other], [])
    ambiguous = deepcopy(case)
    ambiguous["steps"][1]["target"] = "other"
    with pytest.raises(ValueError, match="触发操作"):
        qa.guard_submissions([ambiguous], plan, "")


def rejection_timing(button):
    return dict(
        check(
            [step("watchUnchanged", "B"), step("click", "", button), step("reload", "")],
            "invalid input",
        ),
        target="form-error",
        title=button,
    )


def test_transient_notice_needs_rejection_and_a_separate_no_write_observation():
    plan = {"requirements": [{"proof": "rejection"}]}
    cases = [rejection_timing("go")]
    prepared, audit = qa.prepare(cases, [], "提示错误且拒绝新增", plan)
    assert audit and prepared[0] == {**cases[0], "observeBeforeReload": True}
    for goal in ["刷新后仍然显示错误", "错误提示必须保留", "after reload still show error"]:
        assert qa.prepare(cases, [], goal, plan) == (cases, [])
    assert qa.prepare(cases, [], "", {"requirements": [{"proof": "action"}]}) == (cases, [])
    cases[0]["steps"].pop(0)
    assert qa.prepare(cases, [], "", plan) == (cases, [])


def test_real_browser_verifies_notice_then_unchanged_records_after_reload(tmp_path):
    import os

    if os.getenv("ATOMS_LINUX_TESTS") != "1":
        pytest.skip("Requires isolated Chromium")
    from app.config import Settings
    from app.executor import execute
    from app.workspace import assemble

    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    # The opaque workbench frame cannot use sessionStorage. Exercise a real
    # write through the preview bridge, observable only after a fresh render.
    files = assemble([])
    files["backend/app/api.py"] = """
from fastapi import APIRouter, Request, Response
router = APIRouter()

@router.get("/records")
def read(request: Request):
    return {"rows": request.cookies.get("rows", "B")}

@router.post("/records")
def change(response: Response):
    response.set_cookie("rows", "C", httponly=True)
    return {"ok": True}
"""
    html = """<div id="root"><p data-test="data" id="rows"></p>
    <p data-test="form-error" id="msg"></p>
    <button data-test="good" onclick="msg.textContent='invalid input'">go</button>
    <button data-test="bad" onclick="msg.textContent='wrong'">bad</button>
    <button data-test="mutate" onclick="change()">mutate</button>
    <script>
      fetch('/api/records').then(r=>r.json()).then(value=>rows.textContent=value.rows)
      async function change(){
        await fetch('/api/records',{method:'POST'})
        msg.textContent='invalid input'
      }
    </script></div>"""
    cases = [rejection_timing(name) for name in ["good", "bad", "mutate"]]
    plan = {"requirements": [{"proof": "rejection"}]}
    prepared, _ = qa.prepare(cases, [], "", plan)
    rows = execute(cfg, files, "qa", html=html, cases=prepared)["checks"]
    assert [r["passed"] for r in rows] == [True, False, False], rows
    assert "发生了变化" in rows[-1]["actual"]
