"""Disposable Linux entry point. Only used inside an isolated VM/user namespace."""

import base64
import json
import os
import re
import shutil
import subprocess as sp
import sys
import time
import urllib.request
from pathlib import Path

root = Path.cwd()
lib = Path(os.environ.get("ATOMS_LIB", root / "deps"))
pg = lib / "pgserver/pginstall/bin"
tmp = root / "cluster"
python = sys.executable


def diagnostics(log):
    """Keep failure messages and source locations ahead of rendered DOM dumps."""
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", log).strip()
    if len(text) <= 1800:
        return text
    failures = re.split(r"(?m)^[ \t]*FAIL[ \t]+", text)[1:]
    if not failures:
        return text[-1800:]
    parts = []
    for failure in failures[:4]:
        message = re.split(r"(?m)^[ \t]*(?:Ignored nodes:|<(?:html|body|div)\b|❯)", failure)[0]
        frame = re.search(r"(?m)^.*❯ (?:\S+/)?src/[^ \n]+:\d+:\d+[^\n]*", failure)
        parts.append(
            "FAIL " + message.strip()[:320] + ("\n" + frame[0].strip()[:96] if frame else "")
        )
    return "\n".join(parts)[:1800]


def command(*cmd, at=root, timeout=45, stdin=None, env=None):
    p = sp.run(
        list(map(str, cmd)), input=stdin, capture_output=True, cwd=at, timeout=timeout, env=env
    )
    if p.returncode:
        raise ValueError(
            diagnostics((p.stdout + p.stderr).decode("utf8", "replace")) or str(cmd[0]) + " failed"
        )
    return p.stdout


def project(files):
    for name, body in files.items():
        file = root / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text(body, encoding="utf8")


def init(data):
    os.environ.update(
        PGHOST="/tmp",
        PGUSER="studio",
        PGDATABASE="app",
        PGPORT="55432",
        DATABASE_URL="postgresql+psycopg://studio@127.0.0.1:55432/app",
    )
    command(
        pg / "initdb",
        "-A",
        "trust",
        "--encoding=UTF8",
        "--locale=C",
        "-U",
        "studio",
        "-D",
        tmp,
        "-N",
    )
    command(
        pg / "pg_ctl",
        "-D",
        tmp,
        "-l",
        root / "pg.log",
        "-o",
        "-F -k /tmp -h 127.0.0.1 -p 55432 -c jit=off -c max_connections=26 -c shared_buffers=16MB",
        "-w",
        "start",
    )
    command(pg / "createdb", "app")
    if data:
        command(pg / "pg_restore", "--no-owner", "-d", "app", "-e", stdin=base64.b64decode(data))


def dump():
    # Previously generated APIs can finish a yield dependency after sending
    # a response. Only checkpoint a database whose write transaction settled.
    import psycopg

    with psycopg.connect(autocommit=True) as db:
        for _ in range(60):
            if not db.execute(
                "SELECT 1 FROM pg_stat_activity WHERE usename='app_service' AND xact_start IS NOT NULL LIMIT 1"
            ).fetchone():
                break
            time.sleep(0.025)
        else:
            raise ValueError("Business transaction did not finish")
    data = command(pg / "pg_dump", "-Fc", "--no-owner", "--no-privileges", "app")
    if len(data) > 2200000:
        raise ValueError("Project data exceeds snapshot budget")
    return base64.b64encode(data).decode()


def api(path, method="GET", body=None, token=None, jar=None):
    import http.cookiejar as cj

    cookies = cj.CookieJar()
    for record in jar or []:
        cookies.set_cookie(
            cj.Cookie(
                version=0,
                name=record["name"],
                value=record["value"],
                port=None,
                port_specified=False,
                domain="127.0.0.1",
                domain_specified=False,
                domain_initial_dot=False,
                path=record["path"],
                path_specified=True,
                secure=False,
                expires=record["expires"],
                discard=True,
                comment=None,
                comment_url=None,
                rest={},
            )
        )
    from urllib.error import HTTPError

    headers = {"content-type": "application/json"}
    if token:
        headers["authorization"] = "Bearer " + token
    req = urllib.request.Request(
        "http://127.0.0.1:8080/api/" + path,
        None if body is None else json.dumps(body).encode(),
        headers,
        method=method,
    )

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    try:
        r = urllib.request.build_opener(
            NoRedirect, urllib.request.HTTPCookieProcessor(cookies)
        ).open(req, timeout=8)
    except HTTPError as exc:
        r = exc
    if jar is not None:
        # A single loopback origin is used inside this project's disposable VM.
        cookies.clear_expired_cookies()
        items = [
            dict(name=c.name, value=c.value, path=c.path, expires=c.expires)
            for c in cookies
            if c.domain == "127.0.0.1" and c.path.startswith("/") and c.value is not None
        ]
        if len(items) > 16 or len(json.dumps(items)) > 14000:
            raise ValueError("Application cookie budget exceeded")
        jar[:] = items
    with r:
        raw = r.read(350001)
        if len(raw) > 350000:
            raise ValueError("Response too large")
        return {"code": r.status, "data": json.loads(raw) if raw else None}


