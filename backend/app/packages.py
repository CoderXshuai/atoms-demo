"""Registry-only dependency resolution. No package scripts, source builds or custom indexes."""

import hashlib
import json
import os
import re
import shutil
import subprocess as sp
import tarfile
import tempfile
import threading
from pathlib import Path

from .config import BASE
from .executor import LOCKS, dependencies
from .runtime import BuildError, clean_env
from .workspace import write_tree

_lock = threading.Lock()


def run(*cmd, cwd):
    p = sp.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        timeout=155,
        env={**clean_env(), "UV_LINK_MODE": "copy", "npm_config_userconfig": os.devnull},
    )
    if p.returncode:
        raise BuildError("无法解析公共依赖，需提供可用的注册表版本和预编译包。")
    return p.stdout


def add(files, kind, name, config=None):
    if kind not in ("npm", "pip"):
        raise ValueError("Unknown registry")
    pattern = (
        r"(?:@[a-z0-9-]+/)?[a-z0-9][a-z0-9_.-]*(?:@[0-9.]+)?"
        if kind == "npm"
        else r"[A-Za-z0-9][a-zA-Z0-9_.-]*(?:==[0-9.]+)?"
    )
    if len(name) > 90 or not re.fullmatch(pattern, name):
        raise ValueError("Only registry package names are allowed")
    if kind == "npm" and name == "@testing-library/jest-dom":
        frontend = json.loads(files["frontend/package.json"])
        # jest-dom 8 requires Vitest 5. Keep explicit versions and other toolchains intact.
        if frontend.get("devDependencies", {}).get("vitest") == "3.2.6":
            name = "@testing-library/jest-dom@6.9.1"
    if config and config.hosted:
        from .executor import resolve

        files.update(resolve(config, dependencies(files), kind, name))
        return
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write_tree(root, dependencies(files))
        if kind == "npm":
            run(
                shutil.which("npm.cmd" if os.name == "nt" else "npm"),
                "install",
                "--ignore-scripts",
                "--no-audit",
                "--no-fund",
                "--save-exact",
                "--package-lock-only",
                "--registry=https://registry.npmjs.org/",
                name,
                cwd=root / "frontend",
            )
        else:
            run("uv", "add", "--no-build", "--no-sync", name, cwd=root / "backend")
        files.update({k: (root / k).read_text(encoding="utf8") for k in LOCKS})


def node(root):
    run(
        shutil.which("npm.cmd" if os.name == "nt" else "npm"),
        "ci",
        "--ignore-scripts",
        "--no-audit",
        "--no-fund",
        "--os=linux",
        "--cpu=x64",
        "--libc=glibc",
        cwd=root,
    )


def wheels(root):
    run(
        "uv",
        "export",
        "--frozen",
        "--no-dev",
        "--no-emit-project",
        "--format",
        "requirements-txt",
        "-o",
        "requirements.txt",
        cwd=root,
    )
    run(
        "uv",
        "pip",
        "install",
        "--python-platform",
        "x86_64-manylinux_2_28",
        "--python-version",
        "3.12",
        "--only-binary",
        ":all:",
        "--target",
        "deps",
        "pgserver==0.1.4",
        "-r",
        "requirements.txt",
        cwd=root,
    )


def linux(root, cmd, **options):
    return sp.run(
        ["wsl.exe", "-d", "Ubuntu", "--cd", root.as_posix(), "--exec", "bash", "-c", cmd],
        check=True,
        capture_output=True,
        timeout=160,
        **options,
    )


def install(root, key):
    node(root / "frontend")
    wheels(root / "backend")
    with tarfile.open(root / "project.tar", "w") as z:
        z.add(root / "frontend/node_modules", "node_modules")
        z.add(root / "backend/deps", "deps")
    linux(
        root,
        """set -eu
umask 077
root="/var/tmp/atoms-v2-$UID"
mkdir -p "$root"
test "$(stat -c %u "$root")" = "$UID"
test ! -L "$root"
dir="$root/"""
        + key
        + """"
mkdir -p "$dir"
tar xf project.tar -C "$dir"
chmod +x "$dir"/deps/pgserver/pginstall/bin/* "$dir"/node_modules/@esbuild/linux-x64/bin/esbuild
if test -f "$dir/deps/bin/ruff"; then chmod +x "$dir/deps/bin/ruff";fi
touch "$dir/ready"
""",
    )


def prepare(files):
    locks = dependencies(files)
    name = hashlib.sha256(json.dumps(locks, sort_keys=True).encode()).hexdigest()[:24]
    with _lock:
        if (
            linux(
                BASE, "test ! -f /var/tmp/atoms-v2-$UID/" + name + "/ready || echo ready"
            ).stdout.strip()
            != b"ready"
        ):
            with tempfile.TemporaryDirectory(dir=BASE / ".atoms") as tmp:
                path = Path(tmp)
                write_tree(path, locks)
                install(path, name)
    return name
