"""Resume at the last committed boundary. Agents propose, the service advances the Run."""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

from pydantic import ValidationError

from . import acceptance, coding, executor, history, meter, stages, storage
from . import observations as qa_signals
from .agents import Agents
from .artifacts import preview
from .db import uid
from .engineering import context, turns
from .engineering import design as visual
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
            # A script that now reaches a later business assertion has fresh evidence.
            prior_failures = {x["title"]: x for x in prior[-1]["checks"] if not x["passed"]}

            def depth(row):
                return sum("断言通过" in s for s in row.get("observations", []))

            if failing != old or not any(
                depth(x) > depth(prior_failures[x["title"]]) for x in rows if not x["passed"]
            ):
                return "stop"
    return "repair"


def perform(flow, parent):
    started = time.monotonic()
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
    if artifact and state.get("_workManifest") and signature(files) != state["_workManifest"]:
        raise ExecutionError("工作副本与已保存的检查点摘要不符。")
    scope = job["scope"]
    if "rules" in scope:
        files["AGENTS.md"] = scope["rules"]
    if job["mode"] == "build" and not job.get("restore"):
        files["AGENTS.md"] = coding.toolkit.project_rules(files["AGENTS.md"], job["text"])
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
        flow.roles.prior = job.get("prior", {})
        flow.roles.usage.update(meter.normalized(state.get("usage", {})))
    roles = flow.roles
    ctx = context.planning(original, scope, job)
    ctx["项目规则"] = files["AGENTS.md"]
    if job["previous"]:
        ctx["当前验收标准"] = [(t["title"], t["expected"]) for t in job["previous"]]

    def execution_id(key):
        return signature([job["id"], job.get("lease"), key])[:32]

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
        info = {
            "preferenceRevision": signature(scope.get("preferences", "")),
            "rulesRevision": signature(files["AGENTS.md"]),
            **(details or {}),
            "_phase": state.get("_phase", "route"),
        }
        if "checkpoint" in kw:
            info["_workManifest"] = signature(files)
        state.update(info)
        if dispatch:
            kw["assignment"] = dict(
                key=dispatch,
                status="assigned" if assigned else "done",
                candidate=state.get("draft"),
                execution=execution_id(dispatch),
                evidence={
                    "status": "assigned" if assigned else "completed",
                    "summary": message[:500],
                    "artifactRefs": [v for v in [state.get("_work"), state.get("draft")] if v],
                    "evidenceRefs": [state.get("suiteId")] if state.get("suiteId") else [],
                    "usage": dict(getattr(roles, "usage", {})),
                    "reportId": signature(info["reports"][-1]) if info.get("reports") else None,
                },
            )
        # Vercel consumers yield at durable boundaries. Local workers continue in-process.
        # The routing checkpoint is already durable. A quick intent can start
        # planning in this invocation instead of waiting through a queue handoff.
        inline_plan = kind == "intent" and next_phase == "plan" and time.monotonic() - started < 10
        pause = bool(config.hosted and next_phase and not inline_plan)
        flow.emit(actor, kind, message, status, details=info, pause=pause, **kw)
        return pause

    def run(action, **kwargs):
        return executor.execute(config, files, action, cloud=remote, **kwargs)

    surface = state.get("_surface", {})

    last_checks = {}

    def build():
        nonlocal surface, last_checks
        validate(files)
        stage = stages.current(state, flow.repairs)
        final = not stage or stage["last"]
        res = run("build", integrity=bool(final and not job.get("restore")))
        surface = res.get("surface", {})
        if res.get("generated"):
            files.update(res["generated"])
            validate(files)
        last_checks = {
            "migration": "passed",
            "pytest": res.get("tests", "")[-230:],
            "typescript": "passed",
            "vite": "passed",
            "mount": "passed",
            **res.get("checks", {}),
        }
        if not parent and not sample and final:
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

    def retained_checks():
        removed = state["plan"].get("replaced_expectations", [])
        return [c for i, c in enumerate(job["previous"], 1) if i not in removed]

    def qa_design(after=False):
        if not needs_model:
            return []
        commerce = "console" in json.loads(files["project.json"])["modules"]
        req = {"用户": ctx["用户"], "计划": state["plan"], "规则": files["AGENTS.md"]}
        if job["previous"]:
            req["稳定版仍生效的场景"] = [c["title"] for c in retained_checks()][:40]
        if after:
            req.update(coding.context(files))
            req["关联代码"] = coding.toolkit.retrieve(files, ctx["用户"], "QA")
            req.update(
                {
                    "接口与数据表": {k: v for k, v in surface.items() if k != "dom"},
                    "本次改动": state.get("files", []),
                    "已有场景": [
                        {k: t[k] for k in ("title", "target", "expected") if k in t}
                        for t in state.get("_design", [])
                    ],
                    "真实页面结构": surface.get("dom", []),
                    "优先结合原始需求核对的导航，非确定缺陷": surface.get("integrity", {}).get(
                        "review", []
                    ),
                }
            )
        linked = state["plan"].get("requirements")
        if not linked and not custom_creation():
            return coding.independent(roles, req, commerce, after)
        criteria = state["plan"]["acceptance"]
        prior = state.get("_design", []) + state.get("_backend_checks", []) if after else []
        if after:
            appearance = acceptance.appearance_checks(state["plan"])
            prior = prior + appearance
            req["浏览器已单独测量的外观项目"] = [test["expected"] for test in appearance]
        req["对应标准"] = list(enumerate(criteria, 1))
        req["尚无用例的标准"] = acceptance.missing_rules(prior, criteria)
        if linked:
            req["尚无用例的标准"] = [
                i for i, ids in enumerate(acceptance.coverage(prior, state["plan"]), 1) if not ids
            ]
        extra = []
        for _ in range(2):
            try:
                new = coding.independent(roles, req, False, after)
                new, submissions = qa_signals.guard_submissions(new, state["plan"], job["text"])
                new, corrections = qa_signals.guard_rejections(new, state["plan"], job["text"])
                new = acceptance.bind_browser_checks(new, surface if after else {})
                acceptance.check_display_examples(
                    new, state["plan"], job["text"], surface.get("dom", []) if after else []
                )
                missing = acceptance.missing_rules(prior + extra + new, criteria)
                if submissions or corrections:
                    state.setdefault("_qa_draft_changes", []).extend(submissions + corrections)
                extra.extend(new)
                if linked:
                    missing = [
                        i
                        for i, ids in enumerate(
                            acceptance.coverage(prior + extra, state["plan"]), 1
                        )
                        if not ids
                    ]
                if not after or not missing:
                    return extra
                req["尚无用例的标准"] = missing
                req["上次定义的问题"] = (
                    f"仍未覆盖标准 {missing}，请只补充缺少的场景，不能改变原用例和预期。"
                )
            except ValueError as exc:
                if isinstance(exc, ValidationError):
                    issues = exc.errors(include_input=False, include_url=False)
                    detail = "，".join(
                        f"{'.'.join(map(str, item['loc']))} {item['msg']}" for item in issues[:3]
                    )
                else:
                    detail = str(exc)
                req["上次定义的问题"] = detail[:240]
                req["修订要求"] = "保留原始业务条件与操作范围，修正上次的检查方式。"
                state.setdefault("_qa_feedback", []).append(detail[:240])
        if not extra:
            message = req.get("上次定义的问题", "没有返回可执行的页面断言。")
            state["_qa_error"] = message
        return extra

    def request():
        plan = state["plan"]
        stage = stages.current(state, flow.repairs)
        focus = [
            dict(
                rule=i,
                original=[plan["sources"][n - 1] for n in link["sources"]],
                expected=plan["acceptance"][i - 1],
            )
            for i, link in enumerate(plan.get("requirements", []), 1)
            if not stage or stage["last"] or i in stage["rules"]
        ]
        return {
            "本阶段需求核对": focus,
            **ctx,
            "计划": state["plan"],
            "当前失败证据": state.get("_failures", []),
            "实施建议": state.get("_direction"),
            "当前阶段": stage,
            "已完成阶段": [
                {k: s.get(k) for k in ("id", "goal", "files", "interfaceChanges", "tables")}
                for s in state.get("stages", [])
            ],
            "当前接口": surface.get("routes", {}),
            "修复": bool(flow.repairs),
            "反馈": state.get("_error", ""),
            "工具错误": state.get("_tool_errors", []),
            "轮次": f"{state.get('_stage_step', 0) + 1}/8，优先完成可编译的实现并 finish。",
        }

    for _ in range(100):
        if phase == "recheck":
            source = state["_sealed"]
            if (
                signature(state["suite"]) != state["suiteId"]
                or signature(files) != source["manifest"]
            ):
                raise ExecutionError("重验前源码或测试集校验失败。")
            folder = flow.download(source["artifact"])
            if history.checkout(folder, source["commit"]) != files:
                raise ExecutionError("重验前 Git 工作树校验失败。")
            payload = storage.pack(folder)
            key = uid()
            storage.restore_cache(config, key, payload)
            sealed = {**source, "artifact": key}
            if update(
                "QA",
                "recheck",
                "沿用已封存的提交和测试集，重新采集证据。",
                "reviewing",
                details={"_sealed": sealed, "draft": key, "_work": key},
                candidate={**sealed, "payload": payload},
                dispatch=f"freeze-{flow.repairs}",
                next_phase="test",
            ):
                return
        elif phase == "route":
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
            if needs_model:
                update("Router", "reading", "正在阅读你的需求，确认要做的内容。", "running")
            intent = (
                {"intent": "create" if sample else "change", "scope": "受控操作"}
                if not needs_model
                else coding.route(
                    roles,
                    context.routing(ctx),
                )
            )
            if intent["intent"] == "question":
                answer = roles.ask(
                    coding.Advice,
                    "根据当前工程回答用户问题，不写代码。",
                    {
                        **coding.context(original),
                        **ctx,
                        "关联代码": coding.toolkit.retrieve(original, job["text"], "Leader"),
                    },
                )
                return update("Leader", "answer", answer.answer, "answered")
            if intent["intent"] in ("clarify", "unsupported"):
                return update("Leader", "question", intent["scope"], "clarify")
            if intent["intent"] == "bug" and parent:
                update("QA", "reproduce", "在稳定版本的独立副本复现故障。", "testing")
                probe = roles.design(
                    {
                        **coding.context(original),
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
                details={"_route": intent, "routing": intent},
            ):
                return
        elif phase == "plan":
            if needs_model:
                update("Leader", "planning", "正在整理功能和检查要点。", "planning")
            ctx["复现结果"] = state.get("reproduction")
            ctx["原文片段"] = state.get("_route", {}).get("parts", [])
            if parent:
                ctx["关联代码"] = coding.toolkit.retrieve(original, ctx["用户"], "Leader")
                ctx["工程文件"] = sorted(original)
            if needs_model:
                ctx["可参考的已实现模块"] = {
                    name: entry[0] for name, entry in coding.CATALOG.items()
                }
                ctx["约定"] = (
                    "围绕用户目标制定可复测的控件与业务约定，保持已有功能，优先复用合适的参考模块。"
                )
                if coding.from_scratch(job["text"]) and not parent:
                    ctx["约定"] = "从基础工程独立开发所有业务代码，定义可复测的控件与业务约定。"
                elif "console" in ctx["已安装模块"]:
                    ctx["约定"] += (
                        "已有商品订单参考包含注册、角色、商品、库存、订单和销售。约定用 gate,name,password,enter,switch,logout,new,title,sku,price,initial,save,stock-0,plus-0,checkout,cancel-0,total 等现有控件。"
                    )
                try:
                    # Omit starter code for new projects only. Engineer still gets its tools and source.
                    plan = roles.architect(
                        ctx
                        if parent
                        else {k: v for k, v in ctx.items() if k not in ("页面", "API", "工程文件")}
                    )
                except ValueError as exc:
                    message = (
                        str(exc)
                        if str(exc).startswith("计划未覆盖需求")
                        else "未生成可执行的计划，请重试。"
                    )
                    return update(
                        "Leader", "incomplete_plan", message, "blocked", details={"error": message}
                    )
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
                if len(state["plan"].get("work", {}).get("stages", [])) > 1:
                    direction["strategy"] = "custom"
            elif parent and not json.loads(files["project.json"])["modules"]:
                direction = {"strategy": "custom"}
            if direction["strategy"] in ("console", "collection") and not parent:
                recipe(files, direction["strategy"])
            design_spec = visual.reference(files)
            if needs_model:
                design_spec = visual.install(
                    files, state["plan"].get("design"), direction, not parent
                )
                if design_spec and not parent:
                    direction["accent"] = design_spec["tokens"]["accent"]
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
                if len(state["plan"].get("work", {}).get("stages", [])) > 1:
                    message = "按阶段从基础工程开发，保留参考库供查阅。"
            if update(
                "Engineer",
                "workspace",
                message,
                "developing",
                details={
                    "_direction": direction,
                    "implementation": {
                        "strategy": direction["strategy"] if not parent else "existing",
                        "delivery": direction.get("delivery"),
                        "style": design_spec["style"] if design_spec else None,
                    },
                },
                checkpoint=checkpoint(),
                next_phase="code",
            ):
                return
        elif phase == "code":
            attempt = flow.repairs
            step = state.get("_step", 0)
            stage = stages.current(state, attempt)
            if state.get("_stage_step", step) >= 8:
                return update("Engineer", "limit", "开发步骤达到上限，保留最新检查点。", "blocked")
            design = state.get("_design")
            observations = state.get("_observations", [])
            memory = state.get("_turn", {})
            before = turns.revisions(files)
            update(
                "Engineer",
                "task",
                f"阶段 {stage['id']}/{stage['total']} · {stage['title']}"
                if stage
                else "读取工程上下文并执行授权工具。",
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
                elif roles:
                    ready, msg, observations = coding.edit(
                        roles, {**request(), "_turn": memory}, files, original, observations, build
                    )
                else:
                    return update("Engineer", "blocked", "返修需要可用的模型连接。", "blocked")
                if future:
                    design = future.result()
                    update(
                        "QA",
                        "design",
                        f"已建立 {len(design) + len(contract(files))} 项初始检查。",
                        dispatch="design",
                        details={
                            "_design": design,
                            "_qa_error": state.get("_qa_error"),
                            "_qa_feedback": state.get("_qa_feedback", []),
                            "_qa_draft_changes": state.get("_qa_draft_changes", []),
                        },
                    )
            turn = turns.record(memory, before, files, observations)
            blocked = False
            if not ready and turn["handoff"]:
                ready = True
                msg = "修改已通过自检，结束重复查看，开始独立构建。"
            elif not ready and turn["stalled"] >= 2:
                blocked = True
                msg = "连续两轮没有新修改或检查结果，已暂停并保存当前进度。"
            elif not ready and (turn["stalled"] or turn["reviewed"]):
                msg = "正在核对已有修改，避免重复查看相同内容。"
            paused = update(
                "Engineer",
                "no_progress" if blocked else "tools",
                msg,
                "blocked" if blocked else "checking" if ready else "developing",
                dispatch=f"engineering-{attempt}-{step}",
                checkpoint=checkpoint(),
                details={
                    "_step": step + 1,
                    "_turn": turn,
                    "toolHistory": (
                        state.get("toolHistory", [])
                        + [
                            {
                                "step": step + 1,
                                "attempt": attempt,
                                "stage": stage["id"] if stage else None,
                                "repeated": turn["repeated"],
                                "handoff": turn["handoff"],
                                "actions": [
                                    {
                                        "tool": o.get("tool"),
                                        "path": o.get("path", "")[:180],
                                        "ok": "error" not in o,
                                        **({"reused": True} if o.get("reused") else {}),
                                    }
                                    for o in observations
                                ],
                            }
                        ]
                    )[-70:],
                    "_stage_step": state.get("_stage_step", step) + 1,
                    "_observations": context.tool_results(
                        list(turns.current_results(observations, files))
                    ),
                    "_tool_errors": (
                        state.get("_tool_errors", []) + [o for o in observations if "error" in o]
                    )[-3:]
                    if not ready and not turn["checked"]
                    else [],
                    "_visual": state.get("_visual", []),
                    "files": [
                        k
                        for k in sorted(files.keys() | original.keys())
                        if files.get(k) != original.get(k)
                    ],
                },
                next_phase=None if blocked else "build" if ready else "code",
            )
            if paused or blocked:
                return
        elif phase == "replan":
            advice = roles.ask(
                coding.Advice,
                "Leader 只调整实现路径，保持原验收标准、底层权限和所有已用预算。"
                + coding.TEST_ENVIRONMENT,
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
                    "_turn": {},
                    "_observations": [],
                    "_tool_errors": [],
                },
                dispatch="replan",
                next_phase="code",
            ):
                return
        elif phase == "build":
            completed = state.get("stages", [])
            stage = stages.current(state, flow.repairs)
            try:
                html, elapsed = build()
                if stage:
                    proof = stages.evidence(
                        stage,
                        files,
                        original,
                        completed[-1] if completed else {},
                        surface,
                        elapsed,
                        last_checks,
                    )
                    completed = [*completed, proof]
            except BuildError as exc:
                n = state.get("_self", 0) + 1
                if n == 2 and roles and not state.get("_replanned"):
                    if update(
                        "Engineer",
                        "blocked_path",
                        "重复自检失败，申请 Leader 调整实现路径。",
                        "replanning",
                        details={"_error": str(exc), "_self": n, "_turn": {}, "_observations": []},
                        next_phase="replan",
                    ):
                        return
                    phase = "replan"
                    continue
                if n > 2 or not roles:
                    return update(
                        "Engineer",
                        "build_failed",
                        "工程自检未通过，保留稳定版。",
                        "failed",
                        details={"error": str(exc)},
                    )
                if update(
                    "Engineer",
                    "self_repair",
                    f"工程自检失败，正在内部修复 {n}/2。",
                    "checking",
                    details={"_error": str(exc), "_self": n, "_turn": {}, "_observations": []},
                    next_phase="code",
                ):
                    return
                phase = "code"
                continue
            if stage and not stage["last"]:
                key = uid()
                proof["checkpoint"] = key
                if update(
                    "Engineer",
                    "stage_checked",
                    f"阶段 {stage['id']} 已检查并保存 · 下一阶段 {state['plan']['work']['stages'][len(completed)]['title']}",
                    "developing",
                    next_phase="code",
                    dispatch=f"stage-{stage['id']}",
                    details={
                        "stages": completed,
                        "stagePreview": key,
                        "_surface": surface,
                        "_self": 0,
                        "_stage_step": 0,
                        "_turn": {},
                        "_error": "",
                        "_observations": [],
                        "_tool_errors": [],
                        "_work": key,
                    },
                    checkpoint={
                        "artifact": key,
                        "payload": storage.draft(config, key, files, html),
                    },
                ):
                    return
                phase = "code"
                continue
            key = uid()
            commit = history.save(config.data_dir, key, files, html, parent)
            if stage:
                proof["checkpoint"] = key
            sealed = dict(
                artifact=key, commit=commit, manifest=signature(files), schema={"studio": True}
            )
            backend_required = state["_direction"]["strategy"] == "custom" or any(
                item["proof"] in ("api", "concurrency")
                for item in state["plan"].get("requirements", [])
            )
            inspect_api = bool(
                roles
                and not state.get("suite")
                and surface.get("routes")
                and (backend_required or state["plan"].get("work", {}).get("needs_script"))
            )
            if update(
                "Engineer",
                "build",
                f"迁移、pytest、类型检查和 Vite 构建通过，用时 {elapsed} 秒。",
                "reviewing",
                details={
                    "_sealed": sealed,
                    "stages": completed,
                    "engineeringChecks": last_checks,
                    "integrity": surface.get("integrity"),
                    "files": [
                        k
                        for k in sorted(files.keys() | original.keys())
                        if files.get(k) != original.get(k)
                    ],
                    "buildSeconds": elapsed,
                    "draft": key,
                    "_surface": surface,
                },
                checkpoint={**sealed, "payload": storage.pack(config.data_dir / key)},
                next_phase=("backend_design" if backend_required else "script_design")
                if inspect_api
                else "review",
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
                    retained_checks(),
                    any(
                        re.search(r"cookie|session", body, re.I)
                        for path, body in files.items()
                        if path.startswith("backend/") and path.endswith(".py")
                    ),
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
                next_phase="script_design"
                if state["plan"].get("work", {}).get("needs_script")
                or len(state.get("stages", [])) > 1
                or state["_direction"]["strategy"] == "custom"
                else "review",
            ):
                return
        elif phase == "script_design":
            try:
                scripts = acceptance.scripts(
                    roles,
                    job["text"],
                    state["plan"],
                    surface,
                    files,
                    state.get("_backend_checks", []),
                    retained_checks(),
                )
            except ExecutionError as exc:
                return update(
                    "QA", "missing_script", str(exc), "blocked", details={"error": str(exc)}
                )
            if update(
                "QA",
                "script",
                f"已校验 {len(scripts)} 个独立 Python 测试脚本。",
                "reviewing",
                details={"_backend_checks": state.get("_backend_checks", []) + scripts},
                dispatch="qa-script",
                next_phase="review",
            ):
                return
        elif phase == "review":
            sealed = state["_sealed"]
            suite = state.get("suite")
            links = state.get("coverage", [])
            if not suite:
                initial = state.get("_design", [])
                if state.get("resumedFrom") and not initial and state["plan"].get("requirements"):
                    # An interrupted design may be missing. Reconstruct it from the original
                    # brief only. No implementation, checks or observed outputs go into it.
                    initial = qa_design()
                    update(
                        "QA",
                        "design",
                        f"按原计划建立 {len(initial)} 项独立检查。",
                        details={"_design": initial, "_qa_error": state.get("_qa_error")},
                    )
                extra = qa_design(True)
                if state.get("_qa_feedback"):
                    update(
                        "QA",
                        "test_review",
                        "已重新核对检查步骤和原始需求。",
                        details={"qaFeedback": state["_qa_feedback"]},
                    )
                api_cases = state.get("_backend_checks", []) + acceptance.appearance_checks(
                    state["plan"]
                )
                if custom_creation() or state["plan"].get("requirements"):
                    missing = acceptance.missing_rules(
                        initial + api_cases + extra, state["plan"]["acceptance"]
                    )
                    if (
                        not initial
                        or not extra
                        or (missing and not state["plan"].get("requirements"))
                    ):
                        message = "QA 缺少独立页面场景或补测，暂停采纳。"
                        if missing:
                            message = f"验收标准 {missing} 尚无关联断言，暂停采纳。"
                        if state.get("_qa_error"):
                            message += "场景校验反馈：" + state["_qa_error"]
                        return update(
                            "QA", "missing_checks", message, "blocked", details={"error": message}
                        )
                prior = retained_checks()
                if static:
                    props = {(c["selector"], c.get("property")) for c in state.get("_visual", [])}
                    prior = [
                        c for c in prior if (c.get("selector"), c.get("property")) not in props
                    ]
                compiled, changes = qa_signals.prepare(
                    initial + extra, surface.get("dom", []), job["text"], state["plan"]
                )
                changes = [*state.get("_qa_draft_changes", []), *changes]
                if changes:
                    update(
                        "QA",
                        "test_adjusted",
                        f"冻结前核对并修正了 {len(changes)} 项检查的操作方式。",
                        details={"qaCorrections": changes},
                    )
                current = unique(compiled + api_cases)
                links = acceptance.coverage(current, state["plan"])
                gaps = [i for i, ids in enumerate(links, 1) if not ids]
                if gaps:
                    message = f"标准 {gaps} 缺少匹配的操作或结果断言，未采纳候选。"
                    return update(
                        "QA",
                        "missing_checks",
                        message,
                        "blocked",
                        details={"error": message, "missingEvidence": gaps},
                    )
                # Current indices must not bind to reused rule numbers from historical suites.
                prior = prior + state.get("_proposed", [])
                suite = unique(
                    (current + prior if links else prior + compiled + api_cases)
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
                details={
                    "suite": suite,
                    "bindings": bindings,
                    "suiteId": signature(suite),
                    "coverage": links,
                },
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
                readers = state.get("qaReaders", [])
                result = run(
                    "qa",
                    html=html,
                    cases=qa_signals.executable(cases, readers),
                    bindings=state.get("bindings", {}),
                )
                checks = result["checks"]
                if len(checks) != len(cases) or any(
                    a["title"] != b["title"] or a["expected"] != b["expected"]
                    for a, b in zip(checks, cases, strict=True)
                ):
                    raise ExecutionError("验收证据不完整。")
                fixes = qa_signals.repair_readers(cases, checks) if not retry else []
                for check in checks:
                    check.pop("diagnostic", None)
                decision = "verify" if fixes else verdict(checks, flow.reports, flow.repairs)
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
                fixes = []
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
                "candidateId": sealed["artifact"],
                "executionId": execution_id(dispatch),
                "dispatch": dispatch,
                "testRevision": qa_signals.test_revision(
                    cases, state.get("bindings", {}), state.get("qaReaders", [])
                ),
                "requirementRevision": signature([state["plan"], state.get("coverage", [])]),
                "environment": result.get("environment", "isolated-test"),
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
                revised = [
                    *state.get("qaReaders", []),
                    *(f for f in fixes if f not in state.get("qaReaders", [])),
                ]
                audit = {
                    **record,
                    "before": state.get("qaReaders", []),
                    "after": revised,
                }
                if update(
                    "QA",
                    "retry",
                    "正在重新确认提交后出现的输入错误提示，其他检查照常执行。"
                    if any("validationTarget" in f for f in fixes)
                    else f"已将 {len(fixes)} 项检查改为逐条核对同一条记录的字段，正在重新检查。"
                    if fixes
                    else "正在重新确认页面控件和检查结果。",
                    "testing",
                    details={
                        "_retry": retry + 1,
                        "inconclusive": checks,
                        "qaReaders": revised,
                        "qaRechecks": [*state.get("qaRechecks", []), audit],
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
                roles.prior = job.get("prior", {})
                roles.usage.update(meter.normalized(state.get("usage", {})))
            # Recheck the persisted status before decrementing the repair budget.
            update("QA", "failure", "业务断言失败，按原套件回归。", "testing")
            if update(
                "Engineer",
                "repair",
                f"根据失败证据开始第 {flow.repairs + 1} 次返修。",
                "repairing",
                repair=True,
                dispatch="repair-" + str(flow.repairs + 1),
                details={
                    "_step": 0,
                    "_stage_step": 0,
                    "_self": 0,
                    "_retry": 0,
                    "_error": "",
                    "_turn": {},
                    "_observations": [],
                    "_tool_errors": [],
                },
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
