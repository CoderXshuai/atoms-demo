"""Trusted local fixture and disposable Vercel build/QA environments."""

import json
import os
import shutil
import subprocess
import sys
import threading
from contextlib import contextmanager

from .artifacts import FILES, preview, template
from .config import BASE, TEMPLATE, Settings

CHECKS = BASE / "checks"
fixture_lock = threading.Lock()


class BuildError(Exception):
    pass


class ExecutionError(Exception):
    pass


def clean_env():
    # Do not pass provider tokens, project secrets, or a database URL to child tools.
    keep = {
        "PATH",
        "SYSTEMROOT",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "HOMEDRIVE",
        "HOMEPATH",
        "HOME",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PATHEXT",
        "COMSPEC",
        "WINDIR",
        "PLAYWRIGHT_BROWSERS_PATH",
    }
    return {k: v for k, v in os.environ.items() if k.upper() in keep}


def local_check(step):
    # No user files, model outputs, user paths, or arbitrary commands accepted here.
    with fixture_lock:
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        if not npm or not (TEMPLATE / "node_modules").exists():
            raise ExecutionError("本地模板尚未安装依赖，请在 template 目录执行 npm ci。")
        step()
        api = subprocess.run(
            [sys.executable, "server.py", "--check"],
            cwd=TEMPLATE,
            env=clean_env(),
            capture_output=True,
            timeout=15,
        )
        if api.returncode:
            raise ExecutionError("示例 Python 数据服务自检失败。")
        result = subprocess.run(
            [npm, "run", "build"], cwd=TEMPLATE, capture_output=True, env=clean_env(), timeout=100
        )
        if result.returncode:
            raise ExecutionError("受信任模板构建失败，请执行 npm run build 查看诊断。")

        def read(name):
            return (TEMPLATE / "dist" / name).read_text(encoding="utf8")

        page = preview(read("index.html"), read)
    return page


def set_color(source, selection, color):
    payload = json.dumps(
        dict(
            source=source,
            line=selection["line"],
            col=selection["col"],
            tag=selection["tag"],
            color=color,
        )
    )
    result = subprocess.run(
        ["node", str(CHECKS / "style.mjs")],
        cwd=BASE,
        env=clean_env(),
        input=payload.encode(),
        capture_output=True,
        timeout=12,
    )
    if result.returncode:
        raise ExecutionError("选中的源码位置已失效，请刷新并重新点选。")
    return result.stdout.decode()


def color_remote(config, source, selection, color):
    with sandbox(config) as vm:
        for file in ("package.json", "package-lock.json"):
            vm.fs.write_text(file, (TEMPLATE / file).read_text(encoding="utf8"))
        install(vm)
        vm.fs.write_text(
            "style.mjs",
            (CHECKS / "style.mjs")
            .read_text(encoding="utf8")
            .replace("../template/package.json", "package.json"),
        )
        proc = vm.run_command(
            "node",
            ["style.mjs"],
            input=json.dumps({**selection, "color": color, "source": source}).encode(),
            capture_output=True,
            kill_after=20,
        )
        if proc.returncode:
            raise ExecutionError("目标已变化，请重新点选。")
        return proc.stdout.decode()


def run_browser(config, html, cases, *, fixture, files=None):
    files = files or template()
    payload = json.dumps(
        dict(
            html=html,
            cases=cases,
            channel=config.browser_channel if fixture else "",
            python=sys.executable if fixture else "python3",
        ),
        ensure_ascii=False,
    ).encode("utf8")
    if fixture:
        process = subprocess.run(
            ["node", str(CHECKS / "check.mjs"), "fixture"],
            cwd=BASE,
            env=clean_env(),
            input=payload,
            capture_output=True,
            timeout=65,
        )
    else:
        with sandbox(config) as vm:
            for name in ("package.json", "package-lock.json", "check.mjs"):
                vm.fs.write_text(name, (CHECKS / name).read_text(encoding="utf8"))
            install(vm)
            vm.fs.mkdir("migrations")
            for name in ("server.py", "model.json", "migrations/001.sql"):
                vm.fs.write_text(name, files[name])
            process = vm.run_command(
                "node", ["check.mjs"], input=payload, capture_output=True, kill_after=155
            )
    if process.returncode:
        raise ExecutionError("浏览器验收环境启动失败，请检查 Playwright 和可用浏览器。")
    report = json.loads(process.stdout)
    if len(report) != len(cases) or not report:
        raise ExecutionError("验收结果不完整，不能采纳本次提交。")
    for entry, test in zip(report, cases, strict=True):
        if entry["title"] != test["title"] or entry["expected"] != test["expected"]:
            raise ExecutionError("验收证据与冻结用例不匹配。")
    return report


@contextmanager
def sandbox(config: Settings):
    if not config.cloud:
        raise ExecutionError("缺少 Vercel 沙箱凭据。")
    from vercel.api import session
    from vercel.sandbox import sync as sdk

    def auth():
        token, team, project = config.credentials()
        return sdk.SandboxCredentials(token=token, team_id=team, project_id=project)

    options = sdk.SandboxServiceOptions(credentials_factory=auth)
    with (
        session(service_options=[options]),
        sdk.create_sandbox(
            resources=sdk.SandboxResources(vcpus=2),
            persistent=False,
            destroy=True,
            execution_time_limit=config.sandbox_timeout,
        ) as vm,
    ):
        yield vm


def install(vm):
    from vercel.sandbox import sync as sdk

    result = vm.run_command(
        "npm",
        ["ci", "--ignore-scripts", "--no-audit", "--no-fund"],
        capture_output=True,
        kill_after=160,
    )
    if result.returncode:
        raise ExecutionError("沙箱内依赖安装失败，未扣除额外返修次数。")
    vm.update_network_policy(sdk.NetworkPolicy.deny_all())


def build_remote(config, files):
    # Lockfiles and build configuration come exclusively from the read-only template.
    with sandbox(config) as vm:
        for name in ["package.json", "package-lock.json"]:
            vm.fs.write_text(name, files[name])
        install(vm)
        vm.fs.mkdir("src")
        vm.fs.mkdir("migrations")
        for name in FILES:
            if name not in {"package.json", "package-lock.json"}:
                vm.fs.write_text(name, files[name])
        proc = vm.run_command(
            "python3", ["server.py", "--check"], capture_output=True, kill_after=30
        )
        if proc.returncode:
            raise ExecutionError("Python 数据服务自检失败。")
        proc = vm.run_command("npm", ["run", "build"], capture_output=True, kill_after=120)
        if proc.returncode:
            raise BuildError((proc.stdout + proc.stderr).decode("utf8", "replace")[-2400:])

        def read(name):
            return vm.fs.read_text("dist/" + name)

        return preview(read("index.html"), read)
