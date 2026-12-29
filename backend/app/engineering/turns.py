"""Private Engineer checkpoint. Store references to read windows, never source copies."""

import re

from .. import toolkit
from ..workspace import hash_of, signature


def revisions(files):
    return {name: hash_of(text)[:16] for name, text in files.items()}


def stamp(row, files, find):
    """Capture at execution time. A later patch in this batch may invalidate this read."""
    tool, path = row["tool"], row["path"]
    if tool not in toolkit.READ:
        return
    if tool in {"read", "diff"}:
        row["revision"] = hash_of(files.get(path, ""))[:16]
    if tool == "read":
        needle = find.strip()
        if not needle or re.fullmatch(r"[+-]?\d{1,9}", needle):
            row["line"] = max(1, int(needle or 1))
        else:
            text = files.get(path, "")
            row["line"] = text.count("\n", 0, text.find(needle)) + 1
    if tool == "search":
        row["query"] = find[:120]
        row["revision"] = signature(files)[:16]


def current_results(rows, files):
    live = revisions(files)
    tree = signature(files)[:16]
    for row in rows:
        path, tool = row.get("path"), row.get("tool")
        if "revision" in row:
            now = tree if tool == "search" else live.get(path)
            if row["revision"] != now:
                yield {"tool": tool, "path": path, "result": "已被后续修改替代。"}
                continue
        yield row


def recall(memory, files, versions, latest):
    """Rehydrate small relevant windows for otherwise stateless model calls."""
    budget = min(2100, 13500 - sum(len(str(row.get("result", ""))) for row in latest))
    known = {r.get("path") for r in latest if r.get("tool") == "read"}
    clips = []
    for path, revision, line in reversed(memory.get("windows", [])):
        if budget <= 0:
            break
        if path in known or versions.get(path) != revision:
            continue
        lines = files[path].splitlines()
        text = "\n".join(lines[line - 1 : line + 23])[: min(1050, budget)]
        if text:
            clips.append(dict(path=path, line=line, text=text))
            known.add(path)
            budget -= len(text)
        if len(clips) == 2:
            break
    return clips


def record(prior, before, files, observations):
    """Count novel results, not call order, progress prose, or requested command names."""
    after = revisions(files)
    tree = signature(files)
    changed = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    checked = prior.get("checked")
    seen = list(prior.get("seen", []))
    windows = [w for w in prior.get("windows", []) if after.get(w[0]) == w[1]]
    fresh = False
    repeated = 0
    errors = False
    for row in observations:
        tool, path = row["tool"], row["path"]
        if row.get("error"):
            errors = True
            key = signature([tool, path, row["error"]])
        elif tool in toolkit.READ:
            if tool == "read" and row.get("line") and row["revision"] == after.get(path):
                window = [path, row["revision"], row["line"]]
                if window in windows:
                    windows.remove(window)
                windows.append(window)
            # Equal windows (including default read and line 1) are the same evidence.
            key = signature(
                [
                    tool,
                    "" if tool == "search" else path,
                    row.get("revision"),
                    row.get("result"),
                    row.get("query") if not row.get("result") else None,
                ]
            )
        elif row.get("checked"):
            checked = row["checked"]
            fresh |= not row.get("reused")
            continue
        else:
            continue
        if key in seen:
            repeated += 1
        else:
            fresh = True
            seen.append(key)

    if checked != tree or errors:
        checked = None
    baseline = prior.get("baseline", before)
    implemented = any(
        path.startswith(("frontend/src/", "backend/"))
        and not path.endswith(("service.generated.ts", "openapi.json", "atoms-theme.css"))
        and baseline.get(path) != after.get(path)
        for path in baseline.keys() | after.keys()
    )
    stalled = 0 if fresh or changed else prior.get("stalled", 0) + 1
    # After a successful self-check allow one review turn, even if it re-reads a file.
    reviewed = (
        prior.get("reviewed", 0) + 1
        if checked and prior.get("checked") == checked and not changed
        else 0
    )
    handoff = bool(implemented and checked and reviewed >= 2 and stalled)
    return dict(
        baseline=baseline,
        presented=before,
        seen=seen[-128:],
        windows=windows[-8:],
        checked=checked,
        stalled=stalled,
        reviewed=reviewed,
        repeated=repeated,
        handoff=handoff,
        recent=[
            *prior.get("recent", []),
            {
                "操作": [f"{r['tool']} {r['path'][:110]}" for r in observations][:16],
                "修改": changed[:16],
                "出错": errors,
                "重复结果": repeated,
            },
        ][-4:],
    )


def hint(turn):
    if turn.get("stalled") or turn.get("reviewed"):
        return "请立即完成剩余修改或 finish。继续重复将进入独立构建或保留检查点暂停。"
    if turn.get("checked"):
        return "当前源码已通过自检，阶段完成请立即 finish。"
    return "按需读取缺少的片段，已知信息无需重复查询。"
