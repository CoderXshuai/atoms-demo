"""Atoms workbench control plane. No model keys or generated code run in this process on Vercel."""

import asyncio
import hashlib
import hmac
import json
import logging
import secrets
import threading
from contextlib import asynccontextmanager
from time import time
from typing import Literal

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError

from . import storage
from .config import Settings
from .db import Base, Progress, Project, Run, Version, database, uid
from .journal import TERMINAL, Journal, Stale, record, release

log = logging.getLogger("atoms")
KEY = "atoms_session"
TOPIC = "atoms-ready"


class Target(BaseModel):
    version: int = Field(ge=1)
    target: str = Field(min_length=1, max_length=100)
    label: str = Field(max_length=180)
    line: int = Field(default=0, ge=0, le=10000)
    col: int = Field(default=0, ge=0, le=45000)
    tag: str = Field(max_length=24)


class Operation(BaseModel):
    request_id: str = Field(min_length=8, max_length=64, pattern="^[a-zA-Z0-9_-]+$")
    text: str = Field(min_length=1, max_length=3200)
    mode: Literal["build", "plan", "demo", "restore"] = "build"
    restore: int | None = Field(default=None, ge=1)
    rules: str | None = Field(default=None, max_length=4600)
    selection: Target | None = None
    static: bool = False
    amend: bool = False


class Changes(BaseModel):
    rows: list[dict] = Field(max_length=500)
    rev: int = Field(ge=0)


def summary(p):
    return dict(id=p.id, title=p.title, active=p.active, version=p.version, updated=p.updated)


def events(db, rid, start=0):
    return [
        dict(seq=e.seq, actor=e.actor, kind=e.kind, message=e.message, created=e.created)
        for e in db.scalars(
            select(Progress)
            .where(Progress.run_id == rid, Progress.seq > start)
            .order_by(Progress.seq)
        )
    ]


def enqueue():
    from vercel.queue import ALL_DEPLOYMENTS
    from vercel.queue.sync import QueueClient

    try:
        QueueClient(region="iad1", deployment=ALL_DEPLOYMENTS).send(
            TOPIC, {"wake": True}, retention=1200
        )
        return True
    except Exception as exc:
        log.warning("Wake notification failed (%s), durable job retained", type(exc).__name__)
        return False


