"""Private, per-project database checkpoints. The VM holds no durable state."""

import base64
from hashlib import sha256
from time import time
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, text

from . import executor, storage
from .db import Instance, PreviewSession, Project, Run, Version, uid
from .runtime import BuildError, ExecutionError


class RequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(pattern=r"^[a-zA-Z0-9_-][a-zA-Z0-9_/?=&%.,:+-]{0,600}$")
    reads: list[Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-][a-zA-Z0-9_/?=&%.,:+-]{0,600}$")]] = (
        Field(default_factory=list, max_length=4)
    )
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    token: str | None = Field(None, max_length=1024)
    body: dict | list | None = None
    draft: str | None = Field(None, pattern="^[0-9a-f]{32}$")
    previewSession: str | None = Field(None, pattern="^[0-9a-f]{32}$")
    previewRevision: str | None = Field(None, pattern="^[0-9a-f]{32}$")


def save_data(config, snapshot):
    key = uid()
    data = base64.b64decode(snapshot, validate=True)
    if not data.startswith(b"PGDMP") or len(data) > 2200000:
        raise ExecutionError("业务数据库快照无效。")
    if config.hosted:
        from vercel.api import session
        from vercel.blob.sync import put_blob

        with session():
            put_blob(
                "data/" + key + ".pg",
                data,
                access="private",
                content_type="application/octet-stream",
            )
    else:
        folder = config.data_dir / "data"
        folder.mkdir(exist_ok=True)
        (folder / (key + ".pg")).write_bytes(data)
    return key


def read_data(config, key):
    if not key:
        return None
    if config.hosted:
        from vercel.api import session
        from vercel.blob.sync import get_blob

        with session():
            data = get_blob("data/" + key + ".pg", access="private").body
    else:
        data = (config.data_dir / "data" / (key + ".pg")).read_bytes()
    return base64.b64encode(data).decode("ascii")


def instance(db, key):
    row = db.scalar(select(Instance).filter_by(key=key).with_for_update())
    if row is None:
        row = Instance(key=key)
        db.add(row)
        db.flush()
    return row


def upgrade(db, config, p, artifact, files, restore=False):
    current = instance(db, p.id)
    previous = current.tables
    vm = {}
    result = executor.execute(
        config,
        files,
        "upgrade",
        snapshot=read_data(config, current.data_ref),
        baseline=previous,
        restore=restore,
        retain=vm,
    )
    current.data_ref = save_data(config, result["snapshot"])
    current.tables = result["schema"]
    current.vm = vm.get("vm")
    current.artifact = artifact
    current.updated = time()
    return {
        "tables": list(current.tables),
        "elapsed": result["elapsed"],
        "revision": current.writes,
        "preservedRows": result.get("preservedRows"),
        "verifiedTables": result.get("verifiedTables", []),
    }


def invoke(sessions, config, pid, owner, number, body):
    if (body.reads and body.method != "GET") or any(
        ".." in k or "//" in k for k in [body.path, *body.reads]
    ):
        raise HTTPException(400, "无效路径")
    with sessions.begin() as db:
        # Reads and writes share the same lock as promotion. A result from an
        # old VM can never restore a stale database after the pointer moves.
        if config.url.startswith("sqlite"):
            db.execute(text("BEGIN IMMEDIATE"))
        p = db.scalar(select(Project).filter_by(id=pid, owner=owner).with_for_update())
        if not p:
            raise HTTPException(404, "找不到项目")
        if number:
            v = db.get(Version, (p.id, number))
            if not v or not v.schema_spec.get("studio"):
                raise HTTPException(404, "找不到应用")
            key = v.artifact
            ikey = p.id if number == p.version else "history-" + key
        else:
            r = db.scalar(select(Run).filter_by(project_id=p.id, id=body.draft, owner=owner))
            if (
                not r
                or r.status in ("superseded", "cancelled")
                or not (r.result.get("draft") or r.result.get("stagePreview"))
            ):
                raise HTTPException(404, "找不到草稿")
            key = r.result.get("draft") or r.result["stagePreview"]
            if body.previewRevision and key != body.previewRevision:
                raise HTTPException(409, "阶段已更新，请切换到最新预览。")
            ikey = "draft-" + key
        current = instance(db, ikey)
        if current.artifact and current.artifact != key:
            raise HTTPException(409, "请刷新项目版本")
        if current.calls > 2400 and config.hosted:
            raise HTTPException(429, "预览调用次数已达上限")
        vm = {"vm": current.vm}
        files = storage.sources(storage.unpack(storage.load(config, key)))
        if "project.json" not in files:
            raise HTTPException(409, "应用格式错误")
        # The untrusted iframe never receives session credentials or platform cookies.
        sid = sha256(f"{owner}/{ikey}/{key}/{body.previewSession}".encode()).hexdigest()
        session = db.get(PreviewSession, sid) if body.previewSession else None
        cookies = session.jar if session and session.expires > time() else []
        try:
            result = executor.execute(
                config,
                files,
                "invoke",
                retain=vm,
                snapshot=read_data(config, current.data_ref),
                request=body.model_dump(
                    exclude={"draft", "reads", "previewRevision", "previewSession"}
                ),
                cookies=cookies,
                reads=body.reads,
            )
        except (BuildError, ExecutionError) as exc:
            raise HTTPException(503, "应用服务正在恢复，请稍后再试") from exc
        if body.previewSession:
            jar = result.pop("cookies", [])
            if jar:
                db.merge(PreviewSession(key=sid, jar=jar, expires=time() + 43200))
            elif session:
                db.delete(session)
            if current.calls % 20 == 0:
                db.execute(delete(PreviewSession).where(PreviewSession.expires < time()))
        if result.get("snapshot"):
            current.data_ref = save_data(config, result["snapshot"])
            current.writes += 1
        current.calls += 1 + len(body.reads)
        current.artifact = key
        current.vm = vm.get("vm")
        current.updated = time()
        return {
            "code": result["code"],
            "reads": result.get("reads", []),
            "data": result["data"],
            "revision": current.writes,
            "elapsed": result["elapsed"],
        }
