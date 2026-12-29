"""Project worktree operations. Model data is never a host path or a shell command."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from .config import BASE

ROOT = BASE.parent / "studio"
CATALOG = {
    "identity": (
        "Account bootstrap, sign-in/out and server-side administrator or customer permissions",
        [],
    ),
    "stock": ("SKU catalogue, revision-checked inventory updates and soft deletion", ["identity"]),
    "orders": ("Transactional checkout, row locking and idempotent cancellation", ["stock"]),
    "sales": ("Sales and SKU aggregation excluding cancelled orders", ["orders"]),
    "console": (
        "Responsive order management UI that uses the contract in the four business modules",
        ["sales"],
    ),
    "collection": ("Independent, persistent list with a typed API and migration", []),
}
ADMIN = {"AGENTS.md", "README.md", "project.json"}


def allowed(name, write=False):
    if not isinstance(name, str) or len(name) > 176 or not re.fullmatch(r"[A-Za-z0-9_./-]+", name):
        return False
    if any(
        not part
        or part.startswith(".")
        or part.endswith(".")
        or part.lower()
        in ("node_modules", "__pycache__", "dist", "con", "nul", "aux", "prn", "com1", "lpt1")
        for part in name.split("/")
    ):
        return False
    if name in ADMIN or name in (
        "frontend/src/atoms-theme.css",
        "frontend/src/openapi.json",
        "frontend/src/service.generated.ts",
        "frontend/src/http.test.ts",
    ):
        return not write
    if name.startswith(
        ("frontend/src/", "backend/app/", "backend/tests/", "backend/migrations/versions/")
    ):
        return name.endswith((".py", ".ts", ".tsx", ".json", ".css", ".svg", ".js", ".jsx"))
    return not write and name in (
        "backend/alembic.ini",
        "backend/migrations/env.py",
        "backend/migrations/script.py.mako",
        "backend/pyproject.toml",
        "backend/uv.lock",
        "frontend/package.json",
        "frontend/package-lock.json",
        "frontend/tsconfig.json",
        "frontend/index.html",
        "frontend/vite.config.mjs",
        "frontend/eslint.config.mjs",
    )


def validate(files):
    if not files or len(files) > 200 or sum(len(v.encode()) for v in files.values()) > 1700000:
        raise ValueError("Project file budget exceeded")
    for k, v in files.items():
        if not allowed(k) or "\x00" in v or len(v) > 700000:
            raise ValueError("Invalid project entry")
        if re.search(
            r"-----BEGIN [A-Z ]*PRIVATE KEY|sk-(?:proj-)?[A-Za-z0-9_-]{32,}|postgres(?:ql)?(?:\+psycopg)?://[^\s/]+:[^\s/]+@",
            v,
        ):
            raise ValueError("Do not include secrets in code")
    return files


def read_tree(folder):
    result = {}
    for parent, dirs, names in os.walk(folder):
        dirs[:] = [
            d
            for d in dirs
            if not d.startswith(".") and d not in ("node_modules", "__pycache__", "dist")
        ]
        for name in names:
            path = Path(parent) / name
            key = path.relative_to(folder).as_posix()
            if allowed(key) and path.is_file() and not path.is_symlink():
                result[key] = path.read_text(encoding="utf8")
    return result


def base():
    return validate(read_tree(ROOT / "base"))


def recipe(files, key):
    if key not in CATALOG:
        raise ValueError("Unknown reference")
    meta = json.loads(files["project.json"])
    if key in meta["modules"]:
        return
    for dep in CATALOG[key][1]:
        recipe(files, dep)
    meta = json.loads(files["project.json"])
    files.update(read_tree(ROOT / "references" / key))
    meta["modules"].append(key)
    files["project.json"] = json.dumps(meta, indent=2)
    modules = {
        "identity": "identity",
        "stock": "catalog",
        "orders": "orders",
        "sales": "analytics",
        "collection": "collection",
    }
    if key in modules:
        m = modules[key]
        files["backend/app/models.py"] += f"\nfrom . import {m} as {m}\n"
        files["backend/app/api.py"] += (
            f"\nfrom .{m} import router as {m}_router\nrouter.include_router({m}_router)\n"
        )
    if key == "identity":
        files["README.md"] += (
            "\n首次注册的用户成为该独立数据库的管理员，后续注册为普通用户。请在开放访问之前创建管理员。会话令牌只保留在当前页面内。\n"
        )
    validate(files)


def assemble(modules):
    files = base()
    for m in modules:
        recipe(files, m)
    return files


def hash_of(source):
    return hashlib.sha256(source.encode()).hexdigest()


def signature(files):
    return hash_of(json.dumps(files, ensure_ascii=False, sort_keys=True))


def summary(files):
    return {n: {"lines": v.count("\n") + 1, "revision": hash_of(v)[:12]} for n, v in files.items()}


def write_tree(folder, files):
    for path, text in validate(files).items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode())