api.session_aware = True


def serve():
    import psycopg

    # A service request gets DML on its business tables only. Maintenance
    # privileges remain with the isolated migration and verification tools.
    with psycopg.connect() as db:
        if not db.execute("select 1 from pg_roles where rolname='app_service'").fetchone():
            db.execute("CREATE ROLE app_service LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE")
        db.execute("GRANT USAGE ON SCHEMA public TO app_service")
        db.execute(
            "GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO app_service"
        )
        db.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO app_service")
        if db.execute("SELECT to_regclass('public.alembic_version')").fetchone()[0]:
            db.execute("REVOKE ALL ON alembic_version FROM app_service")
    env = {
        **os.environ,
        "PGUSER": "app_service",
        "DATABASE_URL": "postgresql+psycopg://app_service@127.0.0.1:55432/app",
    }
    proc = sp.Popen(
        [
            python,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8080",
            "--no-access-log",
        ],
        cwd="backend",
        env=env,
        stdout=sp.DEVNULL,
        stderr=open("api.log", "wb"),
    )
    for _ in range(150):
        if proc.poll() is not None:
            break
        try:
            if api("health")["data"] == {"ok": True}:
                return proc
        except OSError:
            pass
        time.sleep(0.07)
    proc.terminate()
    raise ValueError(Path("api.log").read_text()[-1400:])


def inspect_surface():
    """Read actual API shapes and real business tables without leaking database data."""
    import psycopg

    spec = api("openapi.json")["data"]
    endpoints = {}
    for url, methods in spec.get("paths", {}).items():
        if not url.startswith("/api/") or url == "/api/health":
            continue
        for verb, item in methods.items():
            if verb not in ("get", "post", "put", "delete", "patch"):
                continue
            body = (
                item.get("requestBody", {})
                .get("content", {})
                .get("application/json", {})
                .get("schema", {})
            )
            endpoints[verb.upper() + " " + url[5:]] = {
                "body": body,
                "parameters": [p.get("name") for p in item.get("parameters", [])],
                "responses": {
                    k: v.get("content", {}).get("application/json", {}).get("schema", {})
                    for k, v in item.get("responses", {}).items()
                    if k.startswith("2")
                },
            }
    shapes = {
        k: v
        for k, v in spec.get("components", {}).get("schemas", {}).items()
        if k not in ("HTTPValidationError", "ValidationError")
    }
    tables = {}
    with psycopg.connect() as db:
        db.read_only = True
        for name, col, kind in db.execute(
            "select table_name,column_name,data_type from information_schema.columns "
            "where table_schema='public' and table_name!='alembic_version' order by table_name,ordinal_position"
        ):
            tables.setdefault(name, {})[col] = kind
    return {
        "routes": endpoints,
        "models": json.dumps(shapes, ensure_ascii=False)[:5400],
        "tables": tables,
    }


def check_restored_model():
    # Run the historical ORM in a separate sandbox process against the disposable clone.
    command(
        python,
        "-c",
        """
from sqlalchemy import inspect, select
from app import main, models
from app.db import Base, engine
with engine.connect() as conn:
    inspector = inspect(conn)
    for table in Base.metadata.sorted_tables:
        actual = inspector.get_columns(table.name, schema=table.schema)
        for field in actual:
            name = field['name']
            if name not in table.c:
                if not any(field.get(k) for k in ('nullable', 'default', 'identity', 'computed')):
                    raise ValueError('Old writes require a missing column default')
            elif table.c[name].type._type_affinity is not field['type']._type_affinity:
                raise ValueError('Incompatible historical column type')
        # Bind old columns and exercise the driver, including its result processors.
        conn.execute(select(table).limit(2)).fetchall()
    conn.rollback()
""",
        at="backend",
    )


def existing_records(baseline, exercise=False):
    """Compare original columns only, and exercise updates in a rolled-back transaction."""
    from collections import Counter
    from hashlib import sha256

    from sqlalchemy import create_engine, inspect

    if not baseline:
        return {}
    engine = create_engine(os.environ["DATABASE_URL"])
    old = {}
    try:
        # The caller holds the promotion lock. This DB is restored from that exact snapshot.
        with engine.connect() as connection:
            quote = engine.dialect.identifier_preparer.quote_identifier
            for name, columns in baseline.items():
                table = quote(name)
                projection = ",".join(quote(c) for c in columns)
                if not projection:
                    continue
                rows = connection.exec_driver_sql(
                    f"SELECT row_to_json(r)::text FROM (SELECT {projection} FROM {table}) AS r"
                )
                old[name] = Counter(sha256(row[0].encode()).digest() for row in rows)
                if exercise:
                    writable = next(
                        (
                            col["name"]
                            for col in inspect(connection).get_columns(name)
                            if col["name"] in columns
                            and not col.get("computed")
                            and not col.get("identity")
                        ),
                        None,
                    )
                    if writable:
                        field = quote(writable)
                        connection.exec_driver_sql(
                            f"UPDATE {table} SET {field}={field} WHERE ctid IN (SELECT ctid FROM {table} LIMIT 1)"
                        )
            connection.rollback()
    finally:
        engine.dispose()
    return old


