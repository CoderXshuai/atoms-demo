"""Regression checks for the empty-business-project path and independent QA."""

import json
import os
from types import SimpleNamespace

import pytest

from app import acceptance, coding
from app.config import Settings
from app.executor import execute
from app.runtime import BuildError
from app.workspace import base

SURFACE = {
    "routes": {"POST events": {}, "POST events/{id}/cancel": {}},
    "tables": {"events": {"name": "text", "id": "integer"}},
}


def test_template_fits_the_business_contract():
    simple = dict(
        strategy="collection",
        delivery="persistent",
        domain="simple_list",
        record_fields=["title", "done"],
        needs_exclusive_write=False,
        extra_changes=[],
    )
    assert coding.choose_project(simple, "阅读记录")["strategy"] == "collection"
    for other in (
        dict(domain="other"),
        dict(record_fields=["room", "date"]),
        dict(needs_exclusive_write=True),
        dict(extra_changes=["分段定价"]),
        dict(delivery="ui"),
    ):
        assert coding.choose_project({**simple, **other}, "预约")["strategy"] == "custom"
    assert coding.choose_project(simple, "请从头建立阅读记录")["strategy"] == "custom"
    assert coding.choose_project(simple, "Build this list from scratch")["strategy"] == "custom"
    orders = {**simple, "strategy": "console", "domain": "product_orders"}
    assert coding.choose_project(orders, "商品、库存与订单")["strategy"] == "console"
    assert coding.choose_project({**orders, "domain": "other"}, "印刷计价")["strategy"] == "custom"


def test_engineer_cannot_silently_add_business_module():
    actions = [
        dict(tool=t, path=p, value="", find="")
        for t, p in (("reference", "collection"), ("finish", ""))
    ]
    roles = SimpleNamespace(ask=lambda *_: coding.Batch(progress="apply", actions=actions))
    old = base()
    files = old.copy()
    ready, _, result = coding.edit(
        roles, {"实施建议": {"strategy": "custom"}}, files, old, [], None
    )
    assert not ready and result[0]["error"] and files == old


def test_custom_delivery_requires_real_artifacts():
    original = base()
    files = {
        **original,
        "frontend/src/App.tsx": "export default function App(){return <main>Schedule</main>}",
    }
    direction = {"strategy": "custom", "delivery": "persistent"}
    with pytest.raises(BuildError, match="默认页面"):
        acceptance.preflight(direction, original, original, {})
    with pytest.raises(BuildError, match="业务 API"):
        acceptance.preflight(direction, files, original, {})
    with pytest.raises(BuildError, match="迁移"):
        acceptance.preflight(direction, files, original, SURFACE)
    acceptance.preflight({**direction, "delivery": "ui"}, files, original, {})
    files["backend/migrations/versions/first.py"] = "from alembic import op"
    acceptance.preflight(direction, files, original, SURFACE)


def sample_case(path="events", table="events", where='{"name":"demo"}', statuses=None):
    return acceptance.Scenario(
        title="验收",
        rules=[1],
        requests=[
            acceptance.Step(
                method="POST",
                path=path,
                body_json='{"name":"demo"}',
                statuses=statuses or [409, 201],
                field="name",
                value_json='"demo"',
            )
        ],
        observations=[acceptance.Observation(table=table, where_json=where, count=1)],
    )


@pytest.mark.parametrize(
    "values",
    [
        dict(path="../unknown"),
        dict(path="not-registered"),
        dict(path="events/$1.id/cancel"),
        dict(table="other"),
        dict(where='{"unknown":1}'),
        dict(where='{"name":["demo"]}'),
        dict(statuses=[500]),
        dict(statuses=[201]),
    ],
)
def test_invalid_or_inadequate_checks_are_rejected(values):
    suite = acceptance.BackendSuite(cases=[sample_case(**values)])
    with pytest.raises(ValueError):
        acceptance.compile_cases(suite, SURFACE, ["互斥"], require_parallel=True)


def test_bind_concurrent_requests_and_real_table():
    suite = acceptance.BackendSuite(cases=[sample_case()])
    checks = acceptance.compile_cases(suite, SURFACE, ["互斥"], require_parallel=True)
    assert checks[0]["requests"][0]["parallel"]
    assert json.loads(checks[0]["expected"]) == [
        {"status": [201, 409], "field": "name", "value": "demo"},
        {"table": "events", "count": 1},
    ]


@pytest.mark.skipif(os.getenv("ATOMS_LINUX_TESTS") != "1", reason="Requires disposable PostgreSQL")
def test_arbitrary_api_concurrency_and_reset(tmp_path):
    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    files = base()
    files["backend/app/models.py"] = """
from sqlalchemy.orm import Mapped,mapped_column
from .db import Base
class Slot(Base):
    __tablename__='events'
    id:Mapped[int]=mapped_column(primary_key=True)
    name:Mapped[str]=mapped_column(unique=True)
"""
    files["backend/migrations/versions/events.py"] = """
from alembic import op
import sqlalchemy as sa
revision='events'
down_revision=None
def upgrade():
    op.create_table("events",sa.Column("id",sa.Integer(),primary_key=True),sa.Column("name",sa.String(),nullable=False,unique=True))
def downgrade():
    op.drop_table("events")
"""
    files["backend/app/api.py"] = """
from fastapi import APIRouter,HTTPException
from sqlalchemy.exc import IntegrityError
from .db import Session
from .models import Slot
router=APIRouter()
@router.post('/events',status_code=201)
def create(data:dict):
    try:
        with Session.begin() as db:
            db.add(Slot(name=data["name"]))
    except IntegrityError:
        raise HTTPException(409)
    return data
"""
    surface = execute(cfg, files, "build")["surface"]
    assert list(surface["tables"]) == ["events"]
    a = sample_case()
    cases = acceptance.compile_cases(
        acceptance.BackendSuite(cases=[a, a.model_copy(update={"title": "再次独立执行"})]),
        surface,
        ["并发互斥"],
        True,
    )
    checks = execute(cfg, files, "qa", cases=cases)["checks"]
    assert all(c["passed"] for c in checks)
    files["backend/app/api.py"] = files["backend/app/api.py"].replace(
        "return data", "return dict(name='wrong')"
    )
    assert not execute(cfg, files, "qa", cases=cases[:1])["checks"][0]["passed"]


