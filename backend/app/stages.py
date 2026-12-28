"""Checked plan dependencies and immutable stage evidence inside a single Run."""

from pydantic import BaseModel, Field

from .runtime import BuildError
from .workspace import hash_of, signature


class Stage(BaseModel):
    title: str = Field(min_length=2, max_length=90)
    goal: str = Field(min_length=5, max_length=470)
    depends_on: list[int] = Field(max_length=5)
    rules: list[int] = Field(min_length=1, max_length=12)
    focus: str = Field(max_length=250)


class WorkPlan(BaseModel):
    stages: list[Stage] = Field(min_length=1, max_length=5)
    defaults: list[str] = Field(max_length=6)
    scope: list[str] = Field(max_length=16)
    needs_script: bool


def validate_plan(plan):
    count = len(plan["acceptance"])
    checked = set()
    result = []
    names = set()
    for i, stage in enumerate(plan["work"]["stages"], 1):
        deps = sorted(set(stage["depends_on"]))
        rules = sorted(set(stage["rules"]))
        if stage["title"].strip() in names or not stage["title"].strip():
            raise ValueError("阶段名称为空或重复")
        if any(d < 1 or d >= i for d in deps) or (i > 1 and not deps):
            raise ValueError("阶段依赖必须引用前面阶段的序号，后续阶段必须指定前置步骤")
        if not rules or any(r < 1 or r > count for r in rules):
            raise ValueError("每一阶段必须关联有效的验收标准")
        checked.update(rules)
        names.add(stage["title"].strip())
        result.append({**stage, "id": i, "depends_on": deps, "rules": rules})
    if checked != set(range(1, count + 1)):
        raise ValueError("阶段计划遗漏验收标准")
    return result


def current(state, repairs):
    plan = state.get("plan", {})
    steps = plan.get("work", {}).get("stages", [])
    if not steps or repairs:
        return None
    done = state.get("stages", [])
    if len(done) >= len(steps):
        return None
    step = steps[len(done)]
    if not set(step["depends_on"]) <= {s["id"] for s in done if s["passed"]}:
        raise BuildError("缺少前置阶段的通过记录。")
    return {**step, "total": len(steps), "last": len(done) + 1 == len(steps)}


def evidence(step, files, baseline, prior, surface, elapsed, tools):
    now = {k: hash_of(v) for k, v in files.items()}
    old = prior.get("revisions") or {k: hash_of(v) for k, v in baseline.items()}
    changed = sorted(k for k in old.keys() | now.keys() if old.get(k) != now.get(k))
    if not any(
        k.startswith(("frontend/src/", "backend/"))
        and k
        not in (
            "frontend/src/project.json",
            "frontend/src/service.generated.ts",
            "backend/openapi.json",
            "frontend/src/openapi.json",
        )
        for k in changed
    ):
        raise BuildError("当前阶段没有新增业务实现。请完成阶段目标后提交修改。")
    before = prior.get("routes", {})
    after = {k: signature(v) for k, v in surface.get("routes", {}).items()}
    return dict(
        id=step["id"],
        title=step["title"],
        rules=step["rules"],
        depends_on=step["depends_on"],
        goal=step["goal"],
        manifest=signature(files),
        files=changed,
        revisions=now,
        routes=after,
        interfaceChanges=sorted(
            k for k in before.keys() | after.keys() if before.get(k) != after.get(k)
        ),
        tables=list(surface.get("tables", {})),
        passed=True,
        seconds=elapsed,
        checks=tools,
    )
