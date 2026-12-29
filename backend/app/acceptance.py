"""Custom projects start empty. QA binds business expectations to inspected services."""

import ast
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
    actor: str = Field("", max_length=42)
    concurrent_actor: str = Field("", max_length=42)
    bearer_from: str = Field("", max_length=100)
    concurrent_bearer_from: str = Field("", max_length=100)
    concurrent_body_json: str = Field("", max_length=1800)


class Observation(BaseModel):
    table: str
    where_json: str = Field(max_length=800)
    count: int = Field(ge=0, le=10000)


class Scenario(BaseModel):
    title: str = Field(min_length=1, max_length=90)
    rules: list[int] = Field(min_length=1, max_length=8)
    requests: list[Step] = Field(min_length=1, max_length=10)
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


def supports(case, proof):
    """Check the observable operation, never the test name or the model's verdict."""
    kind = case.get("kind", "browser")
    if kind == "browser":
        steps = [s["action"] for s in case.get("steps", [])]
        changed = [i for i, a in enumerate(steps) if a in ("click", "fill", "select")]
        if proof == "visible":
            return bool(case.get("target") and case.get("expected"))
        if proof == "disappearance":
            return bool(changed or "reload" in steps) and (
                "watchRemoval" in steps or "gone" in steps
            )
        if not changed:
            return False
        if proof == "persistence":
            return "reload" in steps[changed[0] + 1 :]
        if proof == "calculation":
            return not case["expected"].startswith("MIN_ROWS:") and bool(
                re.search(r"\d", case["expected"])
            )
        return proof in ("action", "rejection")
    if kind == "scenario":
        assertions = json.loads(case["expected"])
        writes = any(
            s["method"] != "GET" and min(a["status"]) < 300
            for s, a in zip(case["requests"], assertions, strict=False)
        )
        if proof == "concurrency":
            return any(s["parallel"] for s in case["requests"]) and bool(case["queries"])
        if proof == "rejection":
            return any(400 <= c < 500 for a in assertions for c in a.get("status", []))
        if proof == "persistence":
            return writes and bool(case["queries"])
        if proof == "calculation":
            return any(
                "field" in a
                and not re.fullmatch(r"\$\d+\.\w+", str(a["value"]))
                and re.search(r"\d", str(a["value"]))
                for a in assertions
            )
        return proof == "api" and any("field" in a for a in assertions)
    if kind == "script":
        # Scripts have already passed the restricted interpreter's assertion validation.
        nodes = list(ast.walk(ast.parse(case["source"])))
        calls = {
            n.func.id for n in nodes if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        }
        if proof == "persistence":
            return bool(calls & {"post", "put", "patch", "delete"}) and bool(
                calls & {"count", "get"}
            )
        if proof == "rejection":
            return any(isinstance(n, ast.Constant) and n.value == "status" for n in nodes)
        return proof in ("api", "calculation") and any(
            isinstance(n, ast.Constant) and n.value == "data" for n in nodes
        )
    return False


def coverage(cases, plan):
    # Indices refer only to the current request. Previous runs reuse rule numbers.
    return [
        [
            i
            for i, c in enumerate(cases, 1)
            if rule in c.get("rules", []) and supports(c, link["proof"])
        ]
        for rule, link in enumerate(plan.get("requirements", []), 1)
    ]


def appearance_checks(plan):
    """Attach measured browser evidence to visual requirements, never text proxies."""
    result = []
    for i, (criterion, link) in enumerate(
        zip(plan.get("acceptance", []), plan.get("requirements", []), strict=False), 1
    ):
        if link["proof"] != "visible":
            continue
        source = " ".join(
            plan.get("sources", [])[n - 1]
            for n in link.get("sources", [])
            if 0 < n <= len(plan.get("sources", []))
        )
        text = criterion + " " + source
        options, labels = {}, []
        if re.search(r"暖色|温暖的?(?:色|配色)|暖米色|warm (?:colors?|palette)", text, re.I):
            options["warm"] = (
                "background" if re.search(r"背景|底色|background", criterion, re.I) else True
            )
            labels.append("暖色配色")
        ratio = re.search(r"对比度[^。；，]{0,16}?(\d+(?:\.\d+)?)\s*[:：]\s*1", criterion)
        if ratio:
            options["contrast"] = float(ratio[1])
            labels.append("正文对比度至少 " + ratio[1] + " 比 1")
        mobile = re.search(r"手机|移动端|窄屏|mobile", text, re.I)
        if mobile and re.search(r"可读|易读|阅读|字号|文字|字体|不被裁切|readab", text, re.I):
            size = re.search(
                r"(?:正文|字号|字体)[^。；，]{0,12}?(?<![\d.])(\d{1,2})\s*px", criterion, re.I
            )
            options["readable"] = int(size[1]) if size else 0
            labels.append("手机正文无横向裁切" + (f"，至少 {size[1]} 像素" if size else ""))
        if options:
            width = re.search(r"(?<!\d)([3-9]\d\d)\s*px", criterion, re.I)
            result.append(
                dict(
                    title="外观检查 · " + "、".join(labels),
                    target="page",
                    selector="body",
                    width=int(width[1]) if width and mobile else 390 if mobile else 1280,
                    steps=[],
                    contains=True,
                    expected="、".join(labels),
                    rules=[i],
                    appearance=options,
                )
            )
    return result


