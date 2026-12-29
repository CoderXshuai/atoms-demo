"""Role-specific structured tool calls. No command text, credentials or host paths."""

import ast
import difflib
import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from . import toolkit
from .agents import Intent
from .runtime import BuildError
from .workspace import CATALOG, allowed, hash_of, recipe, signature, summary, validate

TEST_ENVIRONMENT = (
    "平台先迁移 PostgreSQL，再给 pytest 单独的已迁移数据库副本。直接 from app.main import app，使用 with TestClient(app) as client。"
    "通过 app.db.Session.begin() 清理测试数据或验证落库。复用现成的 transaction，不要另建 SQLite、覆盖数据库连接、手工建表或替换数据库依赖。"
    "每个用例独立安排数据，不假设前一用例留下空表。Alembic 的 revision 值最多 32 个字符，文件名可更长。"
    "Vitest 默认使用 Node，没有 window 或 document。纯逻辑测试使用默认环境。声明类型或修改应用不能提供 DOM。"
    "含 Hook 的组件禁止当作普通函数调用。静态结构测试使用 react-dom/server 的 renderToStaticMarkup。"
    "交互测试需要 DOM 时先检查前端依赖，缺少 jsdom 就用 npm 工具添加，"
    "并在相应测试文件首行写 // @vitest-environment jsdom。"
    "工程自检优先覆盖接口和纯逻辑，浏览器端到端交给 QA。使用 jest-dom 断言需要安装 @testing-library/jest-dom 并导入 @testing-library/jest-dom/vitest。"
    "引入测试库须先用 npm 补齐所有直接依赖。用 Testing Library 时显式 afterEach(cleanup)，避免用例间残留 DOM。"
    "平台会为模板的 Vitest 3.2.6 解析匹配的 @testing-library/jest-dom@6.9.1。npm 每次只填一个包名，禁止填目录或多个包。"
    "getByTestId 默认读取 data-testid；项目使用 data-test 时请用 configure({testIdAttribute:'data-test'})。"
    "结果和列表可能显示同一值，按目标容器分别验证。vi.mock 引用的共享变量用 vi.hoisted 初始化。"
    "表单的 min、required 等浏览器原生校验可能阻止 onSubmit。要求页面内错误反馈时，用 noValidate 配合完整的客户端和服务端校验。"
    "异步提交时检查按钮禁用、过期响应覆盖、错误后重试和连续输入。组件测试须提供真实格式的 mock 响应，等待前一操作完成再测下一步。"
    "frontend/vite.config.mjs、依赖清单与锁文件等工程配置不可直接修改。"
    "保留原有断言，不得跳过测试或用空实现替代浏览器行为。"
)


class Tool(BaseModel):
    tool: Literal[
        "guide",
        "read",
        "search",
        "diff",
        "reference",
        "write",
        "patch",
        "delete",
        "npm",
        "pip",
        "check",
        "command",
        "finish",
    ]
    path: str
    find: str
    value: str


class Batch(BaseModel):
    progress: str = Field(max_length=450)
    actions: list[Tool] = Field(min_length=1, max_length=16)


class Advice(BaseModel):
    answer: str = Field(max_length=2200)


class Observations(BaseModel):
    paths: list[Literal["setup", "products", "orders", "sales"]] = Field(min_length=1, max_length=4)
    focus: str = Field(max_length=400)


class Direction(BaseModel):
    strategy: Literal["console", "collection", "custom"]
    domain: Literal["product_orders", "simple_list", "other"]
    delivery: Literal["ui", "api", "persistent"]
    needs_exclusive_write: bool
    record_fields: list[str] = Field(max_length=24)
    reason: str = Field(max_length=220)
    modules: list[str] = Field(max_length=6)
    title: str = Field(max_length=50)
    accent: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    extra_changes: list[str] = Field(max_length=10)


class Fragment(BaseModel):
    text: str = Field(min_length=1, max_length=800)
    kind: Literal["create", "change", "bug", "question", "clarify", "unsupported"]
    relation: Literal["current", "new", "uncertain"]


class Routing(Intent):
    parts: list[Fragment] = Field(min_length=1, max_length=12)


def context(files):
    return {
        "工程文件": list(files),
        "项目规则": files["AGENTS.md"],
        "已安装模块": json.loads(files["project.json"])["modules"],
        "页面": files["frontend/src/App.tsx"][:5400],
        "API": files["backend/app/api.py"][:2700],
    }


