"""Platform regressions. No generated projects, model calls or test rewrites."""

import pytest

from app.acceptance import bind_browser_checks, coverage
from app.agents import clauses, link_requirements
from app.coding import choose_project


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