def validate_rows(value):
    if value.startswith("MIN_ROWS:") and not re.fullmatch(r"MIN_ROWS:([1-9]|[1-5][0-9]|60)", value):
        raise ValueError("MIN_ROWS 仅允许 1 至 60 的整数")
    if not value.startswith("ROWS:"):
        return
    rows = json.loads(value[5:])
    if not (
        isinstance(rows, list)
        and 1 <= len(rows) <= 12
        and all(
            isinstance(row, list)
            and 2 <= len(row) <= 8
            and all(isinstance(field, str) and field.strip() for field in row)
            for row in rows
        )
    ):
        raise ValueError("ROWS 必须是非空二维数组，每行至少两个非空字段。")


def check_display_examples(cases, plan, goal, dom):
    """On read-only pages, invented list examples cannot become binding requirements."""
    proofs = plan.get("requirements", [])
    if not proofs or any(link["proof"] != "visible" for link in proofs):
        return
    # Older checkpoints labelled every ancestor of a row as a list, including
    # the page itself. Keep the row and its list, not the surrounding landmarks.
    collection = re.compile(r"(?:^|[-_])(list|items?|rows?|cards?|grid)(?:$|[-_])", re.I)
    owners = {n["row"] for n in dom if n.get("row") and collection.search(n["test"])}
    known = {n["row"] for n in dom if n.get("row")}
    for node in dom:
        if not node.get("row") or node.get("tag") in ("main", "body"):
            continue
        if node.get("tag") == "section" and node["row"] in owners:
            continue
        known.add(node["test"])
    for case in cases:
        if any(s["action"] != "wait" for s in case["steps"]):
            continue
        items = [*case["steps"], dict(target=case["target"], value=case["expected"])]
        for i, item in enumerate(items, 1):
            text, target = item["value"], item["target"]
            if target not in known and not collection.search(target):
                continue
            if text == "NONEMPTY" or text.startswith("MIN_ROWS:"):
                continue
            if text not in goal and text not in "\n".join(plan["acceptance"]):
                where = "最终断言" if i == len(items) else f"第 {i} 步"
                raise ValueError(
                    f"「{case['title'][:40]}」{where} {target} 使用了未约定的示例文案。"
                    "标题请定位到所在标题或区块，不要定位到列表。保留标准和条目下限，"
                    "按最少条数用 MIN_ROWS:数字 检查列表，按 NONEMPTY 核对展示内容。"
                )


def bind_browser_checks(cases, surface):
    """Only allow an explicit, single 503 on a real business route in the QA browser."""
    result = []
    for c in cases:
        item = dict(c)
        steps = item.get("steps", [])
        validate_rows(item.get("expected", ""))
        for i, step in enumerate(steps):
            if step["action"] == "wait" and not step["value"].strip():
                raise ValueError("wait 必须包含可核验的非空预期，不能只等待控件出现。")
            if step["action"] in ("wait", "watchRemoval", "watchUnchanged", "gone"):
                validate_rows(step["value"])
            if step["action"] in ("watchRemoval", "gone") and (
                item.get("target") == step["target"]
                and "".join(item.get("expected", "").split()) == "".join(step["value"].split())
            ):
                raise ValueError(
                    "同一内容不可同时要求消失和保留。拒绝写入应使用 watchUnchanged 核对原列表不变。"
                )
            if step["action"] in ("watchRemoval", "watchUnchanged"):
                if not step["value"].strip() or not any(
                    a["action"] in ("fill", "click", "select", "reload") for a in steps[i + 1 :]
                ):
                    raise ValueError(step["action"] + " 必须在改变状态的操作之前观察非空旧文案。")
                if any(
                    s["action"] in ("watchRemoval", "watchUnchanged")
                    and s["target"] == step["target"]
                    and s["action"] != step["action"]
                    for s in steps
                ):
                    raise ValueError("不能要求同一控件既消失又保持不变。")
            # Preserve the original two-step format for previously sealed runs.
            if step["action"] == "gone":
                if not step["value"].strip() or not any(
                    s == {**step, "action": "wait"}
                    and any(
                        a["action"] in ("fill", "click", "select", "reload")
                        for a in steps[j + 1 : i]
                    )
                    for j, s in enumerate(steps[:i])
                ):
                    raise ValueError("gone 需要先 wait 确认同一目标和内容，再执行改变状态的操作。")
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