def route(roles, request):
    decision = roles.ask(
        Routing,
        "Router 只识别用户意图。支持 React、FastAPI、PostgreSQL、多角色与自定义业务。涉及外部真实支付或服务密钥选 clarify。"
        "parts 按原文逐项摘录本轮明确要求，逐项标注意图及与历史任务关系，不拆解业务、不作授权。多项含写入时仅在确实有修改要求时选 change 或 create。scope 中文简述。",
        request,
    ).model_dump()
    # Router annotations cannot change the original prompt or authorize a new task.
    decision["parts"] = [p for p in decision.get("parts", []) if p["text"] in request["用户"]]
    return decision


def from_scratch(text):
    return bool(
        re.search(
            r"从零|从头|从\s*0\s*开始|不(?:套用|使用|要|用|套)(?:任何|通用|内置|业务|现有|预设|代码|项目|的|\s)*模板"
            r"|\b(?:from\s+scratch|without\s+(?:any\s+|a\s+)?templates?)\b",
            text,
            re.I,
        )
    )


def choose_project(direction, text):
    """Only opt in to a recipe when its data contract fits the primary task."""
    use = direction["strategy"]
    if from_scratch(text):
        use = "custom"
    elif use == "collection" and not (
        direction["domain"] == "simple_list"
        and direction["delivery"] == "persistent"
        and not direction["needs_exclusive_write"]
        and "title" in direction["record_fields"]
        and set(direction["record_fields"]) <= {"title", "done", "notes"}
        and not direction["extra_changes"]
    ):
        use = "custom"
    elif use == "console" and not (
        direction["domain"] == "product_orders"
        and direction["delivery"] == "persistent"
        and not direction["extra_changes"]
    ):
        use = "custom"
    return {**direction, "strategy": use}


def direct(roles, request):
    choice = roles.ask(
        Direction,
        "你是全栈 ER。默认 strategy=custom，从空白业务工程编写，只有完整匹配的业务才选择模板。"
        "delivery=ui 仅前端，api 需要服务端，persistent 需要跨刷新保存。"
        "domain=simple_list 仅适合一张清单，只有标题 title、完成布尔值 done、备注 notes，"
        "且没有额外数据关系、校验规则、金额、计算或工作流。仅此时可选 collection。"
        "domain=product_orders 仅限以商品、库存、客户下单和销售为主的管理系统，匹配时可用 console。"
        "console 已包括首位管理员、买家、SKU、上下架、编辑、库存、并发下单、多件结算、取消、权限、幂等、销售汇总和移动端。"
        "其余全部为 other 和 custom。需要持久化绝不是选择 collection 的理由。"
        "record_fields 列真实存储字段，清单可映射为 title/done/notes，不得将其他字段塞入 notes。"
        "needs_exclusive_write 仅在业务要求并发争用时只能有一笔成功时为真。"
        "modules 列业务模块。extra_changes 列出复用后缺失的字段、规则、操作或定制交互，非空必须选 custom。"
        "逐条核对原话，不按名称或单个关键词套模板。无匹配项时从空白工程开发，不可缩减需求。"
        "reason 用中文简述适配原因，title 为项目名，accent 为十六进制颜色。",
        request,
    )
    return choose_project(choice.model_dump(), request["用户"])


def independent(roles, request, commerce, review=False):
    if commerce:
        obs = roles.ask(
            Observations,
            "作为 QA，"
            + ("根据实际变更补充边界验收。" if review else "独立推导权限和未登录时的测试范围。")
            + "选择必须验证的实际 HTTP 接口，setup 为公开初始化状态，products、orders、sales 均要求身份。禁止依靠实现更改预期。",
            request,
        )
        return [
            dict(
                title="匿名访问 /api/" + p,
                kind="http",
                request={"path": p},
                expected="200" if p == "setup" else "401",
                focus=obs.focus,
            )
            for p in obs.paths
        ]
    tests = roles.review(request) if review else roles.design(request)
    return [{**t.model_dump(), "contains": True} for t in tests.cases]


def read_excerpt(source, find):
    """Keep line reads compatible, or anchor the excerpt at an exact source fragment."""
    needle = (find or "").strip()
    if not needle or re.fullmatch(r"[+-]?\d{1,9}", needle):
        start = max(0, int(needle or 1) - 1)
        return "\n".join(source.splitlines()[start : start + 180])[:9000]
    position = source.find(needle)
    if position < 0:
        raise ValueError(
            "文件中未找到这段原文。用 search 查找较短的关键词，或用 read 指定起始行号。"
        )
    line = source.count("\n", 0, position) + 1
    return f"匹配第 {line} 行\n" + source[max(0, position - 2300) : position + 6600]