def test_coverage_and_duplicate_titles_preserve_all_assertions():
    from app.pipeline import unique
    from app.workspace import signature

    rules = ["create", "reject", "count"]
    one = {"title": "post", "rules": [1], "expected": "201"}
    two = {"title": "post", "rules": [2], "expected": "409"}
    cases = unique([one, one, two])
    assert len(cases) == 2 and len({c["title"] for c in cases}) == 2
    assert acceptance.missing_rules(cases, rules) == [3]
    assert not acceptance.missing_rules([*cases, {"rules": [3]}], rules)
    with pytest.raises(ValueError):
        acceptance.missing_rules([{"rules": [4]}], rules)
    assert signature(cases) != signature([one, one])


@pytest.mark.skipif(os.getenv("ATOMS_LINUX_TESTS") != "1", reason="Requires Linux Chromium")
def test_visible_list_members_are_checked_in_isolation(tmp_path):
    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    html = '<html><head></head><body><p data-test="row">101</p><p data-test="row">203</p></body></html>'
    test = dict(target="row", contains=True, steps=[], width=390)
    cases = [
        dict(test, title="second", expected="203"),
        dict(test, title="not a single row", expected="101203"),
        dict(test, title="not a numeric suffix", expected="03"),
        dict(
            test,
            title="ambiguous action",
            steps=[dict(action="click", target="row", value="")],
            expected="101",
        ),
    ]
    result = execute(cfg, base(), "qa", cases=cases, html=html)["checks"]
    assert [c["passed"] for c in result] == [True, False, False, False]
    assert result[-1]["category"] == "locator"


def test_service_failure_must_bind_to_the_real_api():
    fault = dict(method="POST", path="/api/events", occurrence=2)
    original = dict(title="retry", fault=fault, expected="stored")
    bound = acceptance.bind_browser_checks([original], SURFACE)[0]
    assert bound["fault"]["path"] == "events" and bound["expected"] == original["expected"]
    for wrong in (
        dict(method="GET"),
        dict(path="other"),
        dict(path="../events"),
        dict(occurrence=0),
    ):
        with pytest.raises(ValueError):
            acceptance.bind_browser_checks([{**original, "fault": {**fault, **wrong}}], SURFACE)
    with pytest.raises(ValueError):
        acceptance.bind_browser_checks([original], {})


@pytest.mark.skipif(os.getenv("ATOMS_LINUX_TESTS") != "1", reason="Requires Linux Chromium")
def test_transient_failure_and_duplicate_writes_have_evidence(tmp_path):
    cfg = Settings(_env_file=None, data_dir=tmp_path, hosted=False)
    html = """<html><head></head><body><button data-test="save">Save</button>
       <div data-test="value">30.20<br>100</div>
       <script>
       const b=document.querySelector('button')
       b.onclick=async()=>{
         b.disabled=true
         b.innerText='Saving'
         const response=await fetch('/api/entries',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:'event'})})
         b.innerText=response.ok?'Saved':response.status===503?'Retry':'Error'
         b.disabled=false
       }
       </script></body></html>"""
    click = dict(action="click", target="save", value="")

    def wait(label):
        return dict(action="wait", target="save", value=label)

    trial = dict(contains=True, target="save", expected="Saved", width=390)
    case = dict(trial, title="pending", steps=[click, wait("Saving"), click])
    fault = dict(method="POST", path="entries", occurrence=1)
    tests = [
        case,
        dict(trial, title="retry", steps=[click, wait("Retry"), click], fault=fault),
        dict(trial, title="missing failure", steps=[click], fault={**fault, "occurrence": 2}),
        dict(trial, title="numeric lines", target="value", steps=[], expected="30.20"),
        dict(trial, title="pending button", steps=[click], expected="Saving"),
    ]
    from app.workspace import assemble

    files = assemble(["collection"])
    results = execute(cfg, files, "qa", cases=tests, html=html)["checks"]
    assert [c["passed"] for c in results] == [True, True, False, True, True], results
    assert results[0]["observations"] and results[1]["observations"]
    assert any("写请求 1 次" in s for s in results[0]["observations"])
    assert results[2]["category"] == "evidence"
    broken = html.replace("b.disabled=true", "")
    failed = execute(cfg, files, "qa", cases=[case], html=broken)["checks"][0]
    assert not failed["passed"] and "Duplicate writes" in failed["actual"]
    assert any("写请求 2 次" in s for s in failed["observations"])
