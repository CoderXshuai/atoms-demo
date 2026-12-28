"""Resume at the last committed boundary. Agents propose, the service advances the Run."""

import json
import re
from concurrent.futures import ThreadPoolExecutor

from . import acceptance, coding, executor, history, storage
from . import observations as qa_signals
from .agents import Agents
from .artifacts import preview
from .db import uid
from .runtime import BuildError, ExecutionError
from .suite import contract
from .workspace import base, recipe, signature, validate


def unique(cases):
    # A matching title is not enough to discard a mandatory check.
    result = []
    names = set()
    seen = set()
    for case in cases:
        row = {k: v for k, v in case.items() if k != "image"}
        key = signature(row)
        if key in seen:
            continue
        seen.add(key)
        title = row["title"]
        n = 1
        while row["title"] in names:
            n += 1
            row["title"] = f"{title}（{n}）"
        names.add(row["title"])
        result.append(row)
    return result


def verdict(rows, prior, repairs):
    failing = {x["title"] for x in rows if not x["passed"]}
    if not failing:
        return "publish"
    if any(
        x.get("category") in ("environment", "locator", "evidence") for x in rows if not x["passed"]
    ):
        return "verify"
    if repairs >= 2:
        return "limit"
    if prior:
        old = {x["title"] for x in prior[-1]["checks"] if not x["passed"]}
        if not failing < old:
            return "stop"
    return "repair"


