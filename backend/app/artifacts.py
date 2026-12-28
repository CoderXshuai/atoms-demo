"""Immutable local development artifacts. Only a committed Version makes one addressable."""

import os
import re
import subprocess
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import TEMPLATE

SOURCES = ("src/App.tsx", "src/styles.css")
FILES = (
    "package.json",
    "package-lock.json",
    "index.html",
    "tsconfig.json",
    "vite.config.mjs",
    "src/main.tsx",
    "src/records.ts",
    "server.py",
    "migrations/001.sql",
    "model.json",
    "README.md",
    "AGENTS.md",
    *SOURCES,
)


def template():
    return {key: (TEMPLATE / key).read_text(encoding="utf8") for key in FILES}


def preview(index, read):
    # Resolve only the two Vite-generated files, never paths supplied by an app.
    js = re.search(r'src="/(assets/index-[\w-]+\.js)"', index)
    css = re.search(r'href="/(assets/index-[\w-]+\.css)"', index)
    if not js:
        raise ValueError("Missing build output")
    source = read(js.group(1)).replace("</script", r"<\/script")
    style = read(css.group(1)).replace("</style", r"<\/style") if css else ""
    policy = "default-src 'none';script-src 'unsafe-inline';style-src 'unsafe-inline';img-src data: blob:;font-src data:;base-uri 'none';form-action 'none'"
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{{margin:0}}{style}</style></head><body><div id="root"></div>
<script type="module">{source}</script></body></html>"""


def git(path, *args):
    env = {
        k: v
        for k, v in os.environ.items()
        if k in ("PATH", "SystemRoot", "SYSTEMROOT", "TEMP", "TMP", "Path")
    }
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    return (
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Atoms",
                "-c",
                "user.email=project@localhost",
                "-c",
                "core.autocrlf=false",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            cwd=path,
            env=env,
            capture_output=True,
            check=True,
            timeout=30,
        )
        .stdout.decode("utf8")
        .strip()
    )


def save_artifact(root: Path, key: str, files: dict[str, str], html: str, parent: Path | None):
    target = root / key
    target.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(dir=root) as tmp:
        source = Path(tmp) / "repo"
        if parent:
            git(tmp, "clone", "--quiet", str(parent / "history.bundle"), str(source))
        else:
            git(tmp, "init", "--quiet", "-b", "main", str(source))
        with zipfile.ZipFile(target / "source.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            for name in FILES:
                path = source / name
                if name not in files:
                    path.unlink(missing_ok=True)
                    continue
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(files[name].encode("utf8"))
                archive.writestr(name, files[name])
        git(source, "add", "--all", "--", ".")
        git(source, "commit", "--allow-empty", "-qm", "Verified application")
        commit = git(source, "rev-parse", "HEAD")
        git(source, "bundle", "create", str(target / "history.bundle"), "--branches", "HEAD")
        git(source, "bundle", "verify", str(target / "history.bundle"))
        (target / "preview.html").write_text(html, encoding="utf8")
        return commit


def read_files(folder):
    with zipfile.ZipFile(folder / "source.zip") as z:
        current = template()
        return {
            name: z.read(name).decode("utf8") if name in z.namelist() else current[name]
            for name in FILES
        }
