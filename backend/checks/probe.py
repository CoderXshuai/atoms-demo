"""Read only QA observations. The tested application is reached via HTTP, never imported."""

import json
import secrets
from concurrent.futures import ThreadPoolExecutor

import psycopg


def collection(api):
    with psycopg.connect() as db:
        db.read_only = True
        name = "qa-" + secrets.token_hex(4)
        item = api("entries", "POST", {"title": name, "notes": "A", "done": False})["data"]
        key = item["id"]
        path = f"entries/{key}"
        assert item in api("entries")["data"], "insert"
        updated = api(path, "PUT", {"title": name, "notes": "B", "done": True})["data"]
        assert updated["done"] and updated["notes"] == "B", "update"
        assert db.execute(
            "SELECT title,notes,done FROM entries WHERE id=%s", (key,)
        ).fetchone() == (name, "B", True), "stored update"
        assert api(path, "DELETE")["code"] in (200, 204), "delete"
        assert not db.execute("SELECT 1 FROM entries WHERE id=%s", (key,)).fetchone(), (
            "stored delete: after DELETE success another PostgreSQL connection still sees this record. Commit the transaction before returning HTTP success."
        )
    return "ok"


def commerce(api):
    def credentials(n):
        return dict(name=n, password=secrets.token_hex(10))

    def post(path, data, token=None):
        return api(path, "POST", data, token)

    def register(name):
        body = credentials(name)
        result = post("signup", body)
        assert result["code"] == 201, "signup"
        return result["data"]["token"]

    admin = register("Manager")
    buyer = register("Buyer")
    other = register("Buyer2")
    p = dict(title="Mug", price=1299, sku="M01", units=1)
    assert api("products")["code"] == 401 and post("products", p, buyer)["code"] == 403, "roles"
    assert post("products", p, admin)["code"] == 201, "product"
    assert post("products", p, admin)["code"] == 409, "duplicate SKU"
    assert post("products", dict(p, sku="M02", units=0), admin)["code"] == 201, "second product"

    def checkout(key, items):
        return post(
            "orders",
            dict(
                request_id="checkout-" + key,
                items=[dict(product_id=i, quantity=n) for i, n in items],
            ),
            buyer,
        )

    def observe():
        with psycopg.connect() as conn:
            conn.read_only = True
            return conn.execute(
                "select units,(select count(*) from orders),(select count(*) from order_lines) from inventory where product_id=1"
            ).fetchone()

    assert checkout("multi", [(1, 1), (2, 1)])["code"] == 409 and observe() == (1, 0, 0), "rollback"
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda k: checkout(k, [(1, 1)]), ["a", "b"]))
    assert sorted(i["code"] for i in results) == [200, 409] and observe() == (0, 1, 1), (
        "concurrent stock"
    )
    hit = next(i for i, r in enumerate(results) if r["code"] == 200)
    order = results[hit]["data"]
    assert order["amount"] == 1299, "total"
    assert checkout("ab"[hit], [(1, 1)])["data"] == order and observe() == (0, 1, 1), "replay"
    assert checkout("ab"[hit], [(1, 2)])["code"] == 409, "different replay"
    assert api("orders", token=other)["data"] == [], "buyer isolation"
    path = f"orders/{order['id']}/cancel"
    assert post(path, {}, other)["code"] == 404, "ownership"
    assert (
        api("sales", token=admin)["data"]["total"] == 1299
        and api("sales", token=buyer)["code"] == 403
    ), "sales"
    for _ in range(2):
        assert post(path, {}, buyer)["data"]["status"] == "cancelled" and observe() == (1, 1, 1), (
            "cancel"
        )
    assert api("sales", token=admin)["data"]["total"] == 0, "cancelled revenue"
    return "16/16"


class ReferenceErrorQA(ValueError):
    """A broken observation does not justify changing the application."""


