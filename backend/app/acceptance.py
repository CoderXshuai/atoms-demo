"""Custom projects start empty. QA binds business expectations to inspected services."""

import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from .runtime import BuildError, ExecutionError


class Step(BaseModel):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    path: str = Field(min_length=1, max_length=200)
    body_json: str = Field(max_length=1800)
    statuses: list[int] = Field(min_length=1, max_length=2)
    field: str = Field(max_length=120)
    value_json: str = Field(max_length=270)


class Observation(BaseModel):
    table: str
    where_json: str = Field(max_length=800)
    count: int = Field(ge=0, le=10000)


class Scenario(BaseModel):
    title: str = Field(min_length=1, max_length=90)
    rules: list[int] = Field(min_length=1, max_length=8)
    requests: list[Step] = Field(min_length=1, max_length=5)
    observations: list[Observation] = Field(max_length=3)


class BackendSuite(BaseModel):
    cases: list[Scenario] = Field(min_length=1, max_length=4)


def preflight(direction, files, baseline, surface):
    if direction.get("strategy") != "custom" or not direction.get("delivery"):
        return
    if files["frontend/src/App.tsx"] == baseline["frontend/src/App.tsx"]:
        raise BuildError("仍为默认页面。请在 frontend/src/App.tsx 实现实际应用。")
    if json.loads(files["project.json"])["modules"]:
        raise BuildError("不能在空白业务项目中注入无关模块。")
    if direction["delivery"] == "ui":
        return
    if not surface.get("routes"):
        raise BuildError("缺少业务 API。请在 backend/app/api.py 挂载真实接口并联通前端。")
    if direction["delivery"] == "persistent":
        if not surface.get("tables") or not any(
            k.startswith("backend/migrations/versions/") and k.endswith(".py") for k in files
        ):
            raise BuildError("需要持久化。请补充 SQLAlchemy 模型和 Alembic 迁移。")
        if not any(not key.startswith("GET ") for key in surface["routes"]):
            raise BuildError("缺少持久化写入接口。")


def parse_json(text, default):
    if not text.strip():
        return default
    obj = json.loads(text)
    json.dumps(obj, allow_nan=False)
    return obj


def matches(route, path):
    pattern = "/".join(
        r"[\w-]+" if piece.startswith("{") and piece.endswith("}") else re.escape(piece)
        for piece in route.split("/")
    )
    return bool(re.fullmatch(pattern, path.split("?")[0]))


def missing_rules(cases, criteria):
    required = set(range(1, len(criteria) + 1))
    covered = {i for c in cases for i in c.get("rules", [])}
    if not covered <= required:
        raise ValueError("用例关联了不存在的验收标准。")
    return sorted(required - covered)


def bind_browser_checks(cases, surface):
    """Only allow an explicit, single 503 on a real business route in the QA browser."""
    result = []
    for c in cases:
        item = dict(c)
        fault = item.pop("fault", None)
        if fault:
            path = fault["path"].removeprefix("/api/").removeprefix("/")
            method = fault["method"]
            n = fault["occurrence"]
            if (
                not re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", path)
                or not 1 <= n <= 10
                or not any(
                    matches(route, path)
                    for verb, route in (key.split(" ", 1) for key in surface.get("routes", {}))
                    if verb == method
                )
            ):
                raise ValueError("模拟失败必须绑定已注册的业务接口、合法路径和请求次序。")
            item["fault"] = dict(method=method, path=path, occurrence=n)
            item["title"] = f"模拟 {method} /api/{path} 第 {n} 次返回 503 · {c['title']}"
        result.append(item)
    return result


