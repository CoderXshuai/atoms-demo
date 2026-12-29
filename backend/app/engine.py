"""One deterministic state machine. Only the four role adapters call a model."""

import hashlib
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor

from . import meter, runtime, storage
from .agents import Agents
from .artifacts import SOURCES, read_files, save_artifact, template
from .db import uid
from .journal import Stale

log = logging.getLogger("atoms.runner")


def example():
    def case(name, keys, target, expected, width):
        return dict(
            title=name,
            width=width,
            steps=[dict(action="click", target=k, value="") for k in keys],
            target=target,
            expected=expected,
        )

    return [
        case("首次打开显示 25 分钟", [], "time", "25:00", 1280),
        case("短休息切换至 5 分钟", ["mode-5"], "time", "05:00", 390),
        case("开始后出现暂停操作", ["toggle"], "toggle", "暂停", 1280),
        case("重置保留所选时长", ["mode-15", "toggle", "reset"], "time", "15:00", 390),
    ]


def context(files):
    return {key: files[key] for key in [*SOURCES, "model.json", "AGENTS.md"]}


def manifest(files):
    return hashlib.sha256(
        json.dumps(files, sort_keys=True, ensure_ascii=False).encode("utf8")
    ).hexdigest()


class Flow:
    def __init__(self, config, journal, job):
        self.config, self.journal, self.job = config, journal, job
        self.seq = job["seq"]
        self.roles = None
        self.repairs = job["repairs"]
        self.reports = job["result"].get("reports", [])

    def emit(self, actor, kind, message, status=None, **kwargs):
        self.seq += 1
        if getattr(self.roles, "usage", None):
            kwargs.setdefault("details", {})["usage"] = self.roles.usage.copy()
        self.journal.update(
            self.job, seq=self.seq, actor=actor, kind=kind, message=message, status=status, **kwargs
        )

    def download(self, key):
        if key is None:
            return None
        folder = self.config.data_dir / key
        if not (folder / "history.bundle").is_file():
            return storage.restore_cache(self.config, key, self.journal.fetch(self.job, key))
        return folder

    def draft(self, files, html):
        if self.job["base_version"] or self.repairs or self.job["result"].get("draft"):
            return
        key = uid()
        payload = storage.draft(self.config, key, files, html)
        self.emit(
            "Engineer",
            "draft",
            "首个可运行草稿已就绪，等待正式验收。",
            candidate={"artifact": key, "payload": payload},
        )

    def publish(self, files, html, parent, restored=False):
        self.emit(
            "Engineer" if not restored else "system",
            "commit",
            "封存已核验的源码、项目规则与构建产物。",
            "publishing",
        )
        key = uid()
        from .history import save

        commit = (save if self.config.hosted else save_artifact)(
            self.config.data_dir, key, files, html, parent
        )
        package = dict(
            commit=commit,
            artifact=key,
            schema=json.loads(files["model.json"]),
            manifest=manifest(files),
        )
        if self.config.hosted or (self.config.worker_url and not hasattr(self.journal, "sessions")):
            package["payload"] = storage.pack(self.config.data_dir / key)
        self.emit(
            "system",
            "version",
            f"版本 V{self.job['base_version'] + 1} 已保存。",
            "delivered",
            publication=package,
        )

    def run(self):
        try:
            self.execute()
        except Stale:
            return
        except Exception as e:
            log.warning("Run %s stopped (%s)", self.job["id"], type(e).__name__)
            if isinstance(e, runtime.ExecutionError):
                reason = str(e)
            elif isinstance(e, runtime.BuildError):
                reason = "工程自检未通过，未送交 QA。请缩小修改范围后重试。"
            elif type(e).__module__.startswith("openai"):
                status = getattr(e, "status_code", None)
                if status in (401, 403):
                    reason = "模型服务拒绝访问，请检查服务端的接口授权和模型权限。"
                elif status == 429:
                    reason = "模型服务限流或额度不足。请稍后重试，已验收版本不受影响。"
                else:
                    code = f"（HTTP {status}）" if status else ""
                    reason = f"模型请求未完成{code}。可重试本次任务，已保存的开发进度会继续使用。"
            elif type(e).__name__ in {"ValidationError", "JSONDecodeError", "ValueError"}:
                reason = "模型返回的数据不符合项目约定，未变更当前版本。"
            elif "Sandbox" in type(e).__name__ or "Vercel" in type(e).__name__:
                reason = "沙箱暂不可用，请检查运行环境后再试。"
            else:
                reason = "本次运行中断，已保留原版本。请稍后重试。"
            try:
                self.emit(
                    "system",
                    "error",
                    reason,
                    "failed",
                    details={"error": reason, "category": type(e).__name__},
                )
            except Stale:
                pass

    def execute(self):
        job = self.job
        parent = self.download(job["base"])
        if self.config.fullstack and (job.get("studio") or (not parent and job["mode"] != "demo")):
            from .pipeline import perform

            return perform(self, parent)
        if job["restore"]:
            saved = self.download(job["restore"])
            original = storage.sources(storage.unpack(storage.pack(saved)))
            self.publish(
                original, (saved / "preview.html").read_text(encoding="utf8"), parent, True
            )
            return
        fixture = job["mode"] == "demo"
        files = read_files(parent) if parent else template()
        if "rules" in job["scope"]:
            files["AGENTS.md"] = job["scope"]["rules"]
        selection = job["scope"].get("selection")
        color = re.fullmatch(
            r"把选中元素的文字颜色改为 (#[a-fA-F0-9]{6})，保留原有内容和交互。", job["text"]
        )
        if fixture:
            self.emit(
                "Leader",
                "plan",
                "使用内置的 Still 计时器示例，实测构建、桌面与移动端交互。",
                "planning",
            )
            suite = example()
            self.emit("QA", "design", "载入 4 个固定验收场景，使用独立测试数据。")
            self.emit("Engineer", "build", "检查模板类型、编译产物及 Python 记录接口。", "checking")
            html = (
                runtime.build_remote(self.config, files)
                if self.config.hosted
                else runtime.local_check(lambda: None)
            )
            self.emit("Engineer", "checks", "示例已完成构建，交给 QA。")
        elif (
            color
            and selection
            and selection["line"]
            and selection["col"]
            and job["mode"] == "build"
        ):
            self.emit(
                "Engineer", "style", "定位选中的 JSX 节点，仅修改该节点的文字颜色。", "developing"
            )
            expected = color.group(1).lower()
            suite = [
                dict(
                    title="核对选中节点的计算颜色",
                    target="picked",
                    expected=expected,
                    steps=[],
                    width=1280,
                    style=selection,
                )
            ]
            suite.extend(x for x in job["previous"] if not x.get("style"))
            self.emit("QA", "design", "核验浏览器计算样式，并保留已有交互用例。")
            files["src/App.tsx"] = (
                runtime.color_remote(self.config, files["src/App.tsx"], selection, expected)
                if self.config.hosted
                else runtime.set_color(files["src/App.tsx"], selection, expected)
            )
            self.emit(
                "Engineer",
                "compile",
                "范围检查已通过，执行工程自检。",
                "checking",
                details={"files": ["src/App.tsx"]},
            )
            html = runtime.build_remote(self.config, files)
            self.emit("Engineer", "checks", "类型检查和构建完成。")
            self.emit("QA", "review", "已核对修改范围，补充移动端样式检查。", "reviewing")
            suite.append({**suite[0], "title": "移动端文字颜色", "width": 390})
            request = {"要求": job["text"], "选中目标": selection}
            roles = None
        else:
            if not self.config.ai:
                raise runtime.ExecutionError("尚未配置模型，请使用内置示例或检查 Worker 配置。")
            roles = self.roles = Agents(self.config)
            if hasattr(roles, "usage") and "usage" in job["result"]:
                roles.usage.update(meter.normalized(job["result"]["usage"]))
            request = {"要求": job["text"], "已有项目": bool(parent), "补充信息": job["scope"]}
            if parent:
                request["项目"] = context(files)
                request["当前验收标准"] = job["previous"]
            self.emit("router", "classify", "识别本次请求。", "routing")
            route = roles.route(request)
            if route.intent in ("clarify", "unsupported"):
                self.emit(
                    "Leader",
                    "scope",
                    route.scope,
                    "clarify" if route.intent == "clarify" else "blocked",
                )
                return
            if route.intent == "question":
                self.emit("Leader", "answer", roles.answer(request), "answered")
                return
            direct = bool(
                parent
                and job["scope"].get("selection")
                and job["scope"].get("static")
                and route.intent == "change"
                and job["mode"] == "build"
            )
            if direct:
                plan = {
                    "goal": job["text"],
                    "tasks": ["修改选定元素的静态属性"],
                    "acceptance": [job["text"]],
                    "controls": [job["scope"]["selection"]["target"]],
                    "clarification": None,
                }
            else:
                self.emit("Leader", "start", "核对需求、现有版本和验收条件。", "planning")
                plan = roles.plan(request).model_dump()
                if plan["clarification"]:
                    self.emit(
                        "Leader",
                        "clarify",
                        plan["clarification"],
                        "clarify",
                        details={"plan": plan},
                    )
                    return
            self.emit(
                "Leader" if not direct else "system",
                "plan",
                plan["goal"] + "\n" + "\n".join("· " + t for t in plan["tasks"]),
                "planned" if job["mode"] == "plan" else "developing",
                details={"plan": plan},
            )
            if job["mode"] == "plan":
                return
            if not self.config.cloud:
                raise runtime.ExecutionError("云端沙箱未连接，已保存计划。")
            request["计划"] = plan
            request["项目规则"] = files["AGENTS.md"]
            self.emit("QA", "design", "根据验收标准独立设计交互场景。")
            if route.intent == "bug" and parent:
                prior = roles.design(request).model_dump()["cases"]
                self.emit("QA", "reproduce", "在上个正式版本的副本中复现故障。")
                repro = runtime.run_browser(
                    self.config,
                    (parent / "preview.html").read_text(encoding="utf8"),
                    prior,
                    fixture=False,
                    files=files,
                )
                if all(t["passed"] for t in repro):
                    self.emit(
                        "QA",
                        "clarify",
                        "未复现故障。请补充发生问题时的输入和操作顺序。",
                        "clarify",
                        details={"reproduction": repro},
                    )
                    return
                request["复现记录"] = repro
                self.emit(
                    "QA", "evidence", "已记录复现步骤和实际表现。", details={"reproduction": repro}
                )
                html = self.develop(roles, request, files)
            else:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    design = pool.submit(roles.design, request)
                    html = self.develop(roles, request, files)
                    prior = design.result().model_dump()["cases"]
            self.emit(
                "QA", "review", f"对照候选实现补充场景，已有 {len(prior)} 项独立测试。", "reviewing"
            )
            extra = roles.review(
                {"计划": plan, "实现": context(files), "已有场景": prior}
            ).model_dump()["cases"]
            suite = prior + extra
            if job["previous"] and route.intent in ("change", "bug"):
                # Sharing the output element does not make two business rules equivalent.
                superseded = set(plan.get("replaced_expectations", []))
                retained = [
                    c
                    for i, c in enumerate(job["previous"], 1)
                    if i not in superseded and not c.get("style")
                ]
                for case in retained:
                    if not any(
                        all(x[k] == case[k] for k in ("target", "expected", "width", "steps"))
                        for x in suite
                    ):
                        suite.append(case)
                if len(suite) > 16:
                    raise runtime.ExecutionError("本轮回归用例超过执行预算，已保留原版本。")
            suite = job["result"].get("suite") or suite
        if not fixture:
            self.draft(files, html)
        results = None
        while True:
            self.emit(
                "QA",
                "verify",
                f"执行 {len(suite)} 项{'回归' if self.repairs else '正式'}验收。",
                "testing",
                details={"suite": suite},
            )
            for attempt in range(2):
                try:
                    results = runtime.run_browser(
                        self.config,
                        html,
                        suite,
                        fixture=fixture and not self.config.hosted,
                        files=files,
                    )
                    break
                except runtime.ExecutionError:
                    if attempt:
                        raise
                    self.emit("QA", "environment", "验收环境启动异常，重建环境后重试。")
            failed = [e for e in results if not e["passed"]]
            same = bool(self.reports and self.reports[-1]["checks"] == results)
            self.reports.append(
                {"attempt": self.repairs, "checks": results, "manifest": manifest(files)}
            )
            self.emit(
                "QA",
                "report",
                f"通过 {len(results) - len(failed)} / {len(results)} 项。"
                + (
                    f"未通过「{failed[0]['title']}」，实际结果为 {failed[0]['actual'][:80]}。"
                    if failed
                    else ""
                ),
                details={"reports": self.reports},
            )
            if not failed:
                self.publish(files, html, parent)
                return
            if fixture or self.repairs >= 2 or same:
                reason = (
                    "相同场景重复失败，已提前停止。" if same else "验收未通过，已停止自动返修。"
                )
                self.emit(
                    "QA",
                    "blocked",
                    reason + " 原版本保持不变。",
                    "failed",
                    details={"error": reason},
                )
                return
            self.repairs += 1
            self.emit(
                "Engineer",
                "repair",
                f"按冻结的验收结果进行第 {self.repairs} / 2 次返修。",
                "repairing",
                repair=True,
            )
            html = self.develop(
                roles or Agents(self.config),
                {**request, "验收失败": failed, "相关用例": suite},
                files,
            )

    def develop(self, roles, request, files):
        self.emit(
            "Engineer", "implement", "读取工程规则及代码，更新页面、样式与数据模型。", "developing"
        )
        issue = ""
        for turn in range(3):
            candidate = roles.implement({**request, "当前源码": context(files), "自检诊断": issue})
            files["src/App.tsx"] = candidate.tsx
            files["src/styles.css"] = candidate.css
            files["model.json"] = candidate.records.model_dump_json(indent=2)
            self.emit(
                "Engineer",
                "compile",
                f"第 {turn + 1} 轮自检 · 类型检查、生产构建、Python 读写。",
                "checking",
                details={"files": [*SOURCES, "model.json"]},
            )
            try:
                html = runtime.build_remote(self.config, files)
            except runtime.BuildError as e:
                issue = str(e)
                if turn == 2:
                    raise
                self.emit(
                    "Engineer", "self_fix", "工程检查发现问题，按编译诊断自修，不占用 QA 返修次数。"
                )
                continue
            self.emit("Engineer", "checks", "工程检查已通过，封存本轮候选。")
            return html
        raise runtime.BuildError("Self-check exhausted")