def scenario(case, api, observations=None):
    import re
    from threading import Barrier

    from psycopg import sql

    actual = []
    responses = []
    sessions = {}

    def resource(match):
        index, field = int(match[1]), match[2]
        if not 0 < index <= len(responses) or re.search(
            r"token|password|secret|authorization|cookie|api_?key", field, re.I
        ):
            raise ValueError("Invalid resource reference")
        value = responses[index - 1][field]
        if type(value) not in (str, int) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", str(value)):
            raise ValueError("Invalid resource reference")
        return value

    def payload(obj):
        if isinstance(obj, dict):
            return {k: payload(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [payload(v) for v in obj]
        if isinstance(obj, str) and (ref := re.fullmatch(r"\$(\d+)\.(\w+)", obj)):
            # Preserve JSON type. A numeric foreign key cannot be sent as a string.
            return resource(ref)
        return obj

    def identity(ref):
        if not ref:
            return None
        if not re.fullmatch(
            r"\$[1-9]\d?\.(?:[a-zA-Z_]\w*\.){0,2}(?:token|access_token|accessToken)", ref
        ):
            raise ValueError("Invalid identity reference")
        num, *fields = ref[1:].split(".")
        obj = responses[int(num) - 1]
        for field in fields:
            obj = obj[field]
        if not isinstance(obj, str) or not re.fullmatch(r"[\x21-\x7e]{1,1024}", obj):
            raise ValueError("Invalid session response")
        return obj

    assertions = json.loads(case["expected"])

    def identifier(arg, before):
        if not isinstance(arg, str) or not re.match(r"^\$\d+\.", arg):
            return arg
        ref = re.fullmatch(r"\$(\d+)\.([A-Za-z_]\w*)", arg)
        if (
            not ref
            or int(ref[1]) >= before
            or not re.fullmatch(r"(?:[a-zA-Z_]\w*_)?(?:id|uuid)|[a-z]\w*Id", ref[2])
        ):
            raise ReferenceErrorQA("无效的资源编号引用")
        try:
            return resource(ref)
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise ReferenceErrorQA("未能从先前响应读取资源编号") from exc

    for req in case["requests"]:
        path = re.sub(r"\$(\d+)\.(\w+)", lambda m: str(resource(m)), req["path"])

        def send(index=0, path=path, req=req):
            body = req["body"]
            ref = req.get("bearer_from")
            if index:
                ref = req.get("concurrent_bearer_from") or ref
                if req.get("concurrent_body") is not None:
                    body = req["concurrent_body"]
            body = payload(body)
            token = identity(ref)
            if getattr(api, "session_aware", False):
                actor = req.get("actor") or "default"
                if index:
                    actor = req.get("concurrent_actor") or actor
                jar = sessions.setdefault(actor, [])
                return api(
                    path, req["method"], body, token, jar=jar.copy() if req["parallel"] else jar
                )
            if token:
                return api(path, req["method"], body, token)
            return api(path, req["method"], body)

        if req["parallel"]:
            barrier = Barrier(2, timeout=8)

            def start(_, barrier=barrier, send=send):
                barrier.wait()
                return send(_)

            with ThreadPoolExecutor(max_workers=2) as pool:
                replies = sorted(pool.map(start, range(2)), key=lambda x: x["code"])
        else:
            replies = [send()]
        row = {"status": [r["code"] for r in replies]}
        value = replies[0]["data"]
        responses.append(value)
        if req["field"]:
            row["field"] = req["field"]
            try:
                for part in req["field"].split("."):
                    if isinstance(value, list) and part == "length":
                        value = len(value)
                    else:
                        value = value[int(part)] if isinstance(value, list) else value[part]
                if isinstance(value, (list, dict)) and re.search(
                    r'"[^"]*(?:token|password|secret|authorization)[^"]*"\s*:',
                    json.dumps(value),
                    re.I,
                ):
                    raise ValueError("Do not record session credentials")
                row["value"] = value
            except (KeyError, IndexError, TypeError, ValueError):
                row["missing"] = True
            expected = assertions[len(actual)].get("value")
            if "value" in row and isinstance(expected, str) and re.match(r"^\$\d+\.", expected):
                required = identifier(expected, len(responses))
                # Only canonicalize after comparing the real value AND JSON type.
                if type(required) is type(value) and required == value:
                    row["value"] = expected
                    if observations is not None:
                        observations.append(
                            f"第 {len(responses)} 步回读的资源编号与 {expected} 一致"
                        )
                else:
                    row["referenceMismatch"] = True
        actual.append(row)
    if case["queries"]:
        with psycopg.connect() as db:
            db.read_only = True
            for query in case["queries"]:
                stmt = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(query["table"]))
                where = {k: identifier(v, len(responses) + 1) for k, v in query["where"].items()}
                if where:
                    stmt += sql.SQL(" WHERE ") + sql.SQL(" AND ").join(
                        sql.SQL("{} IS NOT DISTINCT FROM %s").format(sql.Identifier(key))
                        for key in where
                    )
                count = db.execute(stmt, list(where.values())).fetchone()[0]
                actual.append({"table": query["table"], "count": count})
    return json.dumps(actual, ensure_ascii=False, separators=(",", ":"))[:3100]


def initial_state(command):
    # Copy only synthetic fixtures from the newly migrated QA database.
    # Neither the stable database nor the runtime's credentials enter these snapshots.
    import os
    from pathlib import Path

    from psycopg import sql

    pg = Path(os.environ["ATOMS_LIB"]) / "pgserver/pginstall/bin"
    with psycopg.connect() as db:
        tables = [
            sql.Identifier(t[0])
            for t in db.execute(
                "select tablename from pg_tables where schemaname='public' and tablename <> 'alembic_version'"
            )
        ]
    if not tables:
        return lambda: None
    seed = command(
        pg / "pg_dump",
        "-Fc",
        "--data-only",
        "--exclude-table=public.alembic_version",
        "--no-owner",
        "--no-privileges",
        "app",
    )

    def restore():
        with psycopg.connect() as db:
            db.execute(
                sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(sql.SQL(",").join(tables))
            )
        command(
            pg / "pg_restore",
            "--data-only",
            "--disable-triggers",
            "--no-owner",
            "-d",
            "app",
            "-e",
            stdin=seed,
        )

    return restore


def read_counts(filters):
    from psycopg import sql

    if not 1 <= len(filters) <= 4:
        raise ValueError("Invalid observation batch")
    statements, params = [], []
    for table, where in filters:
        stmt = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
        if where:
            stmt += sql.SQL(" WHERE ") + sql.SQL(" AND ").join(
                sql.SQL("{} IS NOT DISTINCT FROM %s").format(sql.Identifier(k)) for k in where
            )
            params.extend(where.values())
        statements.append(sql.SQL("({})").format(stmt))
    with psycopg.connect() as db:
        db.read_only = True
        db.execute("SET LOCAL statement_timeout = '2s'")
        return db.execute(sql.SQL("SELECT ") + sql.SQL(", ").join(statements), params).fetchone()


def row_count(table, where):
    return read_counts([(table, where)])[0]


def matches_scenario(case, actual):
    """Keep raw observations for the report. Only a declared rejection message is semantic."""
    import re

    if not any(step.get("readAs") == "validation" for step in case["requests"]):
        return actual == case["expected"]
    try:
        rows = json.loads(actual)
        expected = json.loads(case["expected"])
        if not isinstance(rows, list) or len(rows) != len(expected):
            return False
        for i, step in enumerate(case["requests"]):
            if step.get("readAs") != "validation":
                continue
            text = rows[i].get("value")
            if (
                rows[i].get("status") not in ([400], [422])
                or not isinstance(text, str)
                or text.strip().casefold() in {"error", "错误", "错误提示", "nonempty"}
                or not re.search(
                    r"请输入|请选择|请填写|不能为空|不得|不能|必须|不允许|无效|不合法|有误|不正确|不支持|超出|invalid|required|must be|not allowed",
                    text,
                    re.I,
                )
            ):
                return False
            rows[i]["value"] = expected[i]["value"]
        return json.dumps(rows, ensure_ascii=False, separators=(",", ":")) == case["expected"]
    except (ValueError, KeyError, AttributeError, IndexError, TypeError):
        return False


def run(data, api, command):
    rows = []
    ui = []
    paired = any(c.get("kind") == "commerce" for c in data["cases"])
    restore = initial_state(command)
    for c in data["cases"]:
        kind = c.get("kind", "browser")
        if kind == "browser":
            ui.append(c)
            continue
        actual = ""
        if kind in ("scenario", "collection", "commerce", "script"):
            restore()
        if kind == "script":
            from qa_script import Runner

            try:
                runner = Runner(c, api, row_count, read_counts)
                actual, category = runner.run()
                events = runner.events
            except Exception as exc:
                actual, category, events = type(exc).__name__, "evidence", []
            rows.append(
                dict(
                    title=c["title"],
                    expected=c["expected"],
                    actual=actual,
                    category=category,
                    passed=category == "pass" and actual == c["expected"],
                    observations=events[:64],
                )
            )
            continue
        events = []
        category = "business"
        try:
            if kind == "scenario":
                actual = scenario(c, api, events)
            elif kind == "collection":
                actual = collection(api)
            elif kind == "commerce":
                actual = commerce(api)
            elif kind == "http":
                r = api(**c["request"])
                value = r
                for k in c.get("field", "code").split("."):
                    value = value[int(k)] if isinstance(value, list) else value[k]
                actual = str(value)
            elif kind == "rows":
                from psycopg import sql

                with psycopg.connect() as db:
                    db.read_only = True
                    actual = str(
                        db.execute(
                            sql.SQL("select count(*) from {}").format(sql.Identifier(c["table"]))
                        ).fetchone()[0]
                    )
            elif kind == "health":
                actual = "ok" if api("health")["data"]["ok"] else "offline"
            else:
                raise ValueError("unknown test")
        except ReferenceErrorQA as exc:
            actual, category = str(exc), "evidence"
        except Exception as exc:
            actual = str(exc)[:120] or type(exc).__name__
        passed = matches_scenario(c, actual) if kind == "scenario" else actual == c["expected"]
        rows.append(
            dict(
                title=c["title"],
                actual=actual,
                expected=c["expected"],
                passed=passed,
                category="pass" if passed else category,
                observations=events,
            )
        )
    if ui:
        html = data["html"].replace(
            "default-src 'none';", "default-src 'none';connect-src 'self';", 1
        )
        # All generic scenarios start from the same migrated database.
        # The two reference role steps share one explicit commerce fixture.
        for group in [ui] if paired else [[c] for c in ui]:
            restore()
            result = command(
                "node",
                "checks/browser.mjs",
                stdin=json.dumps(
                    {"html": html, "cases": group, "bindings": data.get("bindings", {})}
                ).encode(),
                timeout=120,
            )
            rows.extend(json.loads(result))
    by_name = {r["title"]: r for r in rows}
    return {"checks": [by_name[c["title"]] for c in data["cases"]]}
