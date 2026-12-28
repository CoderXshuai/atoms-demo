"""Trusted dependency setup for an empty Linux sandbox. No application files yet."""

import hashlib
import io
import json
import os
import subprocess as sp
import sys
import urllib.request
import zipfile
from pathlib import Path

base = Path.cwd()
items = json.load(sys.stdin)
for path, source in items.items():
    p = Path(path)
    p.parent.mkdir(exist_ok=True, parents=True)
    p.write_text(source, encoding="utf8")


def run(*argv, folder=base):
    sp.run(list(map(str, argv)), cwd=folder, check=True, timeout=105)


def install_uv():
    version = "0.13.10"
    info = json.load(
        urllib.request.urlopen("https://pypi.org/pypi/uv/" + version + "/json", timeout=15)
    )
    wheel = next(
        f for f in info["urls"] if "x86_64" in f["filename"] and "manylinux" in f["filename"]
    )
    raw = urllib.request.urlopen(wheel["url"], timeout=25).read()
    assert hashlib.sha256(raw).hexdigest() == wheel["digests"]["sha256"]
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        path = next(name for name in z.namelist() if name.endswith("/uv"))
        dest = base / "uv"
        dest.write_bytes(z.read(path))
        dest.chmod(0o755)


install_uv()
os.environ["PATH"] = str(base) + ":" + os.environ["PATH"]
os.environ["UV_NO_PROGRESS"] = "1"
os.environ["UV_PYTHON_INSTALL_DIR"] = str(base / "python")
run("uv", "python", "install", "3.12")
interpreter = sp.check_output(["uv", "python", "find", "3.12"]).decode().strip()
# INSTALL_DEPENDENCIES
run("uv", "venv", "--python", interpreter, "env")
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
    folder="backend",
)
run(
    "uv",
    "pip",
    "install",
    "--python",
    "env/bin/python",
    "--only-binary",
    ":all:",
    "--target",
    "deps",
    "-r",
    "backend/requirements.txt",
    "pgserver==0.1.4",
)
for key in ("frontend", "checks"):
    run("npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", folder=key)
