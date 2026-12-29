"""Capabilities for the model-facing tool adapter. No ambient shell or host paths."""

import re

from .workspace import CATALOG, ROOT, allowed, read_tree

GUIDES = {
    "dashboard": "时间筛选、统计卡片和可访问的趋势图",
    "landing": "产品首页、功能区块和操作引导",
    "form": "表单校验、提交防重与失败提示",
    "pricing": "整数分计价、折扣与边界测试",
}
READ = {"read", "search", "diff", "guide"}
EDIT = {"write", "patch", "delete", "reference", "pip", "npm", "check", "command", "finish"}


def register(role, standalone=False):
    if role == "Engineer":
        return READ | (EDIT - ({"reference"} if standalone else set()))
    if role in ("Leader", "QA"):
        return READ.copy()
    return set()


def allow(role, tool, standalone=False):
    if tool not in register(role, standalone):
        raise ValueError("角色或当前项目未授权该工具，请直接实现所需业务。")


CHECKS = {
    "api-contract": "OpenAPI → TypeScript",
    "backend-tests": "pytest / Alembic / Ruff",
    "frontend-tests": "Vitest / ESLint / TypeScript / Vite",
    "mount": "浏览器挂载",
}


def guide(name):
    key, _, relative = name.partition("/")
    if key in CATALOG:
        samples = read_tree(ROOT / "references" / key)
        if not relative:
            return sorted(samples)
        if not allowed(relative) or relative not in samples:
            raise ValueError("Unknown reference path")
        return samples[relative][:6500]
    if name not in GUIDES:
        raise ValueError("Unknown guide")
    return (ROOT / "guides" / (name + ".md")).read_text(encoding="utf8")[:4000]


def retrieve(files, query, role, cap=5200):
    """Retrieve bounded lines, retaining file locations. Never consult another project."""
    allow(role, "search")
    words = set(
        re.findall(r"[a-zA-Z][a-zA-Z_0-9-]{2,}|[\u4e00-\u9fff]{2,}", str(query).lower()[:4200])
    )
    terms = {
        term
        for w in sorted(words)[:90]
        for term in ([w] if w.isascii() else [w[i : i + 2] for i in range(len(w) - 1)])
    }
    pattern = (
        re.compile("|".join(re.escape(t) for t in sorted(terms)[:150]), re.I) if terms else None
    )
    clips = []
    for path, source in files.items():
        if (
            not allowed(path)
            or not path.endswith((".tsx", ".ts", ".py", ".css"))
            or "generated." in path
        ):
            continue
        lines = source[:30000].splitlines()
        scores = [
            (len(set(pattern.findall(s[:400]))) if pattern else 0, i) for i, s in enumerate(lines)
        ]
        for score, i in sorted(scores, reverse=True)[:2]:
            if score:
                clips.append((score, path, i + 1, "\n".join(lines[max(i - 2, 0) : i + 4])[:760]))
    allow(role, "read")
    return "\n".join(
        f"{path}:{n}\n{snippet}" for _, path, n, snippet in sorted(clips, reverse=True)
    )[:cap]


def project_rules(current, message):
    """Retain only explicit, affirmative, project-scoped instructions from this operation."""
    from .workspace import validate

    entries = []
    for part in re.split(r"[。！？\n；]", message):
        part = part.strip()
        match = re.fullmatch(
            r"(?:请)?(?:(?:本项目|这个项目|当前项目)(?:中)?[，, ]*)?(?:以后|今后|从今以后|从现在起|始终|将以下内容加入项目规则|写入项目规则|项目规则)[：:，, ]*(.{3,320})",
            part,
        )
        if not match or re.search(
            r"(?:所有项目|其他项目|用户偏好|能否|是否|可以吗|吗$|[?？])", part
        ):
            continue
        rule = "- " + match.group(1).strip()
        if rule not in entries and rule not in current.splitlines():
            entries.append(rule)
    if not entries:
        return current
    updated = current.rstrip() + "\n\n## 本项目约定\n" + "\n".join(entries) + "\n"
    if len(updated) > 4600:
        raise ValueError("项目规则过长，请在设置中精简规则。")
    validate({"AGENTS.md": updated})
    return updated
