"""Control plane. Application code runs only in the isolated project environment."""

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
from pydantic import AliasChoices, BaseModel, Field
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from . import meter, observations, storage
from .config import Settings
from .db import (
    Assignment,
    Base,
    Candidate,
    Input,
    Instance,
    PreferenceRevision,
    Preferences,
    Progress,
    Project,
    Run,
    Ticket,
    Version,
    database,
    uid,
)
from .instances import RequestBody, invoke
from .journal import TERMINAL, Journal, Stale, enqueue_run, public_status, record, release

log = logging.getLogger("atoms")
KEY = "atoms_session"
TOPIC = "atoms-ready"


class Target(BaseModel):
    ui_id: str | None = Field(None, pattern="^ui-[a-f0-9]{16}$")
    record_id: str | None = Field(None, pattern="^[a-zA-Z0-9_-]{1,64}$")
    file: str = Field(default="src/App.tsx", max_length=178)
    count: int = Field(default=1, ge=1, le=2000)
    all_instances: bool = False
    font_size: int | None = Field(None, ge=9, le=120)
    replacement: str | None = Field(None, max_length=150)
    color: str | None = Field(None, pattern="^#[0-9a-fA-F]{6}$")
    version: int = Field(ge=1)
    target: str = Field(min_length=1, max_length=100)
    label: str = Field(max_length=180)
    line: int = Field(default=0, ge=0, le=10000)
    col: int = Field(default=0, ge=0, le=45000)
    tag: str = Field(max_length=24)


class Action(BaseModel):
    request_id: str = Field(
        min_length=8,
        max_length=64,
        pattern="^[a-zA-Z0-9_-]+$",
        validation_alias=AliasChoices("request_id", "requestId"),
    )
    base_version: int | None = Field(
        None, ge=0, validation_alias=AliasChoices("base_version", "baseVersionId")
    )


class Reply(Action):
    text: str = Field(default="", max_length=3200)
    candidate: str | None = Field(None, pattern="^[a-f0-9]{32}$")
    approve: bool | None = None


class Restore(Action):
    restore: int = Field(ge=1, validation_alias=AliasChoices("restore", "version", "versionId"))


class Operation(Action):
    ticket: str | None = Field(
        None, pattern="^[a-f0-9]{32}$", validation_alias=AliasChoices("ticket", "ticketId")
    )
    text: str = Field(min_length=1, max_length=3200)
    mode: Literal["build", "plan", "demo", "restore", "store"] = "build"
    restore: int | None = Field(default=None, ge=1)
    rules: str | None = Field(default=None, max_length=4600)
    selection: Target | None = None
    static: bool = False
    amend: bool = False
    supplement: bool = False


class Defaults(BaseModel):
    rules: str = Field(max_length=1600)


class Changes(BaseModel):
    rows: list[dict] = Field(max_length=500)
    rev: int = Field(ge=0)


def summary(p):
    return dict(id=p.id, title=p.title, active=p.active, version=p.version, updated=p.updated)


def receipt(run, key):
    return dict(id=run.project_id, run=run.id, operationId=key, runId=run.id, ticketId=run.ticket)