def validate_body_refs(value, step):
    """Only exact, backward references to public response fields are substituted."""
    if isinstance(value, (list, dict)):
        for item in value.values() if isinstance(value, dict) else value:
            validate_body_refs(item, step)
    elif isinstance(value, str) and (ref := re.fullmatch(r"\$(\d+)\.(\w+)", value)):
        if not 0 < int(ref[1]) < step or re.search(
            r"token|password|secret|authorization|cookie|api_?key", ref[2], re.I
        ):
            raise ValueError("请求体只能引用前面步骤的非敏感资源标识。")


def validate_id_ref(value, step):
    if not isinstance(value, str) or not re.match(r"^\$\d+\.", value):
        return
    ref = re.fullmatch(r"\$(\d+)\.([A-Za-z_]\w*)", value)
    if (
        not ref
        or not 0 < int(ref[1]) < step
        or not re.fullmatch(r"(?:[a-zA-Z_]\w*_)?(?:id|uuid)|[a-z]\w*Id", ref[2])
    ):
        raise ValueError("动态断言只能引用先前请求返回的资源 ID，金额等预期须独立推导。")
    validate_body_refs(value, step)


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
            for ref in (op.bearer_from, op.concurrent_bearer_from):
                if not ref:
                    continue
                token = re.fullmatch(
                    r"\$(\d+)\.(?:[a-zA-Z_]\w*\.){0,2}(token|access_token|accessToken)", ref
                )
                if not token or not 0 < int(token[1]) < index:
                    raise ValueError("身份仅可引用先前步骤返回的 token 字段。")
            other = parse_json(op.concurrent_body_json, None)
            validate_body_refs(body, index)
            validate_body_refs(other, index)
            if other is not None and (not isinstance(other, (dict, list)) or op.method == "GET"):
                raise ValueError("并发写入参数不合法")
            if (other is not None or op.concurrent_bearer_from) and len(op.statuses) != 2:
                raise ValueError("并发操作需要两项预期状态")
            statuses = sorted(op.statuses)
            if any(not 200 <= code < 500 for code in statuses):
                raise ValueError("服务故障不能判通过")
            wanted = {"status": statuses}
            if op.field:
                field = op.field.removeprefix("$.")
                if not re.fullmatch(r"[\w-]+(\.[\w-]+)*", field) or not op.value_json.strip():
                    raise ValueError("响应断言需要字段路径与精确值")
                if re.search(r"token|password|secret|authorization", field, re.I):
                    raise ValueError("不得记录会话凭据")
                wanted["field"] = field
                wanted["value"] = parse_json(op.value_json, None)
                validate_id_ref(wanted["value"], index)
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
                    actor=op.actor,
                    concurrent_actor=op.concurrent_actor,
                    bearer_from=op.bearer_from,
                    concurrent_bearer_from=op.concurrent_bearer_from,
                    concurrent_body=other,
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
            for value in where.values():
                validate_id_ref(value, len(steps) + 1)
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


def api_steps(cases):
    for case in cases:
        if case.get("kind") == "scenario":
            yield list(zip(case["requests"], json.loads(case["expected"]), strict=False))


def prior_contract(cases):
    """Share bounded synthetic QA inputs and expected statuses, never live responses."""
    summary = []
    for steps in api_steps(cases):
        parts = []
        for req, expected in steps:
            signature = f"{req['method']} {req['path']}"
            if req.get("actor"):
                signature += " @" + req["actor"]
            if req.get("body") is not None:
                signature += " " + json.dumps(req["body"], ensure_ascii=False)
            if re.search(
                r"passw|token|secret|authorization|cookie|api[_-]?key|凭证|密码", signature, re.I
            ):
                signature = f"{req['method']} [身份相关参数已隐藏]"
            parts.append(f"{signature[:160]} → {expected['status']}")
        summary.append(" / ".join(parts))
    return "\n".join(summary)[:3800]


