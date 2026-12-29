"""Select project-local evidence for each role. Never truncate the acceptance contract."""

import json

from .. import toolkit
from ..workspace import CATALOG, summary
from . import design, turns


# Keep a small index. Source is always the checked-out Git tree, not a chat summary.
def recent_versions(db, project_id, number):
    from sqlalchemy import select

    from ..db import Run, Version

    if not number:
        return []
    rows = db.execute(
        select(
            Version.number,
            Version.commit,
            Run.text,
            Run.mode,
            Run.scope["restore"].as_integer(),
            Run.result["plan"]["goal"].as_string(),
        )
        .join(Run, Run.id == Version.run_id)
        .where(
            Version.project_id == project_id, Run.project_id == project_id, Version.number <= number
        )
        .order_by(Version.number.desc())
        .limit(3)
    )
    out = []
    for n, commit, text, mode, restored, goal in rows:
        out.append(dict(version=n, commit=commit[:12], goal=(goal or text)[:240], mode=mode))
        if restored:
            out[-1]["restoredFrom"] = restored
            break  # Do not revive superseded requirements across a restore.
    return out


def planning(original, scope, job):
    meta = json.loads(original["project.json"])
    return {
        "用户": job["text"],
        "历史要求": scope.get("prior"),
        "已有计划": scope.get("previous_plan"),
        "偏好": scope.get("preferences"),
        "定位": scope.get("selection"),
        "已安装模块": meta["modules"],
        "现有设计": meta.get("design"),
        "已交付版本摘要": job.get("recent", []),
        "已有项目": bool(job.get("base")),
    }


def routing(ctx):
    return {
        k: ctx[k]
        for k in ("用户", "历史要求", "已有项目", "已安装模块", "定位")
        if ctx.get(k) is not None
    }


def tool_results(previous, budget=13500):
    # Bound cumulative read/search output, while preserving errors and the latest explicit read.
    out = []
    returned = set()
    for item in reversed(previous):
        row = dict(item)
        if row.get("tool") in {"read", "search", "diff", "guide"} and "result" in row:
            result = row["result"]
            key = (row["tool"], row.get("path"), str(result), row.get("query"))
            if key in returned:
                continue
            returned.add(key)
            size = len(str(result))
            if size > budget:
                row["result"] = "已省略较早的长结果。需要时按路径和行号重新读取。"
            else:
                budget -= size
        out.append(row)
    return out[::-1]


def prepare(request, files, old, previous, standalone):
    """Assemble one Engineer turn with a current, bounded source window plus on-demand tools."""
    direction = request.get("实施建议") or {}
    memory = request.get("_turn") or {}
    presented = memory.get("presented", {})
    versions = turns.revisions(files)
    delta = {k for k in versions.keys() | presented.keys() if versions.get(k) != presented.get(k)}
    failed = request.get("当前失败证据") or []
    selected = request.get("定位") or {}
    mode = (
        "repair"
        if failed or request.get("修复") or request.get("反馈") or request.get("工具错误")
        else ("edit" if request.get("已有项目") or selected else "create")
    )
    # A scoped edit or UI build has no reason to eagerly read every service and migration.
    proof = (request.get("计划") or {}).get("requirements") or []
    display_only = mode == "edit" and proof and all(i.get("proof") == "visible" for i in proof)
    frontend_only = mode != "repair" and (
        bool(selected) or display_only or direction.get("delivery") == "ui"
    )
    task = {
        k: v
        for k, v in request.items()
        if k
        not in {
            "工程文件",
            "页面",
            "API",
            "当前源码",
            "项目规则",
            "关联代码",
            "模块",
            "已有计划",
            "现有设计",
            "可参考的已实现模块",
            "约定",
            "原文片段",
            "_turn",
        }
        and v is not None
    }
    plan = task.get("计划")
    if plan:
        task["计划"] = {k: v for k, v in plan.items() if k != "design"}
    if frontend_only:
        task.pop("当前接口", None)
    changes = [
        k
        for k in sorted(files.keys() | old.keys())
        if old.get(k) != files.get(k) and not k.endswith((".lock", "-lock.json"))
    ]
    dialogue = {
        "上下文模式": mode,
        "任务": task,
        "项目规则": files["AGENTS.md"],
        "设计规范": design.reference(files),
        "已安装模块": json.loads(files["project.json"])["modules"],
        "可用工具": sorted(toolkit.register("Engineer", standalone)),
        "可核查的命令": toolkit.CHECKS,
        "目录及版本": summary(files),
        "已完成修改": changes,
        "上一次工具结果": tool_results(list(turns.current_results(previous, files))),
    }
    if presented:
        dialogue["最近几轮"] = memory["recent"]
        clips = turns.recall(memory, files, versions, dialogue["上一次工具结果"])
        if clips:
            dialogue["此前读取的有效片段"] = clips
        dialogue["本轮文件变动"] = sorted(delta)
        dialogue["当前源码自检已通过"] = bool(memory.get("checked"))
        dialogue["操作提示"] = turns.hint(memory)
    if mode == "create" and not presented:
        dialogue["只读范例"] = {
            **toolkit.GUIDES,
            **({} if standalone else {k: v[0] for k, v in CATALOG.items()}),
        }
    path = selected.get("file", "")
    if path.startswith("src/"):
        path = "frontend/" + path
    source = {}
    # Explicitly read files are already present in tool output.
    read = {
        o["path"]
        for o in dialogue["上一次工具结果"]
        if o.get("tool") == "read"
        and o.get("result")
        and not str(o["result"]).startswith(("已省略", "已被后续"))
    }

    def add(name, limit, offset=0):
        if (
            name in delta
            and name in files
            and name not in source
            and name not in read
            and files[name]
        ):
            source[name] = files[name][offset : offset + limit]

    if path and path in files and path.startswith("frontend/src/"):
        start = max(0, int(selected.get("line", 0)) - 18)
        lines = files[path].splitlines(keepends=True)
        add(path, 3300, sum(map(len, lines[:start])))
    else:
        add("frontend/src/App.tsx", 3600)
    add("frontend/src/styles.css", 1600 if frontend_only else 850)
    if mode == "create":
        add("frontend/package.json", 1500)
    if not frontend_only:
        add("backend/app/api.py", 2900)
        add("backend/app/models.py", 2100)
        add("frontend/src/http.ts", 1500)
        add(
            "frontend/src/service.generated.ts",
            2600,
            max(0, len(files.get("frontend/src/service.generated.ts", "")) - 2600),
        )
        dialogue["已有迁移摘要"] = {
            k: "\n".join(
                s[:150]
                for s in val.splitlines()
                if s.strip().startswith(("revision", "down_revision"))
            )[:380]
            for k, val in files.items()
            if k.startswith("backend/migrations/versions/") and k.endswith(".py")
        }
    if mode != "create" or changes:
        query = [failed, task.get("反馈"), task.get("当前阶段"), task.get("用户")]
        extra = {
            k: v
            for k, v in files.items()
            if (not frontend_only or k.startswith("frontend/"))
            and (k in delta or mode == "repair")
            and k not in read
            and (k not in source or len(v) > len(source[k]))
        }
        dialogue["相关片段"] = toolkit.retrieve(extra, query, "Engineer", cap=3200)
    dialogue["当前源码节选"] = source
    return dialogue