def run(data):
    action = data["action"]
    project(data["files"])
    if action == "style":
        import re

        target = data["target"]
        file = target["file"]
        if not file.startswith("frontend/src/") or not file.endswith(".tsx"):
            raise ValueError("Invalid target")
        args = {**target, "source": data["files"][file]}
        if not args.get("color") and not args.get("font_size") and not args.get("replacement"):
            args["color"] = re.search("#[a-fA-F0-9]{6}", data["prompt"]).group()
        src = command(
            "node", "checks/style.mjs", "--studio", stdin=json.dumps(args).encode()
        ).decode()
        selector = '[data-atom-file="{}"][data-atom-line="{}"][data-atom-col="{}"]'.format(
            file[9:], args["line"], args["col"]
        )
        if args.get("ui_id") and re.fullmatch("ui-[a-f0-9]{16}", args["ui_id"]):
            selector = '[data-atom-ui="' + args["ui_id"] + '"]'
        if args.get("replacement") is not None:
            prop, value = "", args["replacement"]
        elif args.get("font_size"):
            prop, value = "font-size", str(args["font_size"]) + "px"
        else:
            prop, value = "color", "rgb({}, {}, {})".format(*bytes.fromhex(args["color"][1:]))
        return {
            "source": src,
            "file": file,
            "cases": [
                dict(
                    title=f"选中元素 {prop or '文案'} {file}:{args['line']}:{args['col']}",
                    property=prop,
                    selector=selector,
                    expected=value,
                    width=1280,
                    steps=[],
                )
            ],
        }
    if action == "lock":
        # Resolve without running lifecycle hooks, project setup code or source distributions.
        for package in data["packages"]:
            if package["kind"] == "npm":
                command(
                    "npm",
                    "install",
                    "--package-lock-only",
                    "--save-exact",
                    "--no-audit",
                    "--no-fund",
                    "--ignore-scripts",
                    package["name"],
                    at="frontend",
                )
            else:
                command("uv", "add", "--no-build", "--no-sync", package["name"], at="backend")
        return {
            "locks": {
                n: Path(n).read_text()
                for n in [
                    "frontend/package.json",
                    "frontend/package-lock.json",
                    "backend/pyproject.toml",
                    "backend/uv.lock",
                ]
            }
        }
    init(data.get("snapshot"))
    baseline = data.get("baseline", {}) if action == "upgrade" and data.get("snapshot") else {}
    before = existing_records(baseline)
    at = "backend"
    if action != "invoke" or not data.get("snapshot"):
        if not data.get("restore"):
            command(python, "-m", "alembic", "upgrade", "head", at=at)
            command(python, "-m", "alembic", "check", at=at)
        else:
            check_restored_model()
            command(
                python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_boot.py", at=at
            )
    if action == "build":
        command(python, "-m", "compileall", "-q", "app", at=at)
        # Test setup/teardown may rebuild business tables. Inspect the migrated schema,
        # never the database left by a fixture. Both databases die with the same VM.
        command(pg / "createdb", "--template=app", "engineer_tests")
        test_env = {
            **os.environ,
            "PGDATABASE": "engineer_tests",
            "DATABASE_URL": os.environ["DATABASE_URL"].rsplit("/", 1)[0] + "/engineer_tests",
        }
        tests = command(python, "-m", "pytest", "-q", "-p", "no:cacheprovider", at=at, env=test_env)
        generated = {}
        gates = {}
        if Path("frontend/eslint.config.mjs").is_file():
            import contract

            lint = lib / "bin" / "ruff"
            if not lint.is_file():
                raise ValueError("Ruff is missing from the locked installation")
            command(
                lint,
                "check",
                "--no-cache",
                "--select",
                "E9,F63,F7,F82",
                "app",
                "tests",
                "migrations",
                at=at,
            )
            service = serve()
            try:
                generated = contract.generate(api("openapi.json")["data"])
            finally:
                service.terminate()
                service.wait(5)
            project(generated)
            command(
                "node",
                "node_modules/eslint/bin/eslint.js",
                "src",
                "--max-warnings=0",
                at="frontend",
            )
            # Run in a single fork, with the test cache on writable temporary storage.
            command(
                "node",
                "node_modules/vitest/vitest.mjs",
                "run",
                "--pool=forks",
                "--maxWorkers=1",
                "--minWorkers=1",
                "--no-file-parallelism",
                "--no-cache",
                "--configLoader",
                "native",
                at="frontend",
            )
            gates = {
                "ruff": "passed",
                "eslint": "passed",
                "vitest": "passed",
                "openapi": "regenerated",
            }
        command("node", "node_modules/typescript/bin/tsc", "--noEmit", at="frontend")
        command(
            "node",
            "node_modules/vite/bin/vite.js",
            "build",
            "--configLoader",
            "native",
            at="frontend",
        )
        dist = Path("frontend/dist")
        output = {
            f.relative_to(dist).as_posix(): f.read_text()
            for f in dist.rglob("*")
            if f.suffix in (".js", ".css", ".html")
        }
        if sum(len(body) for body in output.values()) > 2000000:
            raise ValueError("Bundle too large")
        service = serve()
        try:
            surface = inspect_surface()
            if generated and generated != contract.generate(api("openapi.json")["data"]):
                raise ValueError("OpenAPI contract changed between generation and smoke test")
            payload = {
                "dist": output,
                "html": output["index.html"],
                "smoke": True,
                "integrity": data.get("integrity", False),
                "cases": [{"title": "mount", "expected": "mounted"}],
            }
            evidence = json.loads(
                command(
                    "node", "checks/browser.mjs", stdin=json.dumps(payload).encode(), timeout=25
                )
            )
            if not evidence or not evidence[0]["passed"]:
                raise ValueError("React mount failed: " + str(evidence)[:490])
            surface["dom"] = evidence[0].get("dom", [])
            if payload["integrity"]:
                report = evidence[0].get("integrity")
                if not report or report.get("widths") != [1280, 390]:
                    raise ValueError("完整性检查未返回桌面和手机结果")
                if report["defects"]:
                    raise ValueError("页面完整性检查失败：" + "；".join(report["defects"])[:680])
                surface["integrity"] = report
                gates["页面完整性"] = "passed"
        finally:
            service.terminate()
            service.wait(5)
        return {
            "dist": output,
            "surface": surface,
            "tests": tests.decode()[-250:],
            "generated": generated,
            "checks": gates,
        }
    proc = serve()
    try:
        if action == "invoke":
            jar = data.get("cookies", [])
            result = api(**data["request"], jar=jar)
            result["cookies"] = jar
            if data.get("reads"):
                result["reads"] = [
                    api(path, token=data["request"].get("token"), jar=jar) for path in data["reads"]
                ]
            if data["request"]["method"] != "GET" and result["code"] < 400:
                result["snapshot"] = dump()
            return result
        if action == "upgrade":
            # Only smoke tests guarded by the platform run against the disposable copy.
            from sqlalchemy import create_engine, inspect, text

            engine = create_engine(os.environ["DATABASE_URL"])
            inspector = inspect(engine)
            schema = {}
            for t in inspector.get_table_names():
                if t == "alembic_version":
                    continue
                schema[t] = {
                    c["name"]: [str(c["type"]), c["nullable"], bool(c.get("default"))]
                    for c in inspector.get_columns(t)
                }
            with engine.begin() as conn:
                conn.execute(text("select 1"))
                for t, cols in data.get("baseline", {}).items():
                    if t not in schema or any(
                        schema[t].get(k, [""])[0] != v[0] for k, v in cols.items()
                    ):
                        raise ValueError("Incompatible table or column: " + t)
                    for k, v in schema[t].items():
                        if not v[1] and not v[2] and (k not in cols or cols[k][1] or cols[k][2]):
                            raise ValueError("Old writes need a default for " + t + "." + k)
            preserved = dump()
            after = existing_records(baseline, exercise=True)
            if any(not rows <= after.get(t, {}) for t, rows in before.items()):
                raise ValueError("Migration changed or removed existing records")
            return {
                "snapshot": preserved,
                "schema": schema,
                "preservedRows": sum(x.total() for x in before.values()),
                "verifiedTables": list(after),
            }
        if action == "qa":
            import probe

            return probe.run(data, api, command)
        raise ValueError("Bad action")
    finally:
        proc.terminate()
        proc.wait(5)


if __name__ == "__main__":
    try:
        payload = json.load(sys.stdin)
        result = run(payload)
    except Exception as exc:
        result = {"error": str(exc)[-2000:], "category": type(exc).__name__}
    finally:
        if (tmp / "postmaster.pid").exists():
            sp.run(
                [pg / "pg_ctl", "-D", tmp, "-m", "immediate", "stop"],
                capture_output=True,
                timeout=8,
            )
        if tmp.exists():
            shutil.rmtree(tmp)
    print(json.dumps(result, ensure_ascii=False))
