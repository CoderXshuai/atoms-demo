"""One Linux execution protocol for a local user namespace and Vercel Sandbox."""

import json
import re
import subprocess
import sys
import time

from .config import BASE
from .runtime import CHECKS, BuildError, ExecutionError, clean_env
from .workspace import base, validate

LOCKS = (
    "frontend/package.json",
    "frontend/package-lock.json",
    "backend/pyproject.toml",
    "backend/uv.lock",
)


def encode(data):
    return json.dumps(data, ensure_ascii=False).encode()


def scrub(text):
    return re.sub(r"(postgres(?:ql)?(?:\+psycopg)?://|sk-|Bearer )\S+", "[redacted]", text)[-1800:]


def dependencies(files):
    return {k: files[k] for k in LOCKS}


def local(payload, files, timeout):
    cmd = ["bash", "checks/local.sh"]
    if sys.platform == "win32":
        cmd = ["wsl.exe", "-d", "Ubuntu", "--cd", BASE.as_posix(), "--exec", *cmd]
    extra = dependencies(files) != dependencies(base())
    if extra:
        from .packages import prepare

        cmd.append(prepare(files))
    return subprocess.run(
        cmd, cwd=BASE, input=payload, env=clean_env(), capture_output=True, timeout=timeout
    )


def remote(config, payload, files, timeout, retain):
    from vercel.api import session
    from vercel.sandbox import sync as sdk

    def auth():
        token, team, project = config.credentials()
        return sdk.SandboxCredentials(token=token, team_id=team, project_id=project)

    opts = sdk.SandboxServiceOptions(credentials_factory=auth)
    with session(service_options=[opts]):
        vm = None
        if retain and retain.get("vm"):
            try:
                current = sdk.get_sandbox(name=retain["vm"])
                if str(current.status).lower().split(".")[-1] == "running":
                    vm = current
            except Exception:
                pass
        fresh = not vm
        if fresh:
            vm = sdk.create_sandbox(
                resources=sdk.SandboxResources(vcpus=2),
                persistent=False,
                execution_time_limit=420 if retain is not None else config.sandbox_timeout,
                destroy=False,
            )
        ok = False
        try:
            if fresh:
                fixed = dependencies(files)
                for name in (
                    "package.json",
                    "package-lock.json",
                    "browser.mjs",
                    "style.mjs",
                    "integrity.mjs",
                    "preview-document.mjs",
                    "preview-qa.mjs",
                ):
                    fixed["checks/" + name] = (CHECKS / name).read_text(encoding="utf8")
                for name in ("box.py", "probe.py", "qa_script.py", "contract.py"):
                    fixed[name] = (CHECKS / name).read_text(encoding="utf8")
                bootstrap = (CHECKS / "bootstrap.py").read_text(encoding="utf8")
                p = vm.run_command(
                    "python3",
                    ["-c", bootstrap],
                    input=encode(fixed),
                    capture_output=True,
                    kill_after=145,
                )
                if p.returncode:
                    raise ExecutionError(
                        "Linux 依赖准备失败。"
                        + scrub((p.stdout + p.stderr).decode("utf8", "replace"))[-480:]
                    )
                vm.update_network_policy(sdk.NetworkPolicy.deny_all())
            # No deployment secrets, externally reachable ports or outbound requests.
            p = vm.run_command(
                "bash",
                [
                    "-c",
                    'export ATOMS_LIB="$PWD/deps" PYTHONPATH="$PWD/deps" PATH="$PWD:$PATH" PYTHONDONTWRITEBYTECODE=1; exec env/bin/python box.py',
                ],
                input=payload,
                capture_output=True,
                kill_after=timeout,
            )
            ok = p.returncode == 0
            if retain is not None:
                retain["vm"] = vm.name
            return p
        finally:
            if retain is None or not ok:
                try:
                    vm.destroy()
                except Exception:
                    pass


def resolve(config, locks, kind, name):
    from .runtime import sandbox

    with sandbox(config) as vm:
        script = (
            (CHECKS / "bootstrap.py").read_text(encoding="utf8").split("# INSTALL_DEPENDENCIES")[0]
        )
        proc = vm.run_command(
            "python3", ["-c", script], input=encode(locks), capture_output=True, kill_after=115
        )
        if proc.returncode:
            raise BuildError("Dependency service unavailable")
        if kind == "npm":
            command = [
                "-c",
                'cd frontend && npm install --no-audit --no-fund --ignore-scripts --package-lock-only --save-exact -- "$1"',
                "npm",
                name,
            ]
        else:
            command = [
                "-c",
                'export UV_PYTHON_INSTALL_DIR="$PWD/python"; cd backend && ../uv add --no-build --no-sync "$1"',
                "uv",
                name,
            ]
        proc = vm.run_command("bash", command, capture_output=True, kill_after=85)
        if proc.returncode:
            raise BuildError("Cannot resolve package")
        return {k: vm.fs.read_text(k) for k in LOCKS}


def execute(config, files, action, *, cloud=False, retain=None, **kwargs):
    start = time.monotonic()
    validate(files)
    payload = encode(dict(files=files, action=action, **kwargs))
    timeout = 150 if action == "qa" else 100
    try:
        p = (
            remote(config, payload, files, timeout, retain)
            if config.hosted or cloud
            else local(payload, files, timeout)
        )
        if p.returncode or len(p.stdout) > 4300000:
            raise ExecutionError(
                "Linux 执行环境异常。" + scrub(p.stderr.decode("utf8", "replace"))[-210:]
            )
        answer = json.loads(p.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError, OSError) as e:
        raise ExecutionError("隔离运行环境未完成任务，请检查沙箱及依赖。") from e
    if "error" in answer:
        reason = scrub(answer["error"])
        if action in ("build", "style", "upgrade"):
            raise BuildError(reason)
        raise ExecutionError(reason)
    from .workspace import signature

    answer["environment"] = {
        "runtime": "vercel-sandbox" if config.hosted or cloud else "wsl-linux",
        "locks": signature(dependencies(files)),
        "verifier": signature(
            {
                n: (CHECKS / n).read_text(encoding="utf8")
                for n in (
                    "box.py",
                    "probe.py",
                    "qa_script.py",
                    "contract.py",
                    "browser.mjs",
                    "integrity.mjs",
                    "preview-document.mjs",
                    "preview-qa.mjs",
                )
            }
        ),
    }
    answer["elapsed"] = round(time.monotonic() - start, 2)
    return answer
