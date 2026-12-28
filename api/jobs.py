"""Private Vercel queue delivery. A signed wakeup carries no project or user data."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import asyncio
import re
import threading

from fastapi import FastAPI, Request, Response
from vercel.queue import SanitizedName
from vercel.queue.sync import QueueClient, subscribe

from app.delivery import advance_one, diagnostic, valid
from app.main import app as control

app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
binding = threading.Lock()
subscribers = {}


def consume(payload: dict[str, object]) -> None:
    journal = control.state.journal
    if not valid(journal.config, payload):
        raise ValueError("Untrusted delivery")
    advance_one(journal)


@app.post("/{path:path}")
async def accept(request: Request, path: str):
    group = request.headers.get("ce-vqsconsumergroup", "")
    if request.headers.get("ce-vqsqueuename") != "atoms-stages" or not re.fullmatch(
        "[A-Za-z0-9_-]{1,256}", group
    ):
        return Response(status_code=404)
    with binding:
        if group not in subscribers:
            if len(subscribers) >= 3:
                return Response(status_code=403)
            # Vercel already encoded the function path on the wire.
            subscribers[group] = subscribe(
                consume, topic="atoms-stages", consumer_group=SanitizedName(group)
            )
    body = await request.body()
    try:
        await asyncio.to_thread(
            QueueClient(region="iad1").accept_and_handle,
            body,
            dict(request.headers),
            lease_duration=300,
        )
    except Exception as exc:
        await asyncio.to_thread(diagnostic, control.state.journal, exc)
        raise
    return Response(status_code=204)