def events(db, rid, start=0):
    return [
        dict(
            seq=e.seq,
            actor=meter.actor_name(e.actor),
            kind=e.kind,
            message=e.message,
            created=e.created,
        )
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

    def verify_code(req: Request):
        secret = config.demo_access_key
        key = secret.get_secret_value().strip() if secret else ""
        if not key:
            raise HTTPException(503, "工作台尚未配置体验码，请联系管理员。")
        scheme, _, token = req.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(token.encode(), key.encode()):
            raise HTTPException(
                401,
                "体验码无效，请重新输入。",
                headers={"WWW-Authenticate": 'Bearer realm="atoms-demo"'},
            )

    def task_user(req: Request, owner=auth):
        verify_code(req)
        return owner

    task_auth = Depends(task_user)

    def project(db, pid, owner):
        p = db.get(Project, pid)
        if not p or p.owner != owner:
            raise HTTPException(404, "项目不存在或会话已过期。")
        return p

    @app.post("/api/session")
    def enter(req: Request, response: Response):
        verify_code(req)
        return session(req, response)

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
            ai=config.ai or bool(config.hosted and config.worker_secret),
            cloud=config.hosted or config.cloud,
            hosted=config.hosted,
            official=bool(config.hosted and config.ai),
            database="PostgreSQL" if config.url.startswith("postgres") else "SQLite",
        )

    @app.get("/api/preferences")
    def preferences(owner=auth):
        with sessions() as db:
            row = db.get(Preferences, owner)
            return {"rules": row.rules if row else ""}

    @app.get("/api/preferences/history")
    def preference_history(owner=auth):
        with sessions() as db:
            rows = db.scalars(
                select(PreferenceRevision)
                .filter_by(owner=owner)
                .order_by(PreferenceRevision.revision.desc())
                .limit(30)
            )
            return [
                dict(revision=row.revision, rules=row.rules, created=row.created) for row in rows
            ]

    @app.put("/api/preferences")
    def set_preferences(data: Defaults, owner=auth):
        with sessions.begin() as db:
            if config.url.startswith("sqlite"):
                db.execute(text("BEGIN IMMEDIATE"))
            else:
                db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:owner))"), {"owner": owner})
            latest = db.scalar(
                select(PreferenceRevision)
                .filter_by(owner=owner)
                .order_by(PreferenceRevision.revision.desc())
                .limit(1)
            )
            if latest is None or latest.rules != data.rules:
                db.add(
                    PreferenceRevision(
                        owner=owner,
                        revision=1 if latest is None else latest.revision + 1,
                        rules=data.rules,
                    )
                )
            db.merge(Preferences(owner=owner, rules=data.rules))
        return data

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

    def run_summary(db, r):
        return dict(
            id=r.id,
            ticket=r.ticket,
            mode=r.mode,
            text=r.text,
            status=public_status(r.status),
            repairs=r.repairs,
            sourceRevision=r.result.get("_step") if r.result.get("_work") else None,
            result={
                k: meter.normalized(v) if k == "usage" and isinstance(v, dict) else v
                for k, v in r.result.items()
                if not k.startswith("_")
            },
            assignments=[
                dict(
                    key=a.dispatch,
                    actor=meter.actor_name(a.actor),
                    status=a.status,
                    execution=a.execution,
                    candidate=a.candidate,
                )
                for a in db.scalars(select(Assignment).filter_by(run_id=r.id))
            ],
            base_version=r.base_version,
            events=events(db, r.id),
            created=r.created,
        )

    @app.get("/api/runs/{rid}")
    def run_details(rid: str, owner=auth):
        with sessions() as db:
            r = db.get(Run, rid)
            if not r or r.owner != owner:
                raise HTTPException(404, "找不到任务。")
            return {
                **run_summary(db, r),
                "project": r.project_id,
                "budget": {"repairsLeft": 2 - r.repairs, "callsLimit": 28},
                "retryOf": r.scope.get("retry_of"),
            }

    @app.get("/api/projects/{pid}")
    def detail(pid: str, owner=auth):
        with sessions() as db:
            p = project(db, pid, owner)
            runs = db.scalars(select(Run).filter_by(project_id=p.id).order_by(Run.created))
            history = [run_summary(db, r) for r in runs]
            versions = [
                dict(number=v.number, commit=v.commit, created=v.created, run_id=v.run_id)
                for v in db.scalars(
                    select(Version).filter_by(project_id=p.id).order_by(Version.number.desc())
                )
            ]
            service = db.get(Instance, p.id)
            return dict(
                **summary(p),
                runs=history,
                versions=versions,
                usage={"calls": service.calls, "writes": service.writes} if service else None,
            )

    def submit(db, owner, pid, op, *, source=None, retry=False):
        if not op.text.strip():
            raise HTTPException(422, "请输入需求。")
        if config.url.startswith("postgres"):
            db.execute(text("SELECT pg_advisory_xact_lock(741605)"))
        else:
            db.execute(text("BEGIN IMMEDIATE"))
        previous_input = db.get(Input, (owner, op.request_id))
        existing = (
            db.get(Run, previous_input.run_id)
            if previous_input
            else db.scalar(select(Run).filter_by(owner=owner, request_id=op.request_id))
        )
        if existing:
            if (
                (pid and existing.project_id != pid)
                or existing.mode != op.mode
                or (
                    previous_input
                    and (
                        previous_input.text != op.text.strip()
                        or previous_input.kind
                        != (
                            "retry"
                            if retry
                            else "supplement"
                            if op.supplement
                            else "amend"
                            if op.amend
                            else op.mode
                        )
                    )
                )
                or (source and (existing.scope.get("retry_of") if retry else existing.id) != source)
            ):
                raise HTTPException(409, "请求编号已使用。")
            return receipt(existing, op.request_id)
        now = time()
        if pid:
            p = db.scalar(select(Project).filter_by(id=pid, owner=owner).with_for_update())
            if not p:
                raise HTTPException(404, "找不到项目。")
            if op.mode in ("demo", "store") and not retry:
                raise HTTPException(422, "示例需要新建项目。")
        else:
            if op.restore or op.selection or op.amend or op.supplement or op.ticket:
                raise HTTPException(422, "需要一个已有项目。")
            title = (
                "Still · 专注计时器" if op.mode == "demo" else op.text.strip().splitlines()[0][:32]
            )
            p = Project(owner=owner, title=title)
            db.add(p)
            db.flush()
        if op.base_version is not None and op.base_version != p.version:
            raise HTTPException(409, "版本已更新，请刷新后重试。")
        if op.restore and p.active:
            raise HTTPException(409, "已有任务在运行，请等待完成或先取消。")
        if (op.mode == "restore") != bool(op.restore) or (
            op.restore and not db.get(Version, (p.id, op.restore))
        ):
            raise HTTPException(422, "未找到要恢复的版本。")
        if op.selection and (p.active or p.version != op.selection.version):
            raise HTTPException(409, "选中目标已过期，请重新点选。")
        if op.selection and op.selection.count > 1 and not op.selection.all_instances:
            raise HTTPException(409, "该位置由多个实例共享，请先确认修改范围。")
        scope = op.model_dump(
            exclude_none=True,
            exclude={"request_id", "text", "mode", "amend", "ticket", "base_version"},
        )
        if op.static:
            target = op.selection
            scope["static"] = bool(
                target
                and (
                    (
                        target.color
                        and op.text
                        == f"把选中元素的文字颜色改为 {target.color}，保留原有内容和交互。"
                    )
                    or (
                        target.font_size
                        and op.text == f"把选中元素的字号改为 {target.font_size} px。"
                    )
                    or (
                        target.replacement
                        and op.text == f"把选中元素的文案改为「{target.replacement}」。"
                    )
                )
            )
        pref = db.get(Preferences, owner)
        if pref:
            scope["preferences"] = pref.rules
        ticket = uid()
        prompt = op.text.strip()
        if op.supplement:
            last = db.scalar(
                select(Run).filter_by(project_id=p.id).order_by(Run.created.desc()).limit(1)
            )
            if (
                p.active
                or not last
                or (source and last.id != source)
                or (op.ticket and last.ticket != op.ticket)
                or last.status != "clarify"
                or last.base_version != p.version
                or last.result.get("suite")
            ):
                raise HTTPException(409, "该任务需要新一轮执行。")
            last.text = last.text + "\n补充信息：" + prompt
            last.result = {
                k: v for k, v in last.result.items() if k in ("usage", "_route", "reproduction")
            }
            enqueue_run(last, journal.deployment)
            p.active = last.id
            record(db, last, "system", "resumed", "已收到补充信息，继续原任务。")
            db.add(
                Input(
                    owner=owner,
                    request_id=op.request_id,
                    run_id=last.id,
                    revision=p.revision,
                    text=prompt,
                    kind="supplement",
                )
            )
            return receipt(last, op.request_id)
        if retry:
            old = db.get(Run, source)
            if (
                not old
                or old.owner != owner
                or old.project_id != p.id
                or p.active
                or old.status not in ("failed", "blocked", "cancelled")
                or old.base_version != p.version
            ):
                raise HTTPException(409, "原任务已过期或不能重试。")
            parent_ticket = db.get(Ticket, old.ticket)
            if parent_ticket and parent_ticket.run_id != source:
                raise HTTPException(409, "任务已有更新的执行。")
            ticket = old.ticket
            scope = {**old.scope, "retry_of": source}
        elif op.amend:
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
        if op.ticket and ticket != op.ticket:
            raise HTTPException(409, "任务单已更新，请刷新。")
        r = Run(
            id=uid(),
            ticket=ticket,
            project_id=p.id,
            owner=owner,
            request_id=op.request_id,
            text=prompt,
            scope=scope,
            mode=op.mode,
            status="waiting",
            base_version=p.version,
            seq=0,
        )
        readers = (
            observations.measurement_retry(old.result, old.text, old.repairs)
            if retry and old.status == "failed"
            else []
        )
        if readers or (
            retry
            and old.status == "blocked"
            and old.result.get("inconclusive")
            and old.result.get("_phase") == "test"
            and old.result.get("_sealed")
        ):
            # A user retry at an evidence boundary must keep the same code, tests and repair debit.
            sealed = old.result["_sealed"]
            candidate = db.get(Candidate, old.result["draft"])
            if not candidate or (
                candidate.run_id,
                candidate.id,
                candidate.commit,
                candidate.manifest,
                candidate.attempt,
                candidate.suite,
            ) != (
                old.id,
                sealed["artifact"],
                sealed["commit"],
                sealed["manifest"],
                old.repairs - 1 if readers else old.repairs,
                old.result["suite"],
            ):
                raise HTTPException(409, "原候选与冻结证据不一致，不能重试。")
            r.repairs = old.repairs
            r.result = {
                k: v
                for k, v in old.result.items()
                if k
                not in (
                    "usage",
                    "ticketUsage",
                    "reports",
                    "inconclusive",
                    "draft",
                    "_pictures",
                    "_retry",
                    "_observations",
                    "_turn",
                    "error",
                    "_error",
                    "_failures",
                )
            }
            r.result.update(
                _phase="recheck",
                _work=candidate.id,
                _workManifest=candidate.manifest,
                retryEvidence=dict(
                    run=old.id,
                    candidate=candidate.id,
                    commit=candidate.commit,
                    suiteId=old.result.get("suiteId"),
                ),
            )
            if readers:
                r.result.update(
                    qaReaders=readers,
                    qaRechecks=[
                        *old.result.get("qaRechecks", []),
                        dict(
                            before=[],
                            after=readers,
                            executionId=old.result["reports"][-1]["executionId"],
                        ),
                    ],
                )
        elif (
            retry
            and old.status in ("blocked", "failed")
            and old.result.get("_work")
            and old.result.get("_workManifest")
            and old.result.get("_phase")
            in ("code", "build", "backend_design", "script_design", "review")
            and not old.result.get("suite")
            and not old.repairs
            and (
                old.result.get("stages")
                or old.result.get("_sealed")
                or (
                    old.result.get("_phase") in ("code", "build")
                    and old.result.get("_direction")
                    and old.result.get("plan")
                    and old.result.get("_step")
                )
            )
        ):
            # Keep stage evidence, rules, pre-freeze tests and content hashes on explicit retry.
            r.result = {
                k: v
                for k, v in old.result.items()
                if k
                not in (
                    "usage",
                    "ticketUsage",
                    "inconclusive",
                    "error",
                    "category",
                    "_progress",
                    "_noProgress",
                    "_turn",
                    "_observations",
                    "_tool_errors",
                    "_pictures",
                )
            }
            if (
                old.status == "failed"
                and r.result.get("_phase") == "build"
                and r.result.get("_self", 0) >= 2
                and old.result.get("error")
            ):
                # Rebuilding an unchanged, exhausted checkpoint cannot repair it.
                # Give Engineer the latest failure, retaining self-check and Ticket usage.
                r.result.update(_phase="code", _error=old.result["error"])
                r.result["_direction"] = {
                    k: v for k, v in r.result.get("_direction", {}).items() if k != "approach"
                }
            if old.result.get("_phase") == "code" and old.result.get("_tool_errors"):
                # The most recent tool failure supersedes diagnostics from an earlier build.
                recent = old.result["_tool_errors"][-1]
                r.result["_tool_errors"] = [recent]
                r.result["_error"] = recent.get("error") or r.result.get("_error", "")
            if r.result.get("_phase") == "code" and not r.result.get("_design"):
                # No valid design was returned before interruption. Ask QA alongside Engineer.
                r.result.pop("_design", None)
            r.result.update(resumedFrom=old.id, _stage_step=0)
        if not p.active:
            enqueue_run(r, journal.deployment)
        db.add(r)
        db.flush()
        t = db.get(Ticket, ticket)
        if not t:
            t = Ticket(id=ticket, project_id=p.id, goal=prompt, run_id=r.id, revision=1)
            db.add(t)
        else:
            t.revision += 1
            t.goal = prompt
            t.run_id = r.id
        db.add(
            Input(
                owner=owner,
                request_id=op.request_id,
                run_id=r.id,
                revision=t.revision,
                text=prompt,
                kind="retry" if retry else "amend" if op.amend else op.mode,
            )
        )
        if not p.active:
            p.active = r.id
        p.revision += 1
        p.updated = now
        record(db, r, "system", "accepted", "需求已保存，等待执行。")
        return receipt(r, op.request_id)

    def schedule(bg):
        if config.hosted:
            from .delivery import schedule as push

            try:
                push(journal)
            except Exception:
                log.warning("Native queue unavailable, retaining job for retry")
                enqueue()
        else:
            wake.set()

    @app.post("/api/projects")
    @app.post("/api/projects/{pid}/operations")
    def create(op: Operation, bg: BackgroundTasks, pid: str | None = None, owner=task_auth):
        try:
            with sessions.begin() as db:
                result = submit(db, owner, pid, op)
        except IntegrityError as exc:
            raise HTTPException(409, "操作发生冲突，请刷新后重试。") from exc
        schedule(bg)
        return result

    @app.post("/api/projects/{pid}/restore")
    def restore(pid: str, body: Restore, bg: BackgroundTasks, owner=task_auth):
        return create(
            Operation(
                **body.model_dump(),
                mode="restore",
                text=f"恢复 V{body.restore} 的源码，保留当前业务数据。",
            ),
            bg,
            pid,
            owner,
        )

    @app.post("/api/runs/{rid}/retry")
    def retry_run(rid: str, body: Action, bg: BackgroundTasks, owner=task_auth):
        with sessions.begin() as db:
            r = db.get(Run, rid)
            if not r or r.owner != owner:
                raise HTTPException(404, "找不到任务。")
            op = Operation(
                **body.model_dump(), text=r.text, mode=r.mode, restore=r.scope.get("restore")
            )
            result = submit(db, owner, r.project_id, op, source=rid, retry=True)
        schedule(bg)
        return result

    @app.get("/api/runs/{rid}/evidence/{candidate}")
    def evidence(rid: str, candidate: str, owner=auth):
        import base64

        with sessions() as db:
            r = db.get(Run, rid)
            image = r.result.get("_pictures", {}).get(candidate) if r and r.owner == owner else None
            if not image:
                raise HTTPException(404, "未找到对应候选的截图。")
            return Response(content=base64.b64decode(image, validate=True), media_type="image/jpeg")

    @app.post("/api/runs/{rid}/input")
    def run_input(rid: str, body: Reply, bg: BackgroundTasks, owner=task_auth):
        with sessions.begin() as db:
            pid = db.scalar(select(Run.project_id).filter_by(id=rid, owner=owner))
            if not pid:
                raise HTTPException(404, "找不到任务。")
            if body.approve is None:
                r = db.get(Run, rid)
                op = Operation(
                    request_id=body.request_id,
                    base_version=body.base_version,
                    mode=r.mode,
                    text=body.text,
                    supplement=True,
                )
                result = submit(db, owner, pid, op, source=rid)
            else:
                p = db.scalar(select(Project).filter_by(id=pid).with_for_update())
                r = db.scalar(select(Run).filter_by(id=rid).with_for_update())
                previous = db.get(Input, (owner, body.request_id))
                kind = "approve" if body.approve else "decline"
                if not body.candidate or r.result.get("draft") != body.candidate:
                    raise HTTPException(409, "候选已更新，无法确认。")
                if previous:
                    if previous.run_id != rid or previous.kind != kind:
                        raise HTTPException(409, "请求编号已使用。")
                    return receipt(r, body.request_id)
                if (
                    p.active != rid
                    or r.status != "confirming"
                    or p.version != r.base_version
                    or (body.base_version is not None and body.base_version != p.version)
                    or r.result.get("_phase") != "publish"
                    or not r.result.get("reports")
                    or not all(c["passed"] for c in r.result["reports"][-1]["checks"])
                ):
                    raise HTTPException(409, "只有功能通过且等待确认的当前候选可操作。")
                db.add(
                    Input(
                        owner=owner,
                        request_id=body.request_id,
                        run_id=rid,
                        revision=p.revision,
                        text=body.text,
                        kind=kind,
                    )
                )
                r.result = {**r.result, "confirmed": body.approve}
                if body.approve:
                    record(db, r, "system", "approved", "用户确认当前候选视觉效果。")
                    enqueue_run(r, journal.deployment)
                else:
                    record(db, r, "system", "declined", "用户未采纳此候选，保留稳定版。")
                    release(db, p, r, "cancelled", deployment=journal.deployment)
                result = receipt(r, body.request_id)
        schedule(bg)
        return result

    @app.post("/api/runs/{rid}/cancel")
    def cancel(rid: str, bg: BackgroundTasks, body: Action | None = None, owner=auth):
        with sessions.begin() as db:
            pid = db.scalar(select(Run.project_id).filter_by(id=rid, owner=owner))
            if not pid:
                raise HTTPException(404, "不可操作该任务。")
            p = db.scalar(select(Project).filter_by(id=pid).with_for_update())
            r = db.scalar(select(Run).filter_by(id=rid, owner=owner).with_for_update())
            if body:
                previous = db.get(Input, (owner, body.request_id))
                if previous:
                    if previous.run_id != rid or previous.kind != "cancel":
                        raise HTTPException(409, "请求编号已使用。")
                    return {"ok": True}
                db.add(
                    Input(
                        owner=owner,
                        request_id=body.request_id,
                        run_id=rid,
                        revision=p.revision,
                        text="取消",
                        kind="cancel",
                    )
                )
            if r.status not in TERMINAL:
                record(db, r, "system", "cancelled", "已停止，未采纳本轮结果。")
                release(db, p, r, "cancelled", deployment=journal.deployment)
        schedule(bg)
        return {"ok": True}

    @app.get("/api/runs/{rid}/events")
    async def stream(rid: str, request: Request, after: int = 0, owner=auth):
        def read(cursor):
            with sessions() as db:
                r = db.get(Run, rid)
                if not r or r.owner != owner:
                    raise HTTPException(404, "找不到任务。")
                return public_status(r.status), events(db, rid, cursor)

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
    def candidate(rid: str, source: bool = False, owner=auth):
        prop = "_work" if source else "draft"
        with sessions() as db:
            r = db.get(Run, rid)
            if r and not source and not r.result.get("draft"):
                prop = "stagePreview"
            if (
                not r
                or r.owner != owner
                or not r.result.get(prop)
                or r.status in ("superseded", "cancelled")
            ):
                raise HTTPException(404, "找不到可用草稿。")
            key = r.result[prop]
        parts = storage.unpack(storage.load(config, key))
        return dict(
            number=-1 if source else 0,
            draft=rid,
            previewRevision=key,
            files=storage.sources(parts),
            html=parts["preview.html"].decode("utf8"),
        )

    @app.post("/api/projects/{pid}/versions/{number}/invoke")
    def call_project(pid: str, number: int, body: RequestBody, owner=auth):
        return invoke(sessions, config, pid, owner, number, body)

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
            if current.schema_spec.get("studio") or not validate(
                changes.rows, current.schema_spec["fields"]
            ):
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
                from .delivery import schedule as send_wakeup

                send_wakeup(journal)
                return {"sent": True}
            if action == "wake":
                from .worker import notified

                return {"wake": notified(config)}
            if action == "claim":
                return None if config.ai else journal.claim("model")
            if action == "fetch":
                return {"payload": journal.fetch(**body)}
            if action == "update":
                journal.update(**body)
                if body.get("status") in TERMINAL:
                    from .delivery import schedule as push

                    push(journal)
                return dict(saved=True)
        except Stale as exc:
            raise HTTPException(409, "stale") from exc
        raise HTTPException(404)

    return app


app = create_app()
