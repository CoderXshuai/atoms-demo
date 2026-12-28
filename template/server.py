"""Stand-alone application API. Only the compiled assets are served."""

import json
import os
import sqlite3
import sys
from contextlib import closing
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent


def validate(rows, fields):
    if not isinstance(rows, list) or len(rows) > 500:
        return False
    ids = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) - set(fields) - {"id"}:
            return False
        if not isinstance(row.get("id"), str) or not row["id"] or row["id"] in ids:
            return False
        if any(type(v) not in (int, float, str, bool, type(None)) for v in row.values()):
            return False
        ids.add(row["id"])
    try:
        return len(json.dumps(rows, allow_nan=False).encode()) <= 180000
    except (ValueError, OverflowError):
        return False


def records(path, data=None):
    model = json.loads((ROOT / "model.json").read_text(encoding="utf8"))
    key = model["entity"]
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript((ROOT / "migrations/001.sql").read_text(encoding="utf8"))
        db.execute("INSERT OR IGNORE INTO documents VALUES (?,0,'[]')", (key,))
        if data is not None:
            if not isinstance(data, dict) or not validate(data.get("rows"), model["fields"]):
                return 422, {"error": "Invalid records"}
            sql = (
                "UPDATE documents SET revision=revision+1,payload=? WHERE dataset=? AND revision=?"
            )
            if db.execute(sql, (json.dumps(data["rows"]), key, data.get("rev"))).rowcount != 1:
                return 409, {"error": "Reload the latest revision"}
        rev, rows = db.execute(
            "SELECT revision,payload FROM documents WHERE dataset=?", (key,)
        ).fetchone()
        return 200, {"rows": json.loads(rows), "rev": rev}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "dist"), **kwargs)

    def send_json(self, data=None):
        status, obj = records(os.getenv("APP_DB", "records.sqlite3"), data)
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if urlsplit(self.path).path == "/api/records":
            return self.send_json()
        super().do_GET()

    def do_PUT(self):
        n = int(self.headers.get("Content-Length", "0"))
        if (
            self.path != "/api/records"
            or not 0 < n <= 200000
            or self.headers.get_content_type() != "application/json"
        ):
            return self.send_error(400)
        try:
            self.send_json(json.loads(self.rfile.read(n)))
        except (ValueError, TypeError, sqlite3.Error):
            self.send_error(400)


if __name__ == "__main__":
    if "--check" in sys.argv:
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            file = Path(td) / "check.db"
            row = {"id": "accepted"}
            assert records(file)[1] == {"rows": [], "rev": 0}
            assert records(file, {"rows": [row], "rev": 0})[0] == 200
            assert records(file, {"rows": [], "rev": 0})[0] == 409
            assert records(file)[1]["rows"] == [row]
    else:
        ThreadingHTTPServer(("127.0.0.1", int(os.getenv("PORT", "8080"))), Handler).serve_forever()