def check_contract(prior, proposed, uses_sessions=False):
    """Identical inputs from the same initial database must agree before QA freezes."""
    known = {}
    for is_new, cases in ((False, prior), (True, proposed)):
        for steps in api_steps(cases):
            history = []
            # In an anonymous sequence a GET only observes state. Keep every step
            # when identities, cookies or positional response references may matter.
            sensitive = uses_sessions or any(
                req.get("actor") or req.get("concurrent_actor") or "$" in json.dumps(req)
                for req, _ in steps
            )
            for req, expected in steps:
                action = {k: v for k, v in req.items() if k != "field"}
                key = (*history, json.dumps(action, sort_keys=True))
                status = expected["status"]
                before = known.setdefault(key, status)
                if is_new and before != status:
                    raise ValueError(
                        f"接口约定冲突：相同前置和输入的 {req['method']} {req['path']} "
                        f"已要求 {before}，新增预期为 {status}。保留已有约定并补测新增行为。"
                    )
                if sensitive or req["method"] != "GET":
                    history.append(key[-1])


def bind_rejection_messages(cases, plan, goal):
    """Bind generic error labels only before freeze. Keep HTTP and DB assertions exact."""
    from .observations import generic_validation

    links = plan.get("requirements", [])
    for case in cases:
        proofs = {links[i - 1]["proof"] for i in case["rules"] if 0 < i <= len(links)}
        for request, wanted in zip(case["requests"], json.loads(case["expected"]), strict=False):
            value = wanted.get("value")
            if (
                wanted.get("status") in ([400], [422])
                and wanted.get("field") in ("detail", "error", "message")
                and isinstance(value, str)
                and generic_validation(value, proofs, goal)
            ):
                request["readAs"] = "validation"


def design(roles, goal, plan, rules, surface, direction, existing, prior=(), uses_sessions=False):
    payload = {
        "用户原话": goal,
        "验收标准（序号从1开始）": plan["acceptance"],
        "标准所需证据": plan.get("requirements", []),
        "项目规则": rules,
        "实际业务接口和字段": surface,
        "稳定版仍生效的接口约定": prior_contract(prior),
        "规划时约定的默认行为": plan.get("work", {}).get("defaults", []),
        "需要验证互斥写入": direction.get("needs_exclusive_write", False),
        "已有页面场景": [(c["title"], c.get("rules", [])) for c in existing],
        "尚无用例的标准": missing_rules(existing, plan["acceptance"]),
    }
    prompt = (
        "你是独立 QA。依据用户业务要求设计 2-4 个真实且短小的接口场景，含正常、边界、拒绝路径。"
        "对相同前置和输入沿用稳定版约定。新增接口按计划的默认行为核对状态和副作用，区分幂等成功与拒绝重复操作。"
        "预期必须独立推导。每个场景独立从迁移后空库开始，同一场景内先创建所需数据。"
        "优先覆盖尚无用例的接口和数据标准。rules 仅填请求和断言实际验证的验收标准编号。接口仅限所列 method 和 path，不含 /api 前缀，动态路径可用 $1.id 引用第一步返回对象的 id。"
        "body_json 是 JSON 对象字符串，GET 填空字符串。请求体中的资源 ID 可用完整字符串 $1.id，执行时保留前序响应中的整数或字符串类型。"
        "禁止把凭据写入请求体引用。statuses 是预期 HTTP 状态码数组，普通请求只放一个数字。"
        "若使用 Cookie 登录，注册、登录及各次调用通过 actor 指定同一模拟浏览器，如 admin、buyer，系统自动保存 Cookie；不同身份指定不同 actor。无需 Cookie 时填空串。并发第二笔的 concurrent_actor 默认同第一笔。"
        "每组最多10步。bearer_from 填空字符串表示匿名，登录后用 $1.token 或 $2.access_token 引用同一场景前面步骤的真实身份令牌。禁止在预期里写令牌。"
        "互斥写入时，填写两个状态码表示两个连接同时发送，必须一成功一冲突并验证目标表恰好一条。若接口幂等，第二笔需独立的请求编号。"
        "concurrent_body_json 与 concurrent_bearer_from 仅在并发时按需填写第二笔完整请求体、身份引用，留空则复用第一笔。普通请求两者都为空字符串。"
        "field 使用响应 JSON 字段路径，数组用 0.id 等，value_json 填独立推导的精确 JSON 标量，字符串须含双引号。无需字段时两者均填空字符串。"
        "拒绝输入时若用户未指定错误原文，不得编造 detail 值。验证指定拒绝状态码并查表确认零写入，具体页面报错由浏览器验证。"
        "有计算必须验证具体数值，不能仅断言成功。涉及持久化时 observations 必须包含成功写入后的表记录数断言。"
        "where_json 填精确匹配的列值 JSON 对象字符串，{} 表示整表计数。不得用 SQL、脚本或未声明的字段。"
        "回读时 value_json 和 where_json 中的 ID 可用完整字符串 $1.id 引用已创建资源。计费与数量直接用推算的常量。"
    )
    for _ in range(2):
        try:
            draft = roles.ask(BackendSuite, prompt, payload)
            cases = compile_cases(draft, surface, plan["acceptance"], payload["需要验证互斥写入"])
            bind_rejection_messages(cases, plan, goal)
            check_contract(prior, cases, uses_sessions)
            return cases
        except (ValueError, TypeError) as exc:
            payload["上次定义的校验问题"] = str(exc)[:350]
    raise ExecutionError(
        "QA 没有生成可执行的接口和数据断言，暂停采纳。" + payload["上次定义的校验问题"][:160]
    )