def feedback(files, tool, old, windows):
    name = tool.path
    toolkit.allow("ER", tool.tool)
    if tool.tool == "guide":
        return toolkit.guide(name)
    if tool.tool == "reference":
        if name not in CATALOG:
            raise ValueError("Unknown reference")
        recipe(files, name)
        return "已应用 " + name + "，当前模块：" + files["project.json"]
    if tool.tool == "search":
        return [
            f"{k}:{i + 1} {line[:130]}"
            for k, v in files.items()
            if not k.endswith((".lock", "-lock.json"))
            for i, line in enumerate(v.splitlines())
            if tool.find and tool.find in line
        ][:30]
    if not allowed(name):
        raise ValueError("Invalid project path")
    source = files.get(name, "")
    if tool.tool == "read":
        return read_excerpt(source, tool.find)
    if tool.tool == "diff":
        return "\n".join(difflib.unified_diff(old.get(name, "").splitlines(), source.splitlines()))[
            :4000
        ]
    if not allowed(name, True) or name in (
        "backend/app/db.py",
        "backend/app/main.py",
        "backend/tests/test_boot.py",
        "frontend/src/http.ts",
    ):
        raise ValueError("Read-only template file")
    if name.startswith("backend/migrations/") and name in old:
        raise ValueError("Add a new migration")
    if tool.tool == "delete":
        if name not in files:
            raise ValueError("File not found")
        del files[name]
        return "removed"
    if tool.tool == "patch":
        if not tool.find or source.count(tool.find) != 1:
            raise ValueError("Patch requires a unique old text")
        new = source.replace(tool.find, tool.value, 1)
    else:
        new = tool.value
    if name.startswith("backend/migrations/") and (
        risk := re.search(
            r"(?i)\b(drop_|truncate|delete\s+from|drop\s+table|alter_column)",
            new.partition("def downgrade")[0],
        )
    ):
        line = 1 + new.count("\n", 0, risk.start())
        raise ValueError(
            f"Potential data loss at line {line}: {risk[0]}. Only additive migrations are automatic."
        )
    validate({**files, name: new})
    files[name] = new
    return "revision " + hash_of(new)[:12]


def missing_dom_dependency(files):
    package = json.loads(files.get("frontend/package.json", "{}"))
    installed = set(package.get("dependencies", {})) | set(package.get("devDependencies", {}))
    for name, text in files.items():
        if name.startswith("frontend/src/") and name.endswith(
            (".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx")
        ):
            directive = re.search(
                r"(?m)^[ \t]*(?://|/\*\*?|\*)[ \t]*@vitest-environment[ \t]+(jsdom|happy-dom)(?=\s|$)",
                text,
            )
            # npm installs a package, not its subpath (e.g. jest-dom/vitest).
            required = set(
                re.findall(
                    r"""(?m)^[ \t]*import[ \t]+(?:[^'";\n]+[ \t]+from[ \t]+)?['"](@testing-library/[a-z0-9-]+)(?:/[^'"\n]*)?['"]""",
                    text,
                )
            )
            if directive:
                required.add(directive[1])
            if missing := required - installed:
                return name, sorted(missing)
    return None


def errors_for(request, previous):
    errors = [str(request.get("反馈", ""))]
    errors.extend(
        str(o.get("error", ""))
        for o in [*request.get("工具错误", []), *previous]
        if isinstance(o, dict)
    )
    return "\n".join(errors)


def frontend_hint(files, request, previous):
    """Include the affected test around the assertion, even when resuming a checkpoint."""
    logs = errors_for(request, previous)
    clips = {}
    for match in re.finditer(
        r"(?<![\w/])(src/[\w./-]+\.(?:tsx?|jsx?))(?::|\()(\d+)|(?<![\w/])(src/[\w./-]+\.(?:test|spec)\.tsx?)",
        logs,
    ):
        path = "frontend/" + (match[1] or match[3])
        if path not in files:
            continue
        start = max(0, int(match[2] or 1) - 26)
        if path not in clips or match[2]:
            clips[path] = "\n".join(files[path].splitlines()[start : start + 85])[:3600]
        if len(clips) >= 3:
            break
    return {"失败位置附近的源码": clips} if clips else {}


