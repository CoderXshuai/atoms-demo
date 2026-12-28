import json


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
