"""Every notification may arrive more than once. Only the SQL lease grants ownership."""

import hmac
import secrets
import time

from sqlalchemy import select

from .db import Run
from .engine import Flow


def diagnostic(journal, exc):
    # Store only the name of the failing operation. Never persist request headers or a traceback.
    import traceback

    from .journal import record

    where = " / ".join(
        x.name + "@" + str(x.lineno) for x in traceback.extract_tb(exc.__traceback__)[-4:]
    )
    with journal.sessions.begin() as db:
        r = db.scalar(
            select(Run).filter_by(status="queued").order_by(Run.created).limit(1).with_for_update()
        )
        if r and r.seq < 90:
            record(
                db,
                r,
                "system",
                "delivery_error",
                "云端调度将重试 · " + type(exc).__name__ + " · " + where,
            )


def sign(cfg, nonce):
    key = cfg.worker_secret or cfg.openai_api_key
    if not key:
        raise ValueError("Missing queue signing secret")
    return hmac.digest(
        key.get_secret_value().strip().encode(), ("queue:" + nonce).encode(), "sha256"
    ).hex()


def valid(cfg, payload):
    nonce = payload.get("nonce")
    return (
        isinstance(nonce, str)
        and len(nonce) == 32
        and hmac.compare_digest(sign(cfg, nonce), str(payload.get("proof", "")))
    )


def send(topic, delay=0, identity=None):
    from vercel.queue import ALL_DEPLOYMENTS
    from vercel.queue.sync import QueueClient

    from .config import Settings

    args = {"region": "iad1"}
    if topic == "atoms-ready":
        args["deployment"] = ALL_DEPLOYMENTS
    nonce = secrets.token_hex(16)
    payload = (
        {"nonce": nonce, "proof": sign(Settings(), nonce)}
        if topic == "atoms-stages"
        else {"wake": True}
    )
    QueueClient(**args).send(
        topic, payload, retention=3600, delay=delay or None, idempotency_key=identity
    )


def schedule(journal):
    config = journal.config
    # Wake the optional local model delegate as well as the independent cloud consumer.
    send("atoms-stages")
    if not config.ai and config.worker_secret:
        send("atoms-ready")


def advance_one(journal):
    config = journal.config
    job = journal.claim(None if config.ai else "native")
    if not job:
        return
    # If the function disappears, a delayed signal reclaims the expired lease.
    send("atoms-stages", delay=495, identity=job["lease"])
    Flow(config, journal, job).run()
    with journal.sessions() as db:
        row = db.get(Run, job["id"])
        again = db.scalar(select(Run.id).filter_by(status="queued").limit(1))
        if row.lease:
            send("atoms-stages", delay=max(10, int(row.expiry - time.time() + 8)))
    if again:
        schedule(journal)