def create_app(config=None, *, start_worker=True):
    config = config or Settings()
    if config.hosted and not config.database_url:
        raise RuntimeError("Missing production database")
    sessions = database(config)
    journal = Journal(sessions, config)
    wake = threading.Event()
    stop = threading.Event()

    def loop():
        from .engine import Flow

        while not stop.is_set():
            try:
                item = journal.claim()
                if item:
                    Flow(config, journal, item).run()
                    continue
            except Exception as exc:
                log.warning("Local queue error (%s)", type(exc).__name__)
            wake.wait(5)
            wake.clear()

    @asynccontextmanager
    async def lifespan(app):
        if not config.hosted:
            Base.metadata.create_all(sessions.kw["bind"])
            if start_worker:
                threading.Thread(target=loop, daemon=True).start()
        yield
        stop.set()
        wake.set()
        sessions.kw["bind"].dispose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.sessions = sessions
    app.state.journal = journal

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if (
            request.method not in ("GET", "HEAD")
            and request.headers.get("x-atoms-client") != "workbench"
        ):
            return Response(status_code=403)
        if int(request.headers.get("content-length", "0") or "0") > (
            4070000 if request.url.path.startswith("/api/internal/") else 300000
        ):
            return Response(status_code=413)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def user(req: Request):
        token = req.cookies.get(KEY, "")
        if len(token) != 43:
            raise HTTPException(401, "请刷新工作台以建立会话。")
        return hashlib.sha256(token.encode()).hexdigest()

    auth = Depends(user)

    def project(db, pid, owner):
        p = db.get(Project, pid)
        if not p or p.owner != owner:
            raise HTTPException(404, "项目不存在或会话已过期。")
        return p

    @app.get("/api/session")
    def session(req: Request, response: Response):
        if len(req.cookies.get(KEY, "")) != 43:
            response.set_cookie(
                KEY,
                secrets.token_urlsafe(32),
                httponly=True,
                secure=config.secure_cookie,
                samesite="strict",
                max_age=30 * 86400,
                path="/",
            )
        return dict(
            ai=bool(config.worker_secret) if config.hosted else config.ai,
            cloud=config.hosted or config.cloud,
            hosted=config.hosted,
            database="PostgreSQL" if config.url.startswith("postgres") else "SQLite",
            hourly=config.max_runs_per_hour,
            daily=config.daily_budget,
        )

    @app.get("/api/projects")
    def projects(owner=auth):
        with sessions() as db:
            return [
                summary(p)
                for p in db.scalars(
                    select(Project)
                    .filter_by(owner=owner)
                    .order_by(Project.updated.desc())
                    .limit(80)
                )
            ]

    @app.get("/api/projects/{pid}")
    def detail(pid: str, owner=auth):
        with sessions() as db:
            p = project(db, pid, owner)
            runs = db.scalars(select(Run).filter_by(project_id=p.id).order_by(Run.created))
            history = [
                dict(
                    id=r.id,
                    ticket=r.ticket,
                    mode=r.mode,
                    text=r.text,
                    status=r.status,
                    repairs=r.repairs,
                    result=r.result,
                    base_version=r.base_version,
                    events=events(db, r.id),
                    created=r.created,
                )
                for r in runs
            ]
            versions = [
                dict(number=v.number, commit=v.commit, created=v.created, run_id=v.run_id)
                for v in db.scalars(
                    select(Version).filter_by(project_id=p.id).order_by(Version.number.desc())
                )
            ]
            return dict(**summary(p), runs=history, versions=versions)

    def submit(db, owner, pid, op):
        if not op.text.strip():
            raise HTTPException(422, "请输入需求。")
        if config.url.startswith("postgres"):
            db.execute(text("SELECT pg_advisory_xact_lock(741605)"))
        else:
            db.execute(text("BEGIN IMMEDIATE"))
        existing = db.scalar(select(Run).filter_by(owner=owner, request_id=op.request_id))
        if existing:
            if (pid and existing.project_id != pid) or existing.mode != op.mode:
                raise HTTPException(409, "请求编号已使用。")
            return dict(id=existing.project_id, run=existing.id)
        now = time()
        used = db.scalar(
            select(func.count())
            .select_from(Run)
            .where(Run.owner == owner, Run.created > now - 3600)
        )
        if used >= config.max_runs_per_hour:
            raise HTTPException(429, "本小时测试次数已用完，请稍后重试。")
        if config.hosted:
            used = db.scalar(select(func.count()).select_from(Run).where(Run.created > now - 86400))
            if used >= config.daily_budget:
                raise HTTPException(429, "今天的云端试用额度已满。")
        if pid:
            p = db.scalar(select(Project).filter_by(id=pid, owner=owner).with_for_update())
            if not p:
                raise HTTPException(404, "找不到项目。")
            if op.mode == "demo":
                raise HTTPException(422, "示例需要新建项目。")
        else:
            if op.restore or op.selection or op.amend:
                raise HTTPException(422, "需要一个已有项目。")
            title = (
                "Still · 专注计时器" if op.mode == "demo" else op.text.strip().splitlines()[0][:32]
            )
            p = Project(owner=owner, title=title)
            db.add(p)
            db.flush()
        if (op.mode == "restore") != bool(op.restore) or (
            op.restore and not db.get(Version, (p.id, op.restore))
        ):
            raise HTTPException(422, "未找到要恢复的版本。")
        if op.selection and (p.active or p.version != op.selection.version):
            raise HTTPException(409, "选中目标已过期，请重新点选。")
        scope = op.model_dump(exclude_none=True, exclude={"request_id", "text", "mode", "amend"})
        ticket = uid()
        prompt = op.text.strip()
        if op.amend:
            if not p.active or op.mode != "build":
                raise HTTPException(409, "任务已结束，请重新提交。")
            old = db.get(Run, p.active)
            if old.mode not in ("build", "plan"):
                raise HTTPException(409, "当前操作不能修订。")
            old.lease = None
            old.status = "superseded"
            old.expiry = 0
            record(db, old, "system", "superseded", "已按补充要求重排，旧执行失效。")
            ticket = old.ticket
            scope["prior"] = old.text[-3200:]
            p.active = None
        elif not p.active and pid:
            last = db.scalar(
                select(Run).filter_by(project_id=p.id).order_by(Run.created.desc()).limit(1)
            )
            if last and last.status in ("planned", "clarify", "failed") and op.mode == "build":
                scope["prior"] = last.text[-3200:]
                scope["previous_plan"] = last.result.get("plan")
                ticket = last.ticket
        r = Run(
            id=uid(),
            ticket=ticket,
            project_id=p.id,
            owner=owner,
            request_id=op.request_id,
            text=prompt,
            scope=scope,
            mode=op.mode,
            status="waiting" if p.active else "queued",
            base_version=p.version,
            seq=0,
        )
        db.add(r)
        db.flush()
        if not p.active:
            p.active = r.id
        p.revision += 1
        p.updated = now
        record(db, r, "system", "accepted", "需求已保存，等待执行。")
        return dict(id=p.id, run=r.id)

    def schedule(bg):
        if config.hosted:
            enqueue()
        else:
            wake.set()

    @app.post("/api/projects")
    @app.post("/api/projects/{pid}/operations")
    def create(op: Operation, bg: BackgroundTasks, pid: str | None = None, owner=auth):
        try:
            with sessions.begin() as db:
                result = submit(db, owner, pid, op)
        except IntegrityError as exc:
            raise HTTPException(409, "操作发生冲突，请刷新后重试。") from exc
        schedule(bg)
        return result

    @app.post("/api/runs/{rid}/cancel")
    def cancel(rid: str, bg: BackgroundTasks, owner=auth):
        with sessions.begin() as db:
            pid = db.scalar(select(Run.project_id).filter_by(id=rid, owner=owner))
            if not pid:
                raise HTTPException(404, "不可操作该任务。")
            p = db.scalar(select(Project).filter_by(id=pid).with_for_update())
            r = db.scalar(select(Run).filter_by(id=rid, owner=owner).with_for_update())
            if r.status not in TERMINAL:
                record(db, r, "system", "cancelled", "已停止，未采纳本轮结果。")
                release(db, p, r, "cancelled")
        schedule(bg)
        return {"ok": True}

    @app.get("/api/runs/{rid}/events")
    async def stream(rid: str, request: Request, after: int = 0, owner=auth):
        def read(cursor):
            with sessions() as db:
                r = db.get(Run, rid)
                if not r or r.owner != owner:
                    raise HTTPException(404, "找不到任务。")
                return r.status, events(db, rid, cursor)

        initial = await asyncio.to_thread(read, after)

        async def feed():
            cursor = after
            for n in range(28):
                if await request.is_disconnected():
                    return
                status, items = initial if not n else await asyncio.to_thread(read, cursor)
                if items or n == 0 or status in TERMINAL:
                    if items:
                        cursor = items[-1]["seq"]
                    data = json.dumps(dict(status=status, events=items), ensure_ascii=False)
                    yield f"id: {cursor}\ndata: {data}\n\n"
                elif n % 6 == 0:
                    yield ": ping\n\n"
                if status in TERMINAL:
                    return
                await asyncio.sleep(1.35)

        return StreamingResponse(
            feed(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
        )

    @app.get("/api/projects/{pid}/versions/{number}")
    def version(pid: str, number: int, download: bool = False, owner=auth):
        with sessions() as db:
            p = project(db, pid, owner)
            v = db.get(Version, (p.id, number))
            if not v:
                raise HTTPException(404, "未找到版本。")
            key = v.artifact
        parts = storage.unpack(storage.load(config, key))
        if download:
            return Response(
                parts["source.zip"],
                media_type="application/zip",
                headers={
                    "Content-Disposition": f'attachment; filename="atoms-{pid[:8]}-v{number}.zip"'
                },
            )
        return dict(
            number=number, files=storage.sources(parts), html=parts["preview.html"].decode("utf8")
        )

    @app.get("/api/runs/{rid}/draft")
    def candidate(rid: str, owner=auth):
        with sessions() as db:
            r = db.get(Run, rid)
            if (
                not r
                or r.owner != owner
                or not r.result.get("draft")
                or r.status in ("superseded", "cancelled")
            ):
                raise HTTPException(404, "找不到可用草稿。")
            key = r.result["draft"]
        parts = storage.unpack(storage.load(config, key))
        return dict(
            number=0, files=storage.sources(parts), html=parts["preview.html"].decode("utf8")
        )

    @app.get("/api/projects/{pid}/records")
    def records(pid: str, number: int, owner=auth):
        with sessions() as db:
            p = project(db, pid, owner)
            if p.version != number:
                return dict(rows=[], rev=-1)
            return dict(rows=p.records, rev=p.data_rev)

    @app.put("/api/projects/{pid}/records")
    def save(pid: str, number: int, changes: Changes, owner=auth):
        from .validation import validate

        with sessions.begin() as db:
            p = project(db, pid, owner)
            current = db.get(Version, (p.id, p.version))
            if not current or p.version != number:
                raise HTTPException(409, "历史版本只读。")
            if not validate(changes.rows, current.schema_spec["fields"]):
                raise HTTPException(422, "记录不符合数据模型。")
            saved = db.execute(
                update(Project)
                .where(
                    Project.id == pid, Project.version == number, Project.data_rev == changes.rev
                )
                .values(records=changes.rows, data_rev=changes.rev + 1)
            )
            if not saved.rowcount:
                raise HTTPException(409, "数据已更新，请刷新预览。")
        return dict(rows=changes.rows, rev=changes.rev + 1)

    @app.post("/api/internal/{action}")
    def internal(action: str, req: Request, body: dict):
        if (
            not config.hosted
            or not config.worker_secret
            or not hmac.compare_digest(
                "Bearer " + config.worker_secret.get_secret_value().strip(),
                req.headers.get("authorization", ""),
            )
        ):
            raise HTTPException(404)
        try:
            if action == "init":
                from alembic import command
                from alembic.config import Config

                from .config import BASE

                cfg = Config(str(BASE / "alembic.ini"))
                cfg.set_main_option("script_location", str(BASE / "migrations"))
                command.upgrade(cfg, "head")
                return dict(ready=True)
            if action == "notify":
                return {"sent": enqueue()}
            if action == "wake":
                from .worker import notified

                return {"wake": notified(config)}
            if action == "claim":
                return journal.claim()
            if action == "fetch":
                return {"payload": journal.fetch(**body)}
            if action == "update":
                journal.update(**body)
                return dict(saved=True)
        except Stale as exc:
            raise HTTPException(409, "stale") from exc
        raise HTTPException(404)

    return app


app = create_app()