def backend_hint(files, request, previous):
    """Show ER the actual failing test setup, never the host environment."""
    logs = errors_for(request, previous)
    if not re.search(r"sqlite|no such table|tests/test_[\w]+\.py|alembic_version", logs, re.I):
        return {}
    tests = {}
    for path, text in files.items():
        if (
            path.startswith("backend/tests/")
            and path.endswith(".py")
            and (path[8:] in logs or "sqlite" in text.lower() or path.endswith("/conftest.py"))
        ):
            tests[path] = text[:3500]
            if len(tests) == 3:
                break
    return {
        "已迁移的测试数据库": "pytest 已接入隔离 PostgreSQL。用 TestClient(app) 和 app.db.Session 访问同一副本。修复测试连接，保留全部业务断言，禁止跳过。"
        + (
            "SQLite 内存连接之间不共享表，请移除测试中的 SQLite 工厂和覆盖，直接复用模板。"
            if "sqlite" in logs.lower()
            else ""
        ),
        "当前测试文件": tests,
    }


def long_revision(files, old):
    for path, text in files.items():
        if (
            path in old
            or not path.startswith("backend/migrations/versions/")
            or not path.endswith(".py")
        ):
            continue
        try:
            statements = ast.parse(text).body
        except SyntaxError:
            continue  # Keep the compiler's precise syntax diagnostic.
        for node in statements:
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(x, ast.Name) and x.id == "revision" for x in targets):
                value = node.value
                if (
                    isinstance(value, ast.Constant)
                    and isinstance(value.value, str)
                    and len(value.value) > 32
                ):
                    return path
    return None


def leaked_assertion(files, old, goal):
    """Do not let an automated repair paste the verifier's notation into the UI."""
    syntax = re.compile(r"""\b(?:ROWS|TABLE|MIN_ROWS):\s*(?=\[|\$|\d|['"`])""")
    if syntax.search(str(goal)):
        return None
    return next(
        (
            path
            for path, text in files.items()
            if path.startswith("frontend/src/")
            and path.endswith((".tsx", ".jsx"))
            and not path.endswith((".test.tsx", ".spec.tsx", ".test.jsx", ".spec.jsx"))
            and syntax.search(text)
            and not syntax.search(old.get(path, ""))
        ),
        None,
    )


