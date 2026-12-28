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


def run(data, api, command):
    rows = []
    ui = []
    for c in data["cases"]:
        kind = c.get("kind", "browser")
        if kind == "browser":
            ui.append(c)
            continue
        actual = ""
        try:
            if kind == "collection":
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
        except Exception as exc:
            actual = str(exc)[:120] or type(exc).__name__
        passed = actual == c["expected"]
        rows.append(
            dict(
                title=c["title"],
                actual=actual,
                expected=c["expected"],
                passed=passed,
                category="pass" if passed else "business",
            )
        )
    if ui:
        # Allow the browser scenarios to bootstrap their own clean fixtures.
        if any(c.get("kind") == "commerce" for c in data["cases"]):
            with psycopg.connect() as db:
                db.execute(
                    "truncate accounts,products cascade; alter sequence products_id_seq restart with 1;"
                )
        html = data["html"].replace(
            "default-src 'none';", "default-src 'none';connect-src 'self';", 1
        )
        # All generic scenarios start from the same migrated database.
        # The two reference role steps share one explicit commerce fixture.
        reset = any(c.get("kind") == "collection" for c in data["cases"])
        for group in [[c] for c in ui] if reset else [ui]:
            if reset:
                with psycopg.connect() as db:
                    db.execute("truncate entries restart identity cascade")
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