def compile_cases(suite, surface, rules, require_parallel=False):
    """Constrain all calls to the current API and observed database schema."""
    result = []
    parallel = False
    persisted = False
    meaningful = False
    for task in suite.cases:
        if any(i < 1 or i > len(rules) for i in task.rules):
            raise ValueError("规则序号必须指向已有验收标准。")
        expected = []
        steps = []
        rows = []
        race = False
        writes = False
        for index, op in enumerate(task.requests, 1):
            path = op.path.removeprefix("/api/").removeprefix("/")
            if (
                not re.fullmatch(r"[a-zA-Z0-9_/?=&.,:+$-]{1,200}", path)
                or ".." in path
                or "//" in path
            ):
                raise ValueError("仅可访问项目业务接口")
            if any(not 0 < int(n) < index for n in re.findall(r"\$(\d+)\.", path)):
                raise ValueError("只能引用前面请求的返回字段")
            literal = re.sub(r"\$\d+\.\w+", "1", path)
            if not any(
                matches(url, literal)
                for method, url in (k.split(" ", 1) for k in surface["routes"])
                if method == op.method
            ):
                raise ValueError(f"未注册接口 {op.method} {path}")
            body = parse_json(op.body_json, None)
            if body is not None and (not isinstance(body, (dict, list)) or op.method == "GET"):
                raise ValueError("请求体必须是 JSON 对象或数组，GET 留空。")
            statuses = sorted(op.statuses)
            if any(not 200 <= code < 500 for code in statuses):
                raise ValueError("服务故障不能判通过")
            wanted = {"status": statuses}
            if op.field:
                field = op.field.removeprefix("$.")
                if not re.fullmatch(r"[\w-]+(\.[\w-]+)*", field) or not op.value_json.strip():
                    raise ValueError("响应断言需要字段路径与精确值")
                wanted["field"] = field
                wanted["value"] = parse_json(op.value_json, None)
                meaningful = True
            elif op.value_json.strip():
                raise ValueError("响应值缺少字段路径")
            if op.method != "GET" and statuses[0] < 300:
                writes = True
                if len(statuses) == 2 and statuses[1] >= 400:
                    race = True
            steps.append(
                dict(
                    method=op.method,
                    path=path,
                    body=body,
                    parallel=len(statuses) == 2,
                    field=wanted.get("field"),
                )
            )
            expected.append(wanted)
        for obs in task.observations:
            columns = surface["tables"].get(obs.table)
            where = parse_json(obs.where_json, {})
            if (
                not columns
                or not isinstance(where, dict)
                or not set(where) <= set(columns)
                or any(isinstance(x, (list, dict)) for x in where.values())
            ):
                raise ValueError("数据库断言仅限已知业务表的列与常量相等条件。")
            rows.append({"table": obs.table, "where": where})
            expected.append({"table": obs.table, "count": obs.count})
            persisted |= writes and obs.count > 0
            parallel |= race and obs.count == 1
        title = "接口 · " + task.title.strip()
        if not task.title.strip() or any(c["title"] == title for c in result):
            raise ValueError("检查名称必须非空且不能重复。")
        result.append(
            dict(
                kind="scenario",
                title=title,
                rules=task.rules,
                requests=steps,
                queries=rows,
                expected=json.dumps(expected, ensure_ascii=False, separators=(",", ":")),
            )
        )
    if (
        surface["tables"]
        and any(not k.startswith("GET ") for k in surface["routes"])
        and not persisted
    ):
        raise ValueError("需在成功写入后独立核对业务表的实际记录。")
    if not persisted and not meaningful:
        raise ValueError("需检查具体响应值或持久化结果。")
    if require_parallel and not parallel:
        raise ValueError("需并发提交两笔相同请求，期望一次成功一次冲突并验证目标记录恰好一条。")
    return result


def design(roles, goal, plan, rules, surface, direction, existing):
    payload = {
        "用户原话": goal,
        "验收标准（序号从1开始）": plan["acceptance"],
        "项目规则": rules,
        "实际业务接口和字段": surface,
        "需要验证互斥写入": direction.get("needs_exclusive_write", False),
        "已有页面场景": [(c["title"], c.get("rules", [])) for c in existing],
        "尚无用例的标准": missing_rules(existing, plan["acceptance"]),
    }
    prompt = (
        "你是独立 QA。依据用户业务要求设计 2-4 个真实且短小的接口场景，含正常、边界、拒绝路径。"
        "预期必须独立推导。每个场景独立从迁移后空库开始，同一场景内先创建所需数据。"
        "优先覆盖尚无用例的接口和数据标准。rules 仅填请求和断言实际验证的验收标准编号。接口仅限所列 method 和 path，不含 /api 前缀，动态路径可用 $1.id 引用第一步返回对象的 id。"
        "body_json 是 JSON 对象字符串，GET 填空字符串。statuses 是预期 HTTP 状态码数组，普通请求只放一个数字。"
        "特别要求互斥写入时，填写两个状态码表示用两个连接同时发送该步的同一请求，一成功一冲突且核对恰好一条记录。"
        "field 使用响应 JSON 字段路径，数组用 0.id 等，value_json 填独立推导的精确 JSON 标量，字符串须含双引号。无需字段时两者均填空字符串。"
        "有计算必须验证具体数值，不能仅断言成功。涉及持久化时 observations 必须包含成功写入后的表记录数断言。"
        "where_json 填精确匹配的列值 JSON 对象字符串，{} 表示整表计数。不得用 SQL、脚本或未声明的字段。"
    )
    for _ in range(2):
        try:
            draft = roles.ask(BackendSuite, prompt, payload)
            return compile_cases(draft, surface, plan["acceptance"], payload["需要验证互斥写入"])
        except (ValueError, TypeError) as exc:
            payload["上次定义的校验问题"] = str(exc)[:350]
    raise ExecutionError(
        "QA 没有生成可执行的接口和数据断言，暂停采纳。" + payload["上次定义的校验问题"][:160]
    )
