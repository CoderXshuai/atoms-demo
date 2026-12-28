"""Role-specific structured tool calls. No command text, credentials or host paths."""

import difflib
import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from .agents import Intent
from .runtime import BuildError
from .workspace import CATALOG, allowed, hash_of, recipe, summary, validate


class Tool(BaseModel):
    tool: Literal[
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
    modules: list[str] = Field(max_length=6)
    title: str = Field(max_length=50)
    accent: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    extra_changes: list[str] = Field(max_length=10)


def context(files):
    return {
        "工程文件": list(files),
        "项目规则": files["AGENTS.md"],
        "已安装模块": json.loads(files["project.json"])["modules"],
        "页面": files["frontend/src/App.tsx"][:5400],
        "API": files["backend/app/api.py"][:2700],
    }


def route(roles, request):
    return roles.ask(
        Intent,
        "Router 只做意图识别，用中文简述。支持 React、FastAPI、PostgreSQL、多角色与自定义业务。涉及外部真实支付或服务密钥选 clarify。",
        request,
    ).model_dump()


def direct(roles, request):
    return roles.ask(
        Direction,
        "作为 ER，选择最接近需求的参考。console 是完整中文商品管理系统，含管理员/客户、库存、订单、销售、注册登录，"
        "支持 SKU、上下架、商品编辑、库存、并发下单、多件结算、取消、权限校验、幂等、移动端和有效销售额统计。"
        "给出项目 title 和十六进制 accent。extra_changes 只列用户明确要求且现有参考缺失的功能，若已满足则填空数组。"
        "collection 是自定义记录管理后端。其他页面选 custom，模块为你要实现的实际子任务。",
        request,
    ).model_dump()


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


def feedback(files, tool, old, windows):
    name = tool.path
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
        start = int(tool.find or 1) - 1
        return "\n".join(source.splitlines()[max(0, start) :][:180])[:9000]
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
    if name.startswith("backend/migrations/") and re.search(
        r"(?i)\b(drop_|truncate|delete\s+from|drop\s+table|alter_column)",
        new.partition("def downgrade")[0],
    ):
        raise ValueError("Potential data loss. Only additive migrations are automatic.")
    validate({**files, name: new})
    files[name] = new
    return "revision " + hash_of(new)[:12]


def edit(roles, request, files, old, previous, check):
    dialogue = {
        "任务": request,
        "目录及版本": summary(files),
        "参考库": {k: v[0] for k, v in CATALOG.items()},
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
        "作为唯一写代码的 ER。按模块使用工具，能一次完成就同批 write 多个文件并以 finish 结束。progress 写实际工程动作。"
        "参数 path 是相对路径，find 指定 patch 唯一原文或 search 关键词或 read 起始行，value 为原始源代码或替换内容，未使用的参数填空字符串。"
        "read/search/diff 查看上下文，write 覆盖，patch 局部修改，delete 删除，reference 的 path 为模块名，npm 或 pip 的 path 是包名。"
        "check 触发实际工程检查并返回结果，finish 后仍有最终编译自检。禁止更改测试目标。"
        "frontend/src/http.ts、backend/app/db.py、backend/app/main.py、backend/tests/test_boot.py、AGENTS.md、原有迁移与锁文件只读，禁止写入。"
        "已经给出的文件内容不需要再次读取。不要反复读相同文件。用 write/patch 落地未完成代码，无法修改只读文件时在自己的组件中适配。"
        "使用 collection 时，直接复用 app/collection.py 已经挂载的 CRUD，无需增加等价路由，不得改坏原接口。调用 api('entries') 不要再拼 /api/。"
        "优先复用已选的参考，只增量修改用户要求的地方。console 已实现注册、商品、并发库存、下单取消、销售，"
        "保留已有 data-test，不能根据计划重命名现有控件，补充缺失功能即可。"
        "如果已满足只需定制 frontend/src/project.json 的 title 和 accent，再 finish。其他应用写出完整真实功能与精致响应式样式。"
        "前端 React19，frontend/src/App.tsx 默认导出 App，styles.css，lucide-react，本地 state，严格 TS。遵守计划的 data-test 与可见文案，测试交互用真实按钮。"
        "业务数据用 ./http 的 api，禁止 localStorage 和外网。后端 backend/app/api.py 的 router 前缀已为 /api，SQLAlchemy Base 与 transaction 从 .db 导入。"
        "接口用 Depends(transaction,scope='function') 在发送响应前提交，不能在客户端成功后才提交事务。新表在 backend/app/models.py 注册并在 backend/migrations/versions 下增加 Alembic 脚本。禁止直接执行 shell。"
        "若用 collection，GET/POST /api/entries、PUT/DELETE /api/entries/{id}，写入 {title:string,done:boolean,notes:string}，返回含 id。",
        dialogue,
    )
    observations = []
    ready = False
    failed = False
    for tool in result.actions:
        try:
            if tool.tool == "finish":
                ready = not failed
                break
            if tool.tool == "check":
                if failed:
                    break
                check()
                value = "工程自检已通过"
            elif tool.tool in ("npm", "pip"):
                from .packages import add

                add(files, tool.tool, tool.path, roles.config)
                value = "Dependency and lock file updated"
            else:
                value = feedback(files, tool, old, observations)
            observations.append({"tool": tool.tool, "path": tool.path, "result": value})
        except (ValueError, KeyError, BuildError) as exc:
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