class TestProgram(BaseModel):
    title: str = Field(min_length=2, max_length=90)
    rules: list[int] = Field(min_length=1, max_length=8)
    source: str = Field(min_length=10, max_length=5000)


class Programs(BaseModel):
    scripts: list[TestProgram] = Field(min_length=1, max_length=3)


def compile_programs(programs, surface, criteria):
    from checks.qa_script import validate

    cases = []
    for p in programs.scripts:
        validate(p.source, surface=surface)
        cases.append(
            dict(
                kind="script",
                title="Python · " + p.title,
                source=p.source,
                rules=p.rules,
                routes=sorted(surface["routes"]),
                tables={k: list(v) for k, v in surface["tables"].items()},
                expected="通过",
            )
        )
    missing_rules(cases, criteria)
    return cases


def scripts(roles, goal, plan, surface, files, existing, prior=()):
    payload = {
        "用户原话": goal,
        "验收标准": list(enumerate(plan["acceptance"], 1)),
        "标准所需证据": plan.get("requirements", []),
        "规则": files["AGENTS.md"],
        "实际接口": surface,
        "已有接口场景": [c["title"] for c in existing],
        "稳定版仍生效的接口约定": prior_contract(prior),
        "规划时约定的默认行为": plan.get("work", {}).get("defaults", []),
        "响应格式参考": files["backend/app/api.py"][:3800],
    }
    prompt = (
        "你是独立QA。请自己编写1至2个短小的受控Python脚本验证跨步骤业务不变量和异常副作用。"
        "相同前置和输入下沿用稳定版约定，不能臆测拒绝路径的状态码。"
        "以用户要求独立推算期望，源码只用于定位字段。每个脚本单独从迁移后初始库运行，自己准备数据。rules 填对应标准序号。"
        "source 填真正的顶层 Python 语句，不带 markdown，不导入、不定义函数、不使用属性、方法、关键字参数、切片、推导式、f-string、解包、try 或 while。"
        "可用单变量赋值、字典、列表、if、for、assert、算术、下标、len/sum/min/max/abs/int/str/round/sorted/range。"
        "只可通过 get('path') 或 post('path',dict_literal)、put、patch、delete 请求业务接口，去掉/api/。"
        "响应格式为 {'status':HTTP状态码,'data':JSON响应体}，用 r['data']['id'] 访问，动态路径用 'items/'+str(item_id)。"
        "数据库 count('实际表名',{'列名':值}) 返回匹配记录数，count('表名') 为整表。首次写入前可保存计数作差。"
        "只允许观察实际接口 tables 列出的 PostgreSQL 业务表与字段，禁止系统表。tables 为空时不可用 count，改用真实请求与业务字段断言。"
        "若应用采用 Cookie 登录，post('auth/register',body,'a') 后 get('products',None,'a') 自动复用该模拟会话，其他账号用不同名字，最多6个。不要自行从正文提取 Cookie。"
        "响应返回 token 时多身份使用 identify('a',r['data']['token']) 仅保存临时令牌，然后 get('path',None,'a') 或 post('path',body,'a')。"
        "每个脚本最多24次请求、24轮数据库查询，循环中的调用按实际次数计入。每个循环上限32次，必须 assert 真实返回的业务字段或数据变化，不能只断言 HTTP 状态。"
        "不要依赖没有约定的错误文案、记录编号或未保证的顺序。"
    )
    for _ in range(2):
        try:
            return compile_programs(
                roles.ask(Programs, prompt, payload), surface, plan["acceptance"]
            )
        except (ValueError, TypeError) as exc:
            payload["定义错误"] = str(exc)[:220]
    raise ExecutionError("QA 脚本未通过审核，停止采纳。" + payload["定义错误"])