def edit(roles, request, files, old, previous, check):
    direction = request.get("实施建议") or {}
    standalone = (
        direction.get("strategy") == "custom" and not json.loads(old["project.json"])["modules"]
    )
    guide = (
        (
            "本项目使用空白业务底座。不要调用 reference。请按需求直接编写项目，无需寻找相似示例。"
            "已有前后端入口和数据库连接。保持 frontend/src/http.ts 只读，api('items',body,'POST') 自动添加 /api/，返回 JSON。"
            "在 backend/app/api.py 定义 router=APIRouter() 并挂载业务端点，主入口已自动添加 /api 前缀。"
            "需要持久化时请自行定义真实业务字段、约束、索引，写入 models.py 和对应的 Alembic 迁移。首次迁移 down_revision=None。"
            "数据库模型与迁移必须逐项吻合，时间和计算由服务端验证，互斥写入用事务保障。保持前后端字段一致。"
            "有复杂需求可分两批，先写后端和迁移，再实现可交互 UI。按验收标准和 controls 保留字面预期。列表的 data-test 应放在包含各行的容器上，避免仅标在标题上。移动端检查表格溢出。"
        )
        if standalone
        else (
            "优先沿用现有模块。已挂载的 collection 使用 GET/POST entries、PUT/DELETE entries/{id}，字段 title/done/notes。"
            "使用 console 时保留其控件名称和行为。已有参考未覆盖的功能必须自行实现。"
        )
    )
    dialogue = {
        "任务": request,
        **backend_hint(files, request, previous),
        **frontend_hint(files, request, previous),
        "只读接口签名": files.get("frontend/src/service.generated.ts", "")[-3000:],
        "可用工具": sorted(toolkit.register("ER", standalone)),
        "只读范例": {**toolkit.GUIDES, **{k: v[0] for k, v in CATALOG.items()}},
        "可核查的命令": toolkit.CHECKS,
        "前端依赖": files.get("frontend/package.json", ""),
        "已有迁移摘要": {
            k: "\n".join(
                s[:150]
                for s in val.splitlines()
                if s.strip().startswith(("revision", "down_revision"))
            )[:380]
            for k, val in files.items()
            if k.startswith("backend/migrations/versions/")
        },
        "目录及版本": summary(files),
        "参考库": {} if standalone else {k: v[0] for k, v in CATALOG.items()},
        "模型": files.get("backend/app/models.py", "")[:3000],
        "子路由": {
            k: v[:2200]
            for k, v in list(files.items())
            if standalone
            and k.startswith("backend/app/")
            and k.endswith(".py")
            and k
            not in (
                "backend/app/api.py",
                "backend/app/main.py",
                "backend/app/db.py",
                "backend/app/models.py",
            )
            and v
            and len(files) < 40
        },
        "上一次工具结果": previous,
        "已完成修改": [
            k
            for k, v in files.items()
            if old.get(k) != v and not k.endswith((".lock", "-lock.json"))
        ],
        "服务端路由": files["backend/app/api.py"][:4300],
        "已装入的记录接口": files.get("backend/app/collection.py", "")[:2300],
        "已有样式": files["frontend/src/styles.css"][:1300],
        "上轮工具错误": request.get("工具错误", []),
        "当前页面": files["frontend/src/App.tsx"][:3500],
        "接口": files["frontend/src/http.ts"],
        "项目规则": files["AGENTS.md"],
    }
    result = roles.ask(
        Batch,
        "当前阶段有值时，只实施该阶段目标，依赖上一阶段工作副本。每一阶段都有独立编译测试，保持默认入口可运行。阶段任务完成就 finish，切勿提前包办后续阶段。最后一段完整联调，返修覆盖全部功能。优先使用当前源码，旧快照仅供参考。"
        "完成前逐项检查本阶段原文和可观察结果。保留明确的名称、单位、精度、上下界、禁止行为和修改范围。"
        "检查从实际用户入口到产生结果的完整路径，覆盖错误状态和恢复，不可用常量答案、占位控件或演示数据代替逻辑。"
        "不要假定存在初始账号、用户未提供的密钥或环境变量。需要权限时由服务端校验。"
        "返修时查清实际结果与预期的差异，修复共性逻辑，不按用例输入分支，保留已通过的行为。"
        "ROWS、TABLE、MIN_ROWS 和 NONEMPTY 是验收指令，绝不可作为界面文案或隐藏内容。记录应分行显示，每个字段独立且带约定单位，不得删除精度、单位或强行预填输入框。"
        "为 JSON 路由声明具体的 Pydantic 响应模型，保证 OpenAPI 字段完整。"
        "工程自检按 OpenAPI 自动生成只读 frontend/src/service.generated.ts 和 openapi.json，禁止自行写入。"
        "后续阶段若已有生成客户端优先导入 request('POST items',{},body)，GET 无请求体传 undefined。"
        "作为唯一写代码的 ER。按模块使用工具，能一次完成就同批 write 多个文件并以 finish 结束。progress 写实际工程动作。"
        "参数 path 是相对路径，find 指定 patch 唯一原文、search 关键词或 read 起始行号或原文片段，value 为原始源代码或替换内容，未使用的参数填空字符串。"
        "guide 只读查看范例，path 为范例名或范例名/相对路径。从头开发时可借鉴片段，不能安装业务模块。"
        "command 的 path 只允许可核查的命令标识，运行包含该项的完整检查。多处 patch 可与 write 按顺序混排，冲突时本批次一起回滚。"
        "迁移仅允许新增表、带默认值的新列、兼容的索引。不准修改旧字段、清理已有数据或移除约束。看过的迁移修订号不必反复读取。"
        "read/search/diff 查看上下文，write 覆盖，patch 局部修改，delete 删除，reference 的 path 为模块名，npm 或 pip 的 path 是包名。"
        "一次 check 或 command 已实际运行全部工程检查，不要按子命令重复检查相同源码。功能完成后直接 finish，平台会在提交前独立构建。禁止更改测试目标。"
        "frontend/index.html、工程配置、frontend/src/http.ts、frontend/src/http.test.ts、backend/app/db.py、backend/app/main.py、backend/tests/test_boot.py、AGENTS.md、原有迁移与锁文件只读，禁止写入。"
        "要设置页面标题请在 React 应用设置 document.title。只读模板文件不能用 write、patch 或 delete 修改。"
        "端到端和验收脚本由 QA 独立负责，禁止写 frontend/tests、配置、README.md 和浏览器脚本。工程自测仅在 backend/tests/*.py、frontend/src/*.test.ts 或 *.test.tsx 中编写。"
        "已经给出的文件内容不需要再次读取。不要反复读相同文件。用 write/patch 落地未完成代码，无法修改只读文件时在自己的组件中适配。"
        "前端 React19，frontend/src/App.tsx 默认导出 App，styles.css，lucide-react，本地 state，严格 TS。遵守计划的 data-test 与可见文案，测试交互用真实按钮。"
        "业务数据用 ./http 的 api，禁止 localStorage 和外网。后端 backend/app/api.py 的 router 前缀已为 /api，SQLAlchemy Base 与 transaction 从 .db 导入。"
        "所有业务路由使用有名称的子路径（如 /items）。/api/ 仅为前缀，不能把 GET 或 POST 直接定义在 /api/ 根路径，前端与测试保持相同路径。"
        "接口用 Depends(transaction,scope='function') 在发送响应前提交，不能在客户端成功后才提交事务。新表在 backend/app/models.py 注册并在 backend/migrations/versions 下增加 Alembic 脚本。禁止直接执行 shell。"
        + TEST_ENVIRONMENT
        + guide,
        dialogue,
    )
    observations = []
    # check and command both invoke the full build. Reuse only the last successful
    # ER check on identical source. Sealing and the independent QA still run afresh.
    checked = next((o.get("checked") for o in reversed(previous or []) if o.get("checked")), None)
    ready = False
    failed = False
    # Apply in order. A build is a deliberate checkpoint, never discard diagnostics.
    rollback = files.copy() if sum(t.tool == "patch" for t in result.actions) > 1 else None
    for tool in result.actions:
        try:
            toolkit.allow("ER", tool.tool, standalone)
            if hasattr(roles, "usage"):
                roles.usage["tools"] = roles.usage.get("tools", 0) + 1
            if (
                not failed
                and request.get("修复")
                and tool.tool in ("finish", "check", "command")
                and (path := leaked_assertion(files, old, request.get("用户", "")))
            ):
                observations.append(
                    dict(
                        tool=tool.tool,
                        path=path,
                        error="页面含验收指令。移除测试表达式，直接展示真实字段、数值和单位。",
                    )
                )
                failed = True
            if (
                not failed
                and tool.tool in ("finish", "check", "command")
                and (path := long_revision(files, old))
            ):
                observations.append(
                    dict(
                        tool=tool.tool,
                        path=path,
                        error="Alembic revision 超过 32 个字符。缩短新迁移的标识并同步引用该值的 down_revision，保留迁移内容。",
                    )
                )
                failed = True
            if (
                not failed
                and tool.tool in ("finish", "check", "command")
                and (missing := missing_dom_dependency(files))
            ):
                name, packages = missing
                reason = f"{name} 缺少依赖 {', '.join(packages)}。同一批对每个缺失的包调用一次 npm 工具，path 填包名，保留测试和断言。"
                observations.append(dict(tool=tool.tool, path=name, error=reason))
                failed = True
            if tool.tool == "finish":
                ready = not failed
                break
            if tool.tool in ("check", "command"):
                if tool.tool == "command" and tool.path not in toolkit.CHECKS:
                    raise ValueError("未知工程检查，禁止提供自定义 shell 文本")
                if failed:
                    break
                if rollback is not None:
                    rollback = files.copy()
                reused = checked == signature(files)
                if not reused:
                    check()
                    checked = signature(files)
                if rollback is not None:
                    rollback = files.copy()
                observations.append(
                    dict(
                        tool=tool.tool,
                        path=tool.path,
                        checked=checked,
                        reused=reused,
                        result=("源码未变，沿用上次结果。" if reused else "")
                        + "全量工程自检已通过，包括接口契约、前后端检查和挂载。阶段完成即可 finish。",
                    )
                )
                continue
            elif tool.tool in ("npm", "pip"):
                from .packages import add

                add(files, tool.tool, tool.path, roles.config)
                value = "Dependency and lock file updated"
            else:
                value = feedback(files, tool, old, observations)
            observations.append({"tool": tool.tool, "path": tool.path, "result": value})
        except (ValueError, KeyError, BuildError) as exc:
            if rollback is not None and tool.tool not in ("check", "command"):
                files.clear()
                files.update(rollback)
                return (
                    False,
                    "修改批次已回滚 · " + tool.path[:90] + " · " + str(exc)[:120],
                    [
                        dict(
                            tool=tool.tool,
                            path=tool.path,
                            error="本批次修改未生效。" + str(exc)[:1100],
                        )
                    ],
                )
            observations.append({"tool": tool.tool, "path": tool.path, "error": str(exc)[:1300]})
            failed = True
    if failed:
        bad = next(o for o in observations if "error" in o)
        return (
            False,
            "工具未完成，继续调整 " + bad["path"][:90] + " · " + bad["error"][:100],
            observations,
        )
    return ready, result.progress, observations