def perform(flow, parent):
    job = flow.job
    config = flow.config
    remote = job.get("remote", False)
    state = dict(job["result"])
    phase = state.get("_phase", "route")
    original = history.checkout(parent, job.get("base_commit")) if parent else base()
    if job.get("restore"):
        folder = flow.download(job["restore"])
        original = history.checkout(folder, job.get("restore_commit"))
    artifact = state.get("_work")
    files = (
        storage.sources(storage.unpack(storage.pack(flow.download(artifact))))
        if artifact
        else dict(original)
    )
    scope = job["scope"]
    if "rules" in scope:
        files["AGENTS.md"] = scope["rules"]
    intent = state.get("_route", {})
    selected = scope.get("selection")
    static = bool(
        selected
        and scope.get("static")
        and (
            selected.get("color")
            or selected.get("replacement")
            or selected.get("font_size")
            or re.fullmatch(
                r"把选中元素的文字颜色改为 #[0-9a-fA-F]{6}，保留原有内容和交互。", job["text"]
            )
        )
    )
    sample = job["mode"] == "store"
    needs_model = (
        not (sample or job.get("restore") or static) or phase == "repair" or flow.repairs > 0
    )
    if needs_model:
        if not config.ai:
            return flow.emit("system", "credentials", "尚未接入模型服务。", "blocked")
        flow.roles = Agents(config)
        flow.roles.usage.update(state.get("usage", {}))
    roles = flow.roles
    ctx = {
        "用户": job["text"],
        "历史要求": scope.get("prior"),
        "已有计划": scope.get("previous_plan"),
        "偏好": scope.get("preferences"),
        "定位": selected,
        **coding.context(original),
        "项目规则": files["AGENTS.md"],
    }
    if job["previous"]:
        ctx["当前验收标准"] = [(t["title"], t["expected"]) for t in job["previous"]]

    def update(
        actor,
        kind,
        message,
        status=None,
        *,
        next_phase=None,
        details=None,
        dispatch=None,
        assigned=False,
        **kw,
    ):
        if next_phase:
            state["_phase"] = next_phase
        info = {**(details or {}), "_phase": state.get("_phase", "route")}
        state.update(info)
        if dispatch:
            kw["assignment"] = dict(
                key=dispatch,
                status="assigned" if assigned else "done",
                candidate=state.get("draft"),
            )
        # Vercel consumers yield at durable boundaries. Local workers continue in-process.
        pause = bool(config.hosted and next_phase)
        flow.emit(actor, kind, message, status, details=info, pause=pause, **kw)
        return pause

    def run(action, **kwargs):
        return executor.execute(config, files, action, cloud=remote, **kwargs)

    surface = state.get("_surface", {})

    def build():
        nonlocal surface
        validate(files)
        res = run("build")
        surface = res.get("surface", {})
        if not parent and not sample:
            acceptance.preflight(state.get("_direction", {}), files, original, surface)
        dist = res["dist"]
        return preview(dist["index.html"], dist.__getitem__), res["elapsed"]

    def checkpoint():
        key = uid()
        payload = storage.draft(config, key, files, "")
        state["_work"] = key
        return {"artifact": key, "payload": payload}

    def custom_creation():
        return not parent and state.get("_direction", {}).get("strategy") == "custom"

    def qa_design(after=False):
        if not needs_model:
            return []
        commerce = "console" in json.loads(files["project.json"])["modules"]
        req = {"用户": ctx["用户"], "计划": state["plan"], "规则": files["AGENTS.md"]}
        if after:
            req.update(coding.context(files))
            req.update(
                {
                    "接口与数据表": surface,
                    "本次改动": state.get("files", []),
                    "已有场景": [t["title"] for t in state.get("_design", [])],
                }
            )
        if not custom_creation():
            return coding.independent(roles, req, commerce, after)
        criteria = state["plan"]["acceptance"]
        prior = state.get("_design", []) + state.get("_backend_checks", []) if after else []
        req["对应标准"] = list(enumerate(criteria, 1))
        req["尚无用例的标准"] = acceptance.missing_rules(prior, criteria)
        for _ in range(2):
            try:
                new = coding.independent(roles, req, False, after)
                new = acceptance.bind_browser_checks(new, surface if after else {})
                missing = acceptance.missing_rules(prior + new, criteria)
                if not after or not missing:
                    return new
                req["上次定义的问题"] = f"仍未覆盖标准 {missing}，请重新提交完整补测场景。"
            except ValueError as exc:
                req["上次定义的问题"] = str(exc)[:240]
        return []

    def request():
        return {
            **ctx,
            "计划": state["plan"],
            "模块": files["project.json"],
            "当前失败证据": state.get("_failures", []),
            "实施建议": state.get("_direction"),
            "反馈": state.get("_error", ""),
            "工具错误": state.get("_tool_errors", []),
            "轮次": f"{state.get('_step', 0) + 1}/8，优先完成可编译的实现并 finish。",
        }

    for _ in range(55):
        if phase == "route":
            if job.get("restore"):
                update("system", "restore", "已从 Git 校验恢复目标及项目规则。", "checking")
                html, elapsed = build()
                key = uid()
                commit = history.save(config.data_dir, key, files, html, parent)
                package = dict(
                    artifact=key,
                    commit=commit,
                    manifest=signature(files),
                    schema={"studio": True},
                    payload=storage.pack(config.data_dir / key),
                )
                return update(
                    "system",
                    "version",
                    "已恢复为新版本，保留最新业务数据。",
                    "delivered",
                    publication=package,
                    details={"buildSeconds": elapsed},
                )
            intent = (
                {"intent": "create" if sample else "change", "scope": "受控操作"}
                if not needs_model
                else coding.route(roles, ctx)
            )
            if intent["intent"] == "question":
                answer = roles.ask(coding.Advice, "根据当前工程回答用户问题，不写代码。", ctx)
                return update("Leader", "answer", answer.answer, "answered")
            if intent["intent"] in ("clarify", "unsupported"):
                return update("Leader", "question", intent["scope"], "clarify")
            if intent["intent"] == "bug" and parent:
                update("QA", "reproduce", "在稳定版本的独立副本复现故障。", "testing")
                probe = roles.design(
                    {
                        "目标": "复现用户故障。基于真实页面 data-test 给出可执行步骤和正确行为，不改变预期。",
                        **ctx,
                    }
                )
                proposed = [{**case.model_dump(), "contains": True} for case in probe.cases]
                cases = unique(proposed + job["previous"] + contract(original))
                findings = executor.execute(
                    config,
                    original,
                    "qa",
                    cloud=remote,
                    html=(parent / "preview.html").read_text(encoding="utf8"),
                    cases=cases,
                    bindings=qa_signals.locate(roles, cases, original),
                )
                ctx["复现结果"] = findings["checks"]
                if not any(
                    not c["passed"] and c.get("category") == "business" for c in findings["checks"]
                ):
                    return update(
                        "QA",
                        "clarify",
                        "当前版本没有复现业务故障，请补充触发步骤、输入和预期。",
                        "clarify",
                        details={"reproduction": findings["checks"]},
                        dispatch="reproduce",
                    )
                update(
                    "QA",
                    "reproduction",
                    "已执行稳定版回归，保留复现证据。",
                    details={"reproduction": findings["checks"], "_proposed": proposed},
                    dispatch="reproduce",
                )
            if update(
                "Router",
                "intent",
                intent["scope"],
                "planning",
                next_phase="plan",
                details={"_route": intent},
            ):
                return
        elif phase == "plan":
            ctx["复现结果"] = state.get("reproduction")
            if needs_model:
                ctx["约定"] = (
                    "围绕用户目标制定可复测的控件与业务约定，保持已有功能，优先复用合适的参考模块。"
                )
                if coding.from_scratch(job["text"]) and not parent:
                    ctx["约定"] = "从基础工程独立开发所有业务代码，定义可复测的控件与业务约定。"
                elif "console" in ctx["已安装模块"] or re.search(
                    "商品.{0,5}订单|库存.{0,12}下单", job["text"]
                ):
                    ctx["约定"] += (
                        "已有商品订单参考包含注册、角色、商品、库存、订单和销售。约定用 gate,name,password,enter,switch,logout,new,title,sku,price,initial,save,stock-0,plus-0,checkout,cancel-0,total 等现有控件。"
                    )
                plan = roles.plan(ctx).model_dump()
                if plan.get("clarification"):
                    return update(
                        "Leader",
                        "question",
                        plan["clarification"],
                        "clarify",
                        details={"plan": plan},
                    )
                if job["mode"] == "plan":
                    return update(
                        "Leader",
                        "plan",
                        plan["goal"],
                        "planned",
                        details={"plan": plan},
                        dispatch="planning",
                    )
            else:
                plan = {
                    "goal": job["text"],
                    "tasks": ["定位并改动源码"]
                    if static
                    else ["账号与权限", "商品与库存", "订单与取消", "销售汇总"],
                    "acceptance": [x["title"] for x in contract(files)],
                }
            if update(
                "system" if static else "Leader",
                "plan",
                plan["goal"],
                "developing",
                details={"plan": plan},
                next_phase="direct",
                dispatch="planning",
            ):
                return
        elif phase == "direct":
            direction = {"strategy": "console" if sample else "existing"}
            if needs_model and not parent:
                direction = coding.direct(roles, request())
            elif parent and not json.loads(files["project.json"])["modules"]:
                direction = {"strategy": "custom"}
            if direction["strategy"] in ("console", "collection") and not parent:
                recipe(files, direction["strategy"])
            if direction.get("title") and not parent:
                files["frontend/src/project.json"] = json.dumps(
                    {k: direction[k] for k in ("title", "accent")}, ensure_ascii=False
                )
            message = "已读取当前版本，沿用现有业务代码。"
            if not parent:
                message = {
                    "custom": "没有完整匹配的业务模板，从基础工程编写业务代码。",
                    "collection": "复用通用清单模块。",
                    "console": "复用商品与订单模块。",
                }[direction["strategy"]]
            if update(
                "ER",
                "workspace",
                message,
                "developing",
                details={
                    "_direction": direction,
                    "implementation": {
                        "strategy": direction["strategy"] if not parent else "existing",
                        "delivery": direction.get("delivery"),
                    },
                },
                checkpoint=checkpoint(),
                next_phase="code",
            ):
                return
        elif phase == "code":
            attempt = flow.repairs
            step = state.get("_step", 0)
            if step >= 8:
                return update("ER", "limit", "开发步骤达到上限，保留最新检查点。", "blocked")
            design = state.get("_design")
            observations = state.get("_observations", [])
            update(
                "ER",
                "task",
                "读取工程上下文并执行授权工具。",
                "developing",
                dispatch=f"engineering-{attempt}-{step}",
                assigned=True,
            )
            if design is None:
                update(
                    "QA",
                    "design",
                    "独立推导验收场景，与开发并行。",
                    dispatch="design",
                    assigned=True,
                )
            with ThreadPoolExecutor(max_workers=2) as pool:
                future = pool.submit(qa_design) if design is None else None
                if static and not attempt:
                    change = run("style", target=selected, prompt=job["text"])
                    files[change["file"]] = change["source"]
                    state["_visual"] = change["cases"]
                    ready, msg, observations = True, "已按 TSX 语法树写回选中节点。", []
                elif sample and not attempt:
                    ready, msg, observations = True, "完成商品、库存与订单模块装配。", []
                elif (
                    not parent
                    and not attempt
                    and not step
                    and state["_direction"]["strategy"] == "console"
                    and not state["_direction"]["extra_changes"]
                ):
                    ready, msg, observations = (
                        True,
                        "已复用库存、订单、权限和销售模块，写入项目名称与品牌主题。",
                        [],
                    )
                elif roles:
                    ready, msg, observations = coding.edit(
                        roles, request(), files, original, observations, build
                    )
                else:
                    return update("ER", "blocked", "返修需要可用的模型连接。", "blocked")
                if future:
                    design = future.result()
                    update(
                        "QA",
                        "design",
                        f"已建立 {len(design) + len(contract(files))} 项初始检查。",
                        dispatch="design",
                        details={"_design": design},
                    )
            if update(
                "ER",
                "tools",
                msg,
                "checking" if ready else "developing",
                dispatch=f"engineering-{attempt}-{step}",
                checkpoint=checkpoint(),
                details={
                    "_step": step + 1,
                    "_observations": observations,
                    "_tool_errors": (
                        state.get("_tool_errors", []) + [o for o in observations if "error" in o]
                    )[-3:]
                    if not ready
                    else [],
                    "_visual": state.get("_visual", []),
                    "files": [
                        k
                        for k in sorted(files.keys() | original.keys())
                        if files.get(k) != original.get(k)
                    ],
                },
                next_phase="build" if ready else "code",
            ):
                return
        elif phase == "replan":
            advice = roles.ask(
                coding.Advice,
                "Leader 只调整实现路径，保持原验收标准、底层权限和所有已用预算。",
                request(),
            )
            if update(
                "Leader",
                "replan",
                advice.answer,
                "developing",
                details={
                    "_direction": {**state["_direction"], "approach": advice.answer},
                    "_replanned": True,
                },
                dispatch="replan",
                next_phase="code",
            ):
                return
        elif phase == "build":
            try:
                html, elapsed = build()
            except BuildError as exc:
                n = state.get("_self", 0) + 1
                if n == 2 and roles and not state.get("_replanned"):
                    if update(
                        "ER",
                        "blocked_path",
                        "重复自检失败，申请 Leader 调整实现路径。",
                        "replanning",
                        details={"_error": str(exc), "_self": n},
                        next_phase="replan",
                    ):
                        return
                    phase = "replan"
                    continue
                if n > 2 or not roles:
                    return update(
                        "ER",
                        "build_failed",
                        "工程自检未通过，保留稳定版。",
                        "failed",
                        details={"error": str(exc)},
                    )
                if update(
                    "ER",
                    "self_repair",
                    f"工程自检失败，正在内部修复 {n}/2。",
                    "checking",
                    details={"_error": str(exc), "_self": n},
                    next_phase="code",
                ):
                    return
                phase = "code"
                continue
            key = uid()
            commit = history.save(config.data_dir, key, files, html, parent)
            sealed = dict(
                artifact=key, commit=commit, manifest=signature(files), schema={"studio": True}
            )
            inspect_api = bool(
                roles
                and not state.get("suite")
                and surface.get("routes")
                and state["_direction"]["strategy"] == "custom"
            )
            if update(
                "ER",
                "build",
                f"迁移、pytest、类型检查和 Vite 构建通过，用时 {elapsed} 秒。",
                "reviewing",
                details={
                    "_sealed": sealed,
                    "buildSeconds": elapsed,
                    "draft": key,
                    "_surface": surface,
                },
                checkpoint={**sealed, "payload": storage.pack(config.data_dir / key)},
                next_phase="backend_design" if inspect_api else "review",
            ):
                return
        elif phase == "backend_design":
            try:
                checks = acceptance.design(
                    roles,
                    job["text"],
                    state["plan"],
                    files["AGENTS.md"],
                    surface,
                    state["_direction"],
                    state.get("_design", []),
                )
            except ExecutionError as exc:
                return update(
                    "QA", "missing_checks", str(exc), "blocked", details={"error": str(exc)}
                )
            if update(
                "QA",
                "backend_checks",
                f"根据实际接口与业务表新增 {len(checks)} 组独立验收。",
                "reviewing",
                details={"_backend_checks": checks},
                dispatch="backend-design",
                next_phase="review",
            ):
                return
        elif phase == "review":
            sealed = state["_sealed"]
            suite = state.get("suite")
            if not suite:
                extra = qa_design(True)
                if custom_creation():
                    initial = state.get("_design", [])
                    api_cases = state.get("_backend_checks", [])
                    missing = acceptance.missing_rules(
                        initial + api_cases + extra, state["plan"]["acceptance"]
                    )
                    if not initial or not extra or missing:
                        message = "QA 缺少独立页面场景或补测，暂停采纳。"
                        if missing:
                            message = f"验收标准 {missing} 尚无关联断言，暂停采纳。"
                        return update(
                            "QA", "missing_checks", message, "blocked", details={"error": message}
                        )
                removed = state["plan"].get("replaced_expectations", [])
                prior = [c for i, c in enumerate(job["previous"], 1) if i not in removed]
                if static:
                    props = {(c["selector"], c.get("property")) for c in state.get("_visual", [])}
                    prior = [
                        c for c in prior if (c.get("selector"), c.get("property")) not in props
                    ]
                suite = unique(
                    prior
                    + state.get("_proposed", [])
                    + state.get("_design", [])
                    + extra
                    + state.get("_backend_checks", [])
                    + contract(files)
                    + state.get("_visual", [])
                )
                if roles and re.search(
                    r"视觉复核|对照设计稿|截图验收|视觉验收|我来确认|由我确认|人工确认|手动确认",
                    job["text"],
                ):
                    chosen = next(
                        (case for case in suite if case.get("kind", "browser") == "browser"), None
                    )
                    if not chosen:
                        return update(
                            "QA", "inconclusive", "当前没有可定位的视觉场景，暂停采纳。", "blocked"
                        )
                    chosen["image"] = True
            bindings = qa_signals.locate(roles, suite, files)
            if update(
                "QA",
                "freeze",
                f"已绑定 Git 提交 {sealed['commit'][:8]} 和 {len(suite)} 项冻结检查。",
                "testing",
                details={"suite": suite, "bindings": bindings, "suiteId": signature(suite)},
                candidate=sealed,
                dispatch=f"freeze-{flow.repairs}",
                next_phase="test",
            ):
                return
        elif phase == "test":
            sealed = state["_sealed"]
            folder = flow.download(sealed["artifact"])
            files = history.checkout(folder, sealed["commit"])
            html = (folder / "preview.html").read_text(encoding="utf8")
            cases = state["suite"]
            retry = state.get("_retry", 0)
            dispatch = f"qa-{flow.repairs}-{retry}"
            update(
                "QA",
                "start",
                "从封存候选独立启动验收环境。",
                "testing",
                dispatch=dispatch,
                assigned=True,
            )
            try:
                result = run("qa", html=html, cases=cases, bindings=state.get("bindings", {}))
                checks = result["checks"]
                if len(checks) != len(cases) or any(
                    a["title"] != b["title"] or a["expected"] != b["expected"]
                    for a, b in zip(checks, cases, strict=True)
                ):
                    raise ExecutionError("验收证据不完整。")
                decision = verdict(checks, flow.reports, flow.repairs)
                pictures = dict(state.get("_pictures", {}))
                manual = False
                if decision == "publish" and any(c.get("image") for c in cases):
                    picture = next((c.get("evidence") for c in checks if c.get("evidence")), None)
                    if not picture or len(picture) > 174000:
                        raise ExecutionError("没有取得有效的局部截图。")
                    pictures[sealed["artifact"]] = picture
                    manual = bool(re.search(r"我来确认|由我确认|人工确认|手动确认", job["text"]))
                    if not manual and roles:
                        try:
                            qa_signals.assess(roles, job["text"], checks)
                            decision = verdict(checks, flow.reports, flow.repairs)
                        except ExecutionError:
                            manual = True
                    else:
                        manual = True
                for check in checks:
                    check.pop("evidence", None)
            except ExecutionError as exc:
                result = {"elapsed": 0}
                checks = [
                    dict(
                        title="运行环境",
                        expected="就绪",
                        actual=str(exc)[:200],
                        passed=False,
                        category="environment",
                    )
                ]
                decision = "verify"
            record = {
                "attempt": flow.repairs,
                "suiteId": state.get("suiteId"),
                "checks": checks,
                "manifest": sealed["manifest"],
                "commit": sealed["commit"],
                "duration": result["elapsed"],
            }
            if decision == "verify":
                if retry >= 1:
                    return update(
                        "QA",
                        "inconclusive",
                        "环境或定位证据不足，停止发布。",
                        "blocked",
                        details={"inconclusive": checks},
                        dispatch=dispatch,
                    )
                if update(
                    "QA",
                    "retry",
                    "补证后重新验收，不扣返修次数。",
                    "testing",
                    details={
                        "_retry": retry + 1,
                        "inconclusive": checks,
                        "bindings": {
                            **state.get("bindings", {}),
                            **qa_signals.locate(roles, cases, files, checks),
                        },
                    },
                    dispatch=dispatch,
                    next_phase="test",
                ):
                    return
                phase = "test"
                continue
            if sealed["artifact"] in pictures:
                record["picture"] = sealed["artifact"]
            flow.reports = [*flow.reports, record]
            if manual and decision == "publish":
                return update(
                    "QA",
                    "confirm",
                    "功能已通过，请确认此候选的局部截图。",
                    "confirming",
                    dispatch=dispatch,
                    next_phase="publish",
                    details={
                        "reports": flow.reports,
                        "_pictures": pictures,
                        "confirmed": None,
                        "requiresConfirmation": True,
                    },
                )
            failures = [c for c in checks if not c["passed"]]
            if decision in ("limit", "stop"):
                return update(
                    "QA",
                    "stop",
                    "两次返修已用尽。" if decision == "limit" else "回归未缩小失败范围，停止返修。",
                    "failed",
                    details={"reports": flow.reports, "_pictures": pictures},
                    dispatch=dispatch,
                )
            if update(
                "QA",
                "result",
                f"{len(cases) - len(failures)}/{len(cases)} 项验收通过。",
                "testing",
                dispatch=dispatch,
                details={"reports": flow.reports, "_failures": failures, "_pictures": pictures},
                next_phase=decision,
            ):
                return
        elif phase == "repair":
            # A deterministic transformation can still expose a business regression.
            # Obtain a real engineering delegate before reserving the repair budget.
            if not roles:
                if not config.ai:
                    return update("system", "credentials", "返修需要可用的模型连接。", "blocked")
                roles = flow.roles = Agents(config)
                roles.usage.update(state.get("usage", {}))
            # Recheck the persisted status before decrementing the repair budget.
            update("QA", "failure", "业务断言失败，按原套件回归。", "testing")
            if update(
                "ER",
                "repair",
                f"根据失败证据开始第 {flow.repairs + 1} 次返修。",
                "repairing",
                repair=True,
                dispatch="repair-" + str(flow.repairs + 1),
                details={"_step": 0, "_self": 0, "_retry": 0, "_error": ""},
                next_phase="code",
            ):
                return
            flow.repairs += 1
        elif phase == "publish":
            return update(
                "system",
                "version",
                f"版本 V{job['base_version'] + 1} 已通过验收并采纳。",
                "delivered",
                publication=state["_sealed"],
            )
        else:
            raise ValueError("Unknown transition")
        phase = state["_phase"]
    raise ExecutionError("执行步骤达到上限。")
