"""Transactional operations shared by the local worker and the HTTPS worker transport."""

import os
from time import time

from sqlalchemy import or_, select, update

from . import meter, observations, storage
from .db import Assignment, Candidate, Progress, Project, Run, Version, uid
from .engineering.context import recent_versions
from .workspace import signature

TERMINAL = {
    "delivered",
    "failed",
    "cancelled",
    "planned",
    "answered",
    "clarify",
    "blocked",
    "superseded",
}
LEASE_SECONDS = 480


class Stale(Exception):
    """The operation lost ownership. Discard every unfinished output."""


def record(db, r, actor, kind, message):
    r.seq += 1
    r.updated = time()
    db.add(Progress(run_id=r.id, seq=r.seq, actor=actor, kind=kind, message=message[:3800]))


def enqueue_run(run, deployment):
    # Legacy consumers select any "queued" row, including on delayed wakeups.
    run.scope = (
        {**run.scope, "_deployment": deployment}
        if deployment
        else {k: v for k, v in run.scope.items() if k != "_deployment"}
    )
    run.status = "cloud_queued" if deployment else "queued"


def public_status(status):
    return "queued" if status == "cloud_queued" else status


def release(db, p, r, status, *, deployment=None):
    r.lease = None
    r.expiry = 0
    r.status = status
    if p.active == r.id:
        p.active = None
        next_job = db.scalar(
            select(Run).where(Run.project_id == p.id, Run.status == "waiting").order_by(Run.created)
        )
        if next_job:
            enqueue_run(next_job, deployment or r.scope.get("_deployment"))
            next_job.base_version = p.version
            p.active = next_job.id
    p.updated = time()


def compatible(old, new):
    return old.get("entity") == new.get("entity") and set(old.get("fields", [])) <= set(
        new.get("fields", [])
    )


class Journal:
    def __init__(self, sessions, config):
        self.sessions = sessions
        self.config = config
        self.deployment = os.getenv("VERCEL_DEPLOYMENT_ID") if config.hosted and config.ai else None

    def ready(self, *, reclaim_before=None):
        cond = Run.status == ("cloud_queued" if self.deployment else "queued")
        if reclaim_before is not None:
            cond = or_(cond, Run.lease.is_not(None) & (Run.expiry < reclaim_before))
        # Match the Vercel push subscription even when two releases share PostgreSQL.
        return cond & (Run.scope["_deployment"].as_string() == self.deployment)

    def claim(self, source=None):
        with self.sessions.begin() as db:
            at = time()
            cond = self.ready(reclaim_before=at)
            # A failed static edit needs model tools for the repair and its replay.
            requires_repair = or_(
                Run.repairs > 0, Run.result["_phase"].as_string().is_not_distinct_from("repair")
            )
            automatic = or_(
                Run.mode.in_(("store", "restore", "demo")),
                Run.scope["static"].as_boolean().is_(True),
            )
            if source == "model":
                cond = cond & (~automatic | requires_repair)
            elif source == "native":
                cond = cond & automatic & ~requires_repair
            row = db.scalar(
                select(Run)
                .where(cond)
                .order_by(Run.created)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if row is None:
                return None
            lease = uid()
            if not db.execute(
                update(Run)
                .where(Run.id == row.id, cond)
                .values(lease=lease, expiry=at + LEASE_SECONDS, status="running")
                .execution_options(synchronize_session=False)
            ).rowcount:
                return None
            p = db.get(Project, row.project_id)
            if p.active != row.id or p.version != row.base_version:
                raise Stale()
            base = db.get(Version, (p.id, p.version)) if p.version else None
            restore = row.scope.get("restore")
            src = db.get(Version, (p.id, restore)) if restore else None
            previous = db.get(Run, base.run_id).result.get("suite", []) if base else []
            return dict(
                id=row.id,
                lease=lease,
                seq=row.seq,
                mode=row.mode,
                text=row.text,
                ticket=row.ticket,
                base_version=row.base_version,
                base=base.artifact if base else None,
                restore=src.artifact if src else None,
                restore_commit=src.commit if src else None,
                base_commit=base.commit if base else None,
                recent=recent_versions(db, p.id, p.version) if base and not restore else [],
                studio=bool(base and base.schema_spec.get("studio")),
                remote=self.config.hosted,
                scope=row.scope,
                repairs=row.repairs,
                previous=previous,
                result=row.result,
                prior=meter.totals(
                    data.get("usage", {})
                    for data in db.scalars(
                        select(Run.result).where(
                            Run.project_id == p.id, Run.ticket == row.ticket, Run.id != row.id
                        )
                    )
                ),
            )

    def check(self, db, job):
        rid = job["id"]
        pid = db.scalar(select(Run.project_id).filter_by(id=rid))
        p = db.scalar(select(Project).filter_by(id=pid).with_for_update())
        r = db.scalar(select(Run).filter_by(id=rid).with_for_update())
        if not r or not r.lease or r.lease != job["lease"] or r.expiry < time():
            raise Stale()
        if not p or p.active != r.id or p.version != r.base_version:
            raise Stale()
        return p, r

    def fetch(self, job, key):
        with self.sessions.begin() as db:
            p, r = self.check(db, job)
            if key not in [r.result.get("draft"), r.result.get("_work")] and not db.scalar(
                select(Version).filter_by(project_id=p.id, artifact=key)
            ):
                raise Stale()
        return storage.load(self.config, key)

    def update(
        self,
        job,
        *,
        seq,
        actor,
        kind,
        message,
        status=None,
        details=None,
        repair=False,
        publication=None,
        candidate=None,
        assignment=None,
        checkpoint=None,
        pause=False,
    ):
        # Upload the immutable object before acquiring SQL publication locks.
        pending = publication or candidate or checkpoint
        if pending and self.config.hosted and "payload" in pending:
            with self.sessions.begin() as db:
                self.check(db, job)
            storage.store(self.config, pending["artifact"], pending["payload"])
        with self.sessions.begin() as db:
            p, r = self.check(db, job)
            if seq <= r.seq:
                return
            if seq != r.seq + 1:
                raise Stale()
            if assignment:
                key = (r.id, assignment["key"])
                task = db.get(Assignment, key)
                if not task:
                    task = Assignment(
                        run_id=r.id,
                        dispatch=key[1],
                        actor=actor,
                        candidate=assignment.get("candidate"),
                    )
                    db.add(task)
                elif repair or task.status == "done" and assignment.get("status") != "done":
                    raise Stale()
                if assignment.get("execution"):
                    if (
                        task.status == "assigned"
                        and assignment["status"] == "done"
                        and task.execution
                        and task.execution != assignment["execution"]
                    ):
                        raise Stale()
                    task.execution = assignment["execution"]
                elif assignment.get("retry"):
                    task.execution = uid()
                task.status = assignment.get("status", "assigned")
                task.evidence = assignment.get("evidence", {})
            if repair:
                if r.repairs >= 2 or r.status != "testing":
                    raise Stale()
                r.repairs += 1
            r.expiry = time() + LEASE_SECONDS
            if details:
                r.result = {**r.result, **details}
                if "usage" in details:
                    prior = job.get("prior")
                    if prior is None:
                        # Remote updates authenticate by lease only. Never trust worker accounting for older runs.
                        prior = meter.totals(
                            row.get("usage", {})
                            for row in db.scalars(
                                select(Run.result).where(
                                    Run.project_id == p.id, Run.ticket == r.ticket, Run.id != r.id
                                )
                            )
                        )
                    r.result = {
                        **r.result,
                        "ticketUsage": meter.totals([prior, details["usage"]]),
                    }
            if checkpoint:
                r.result = {**r.result, "_work": checkpoint["artifact"]}
            if candidate:
                r.result = {**r.result, "draft": candidate["artifact"]}
                if candidate.get("commit"):
                    db.add(
                        Candidate(
                            id=candidate["artifact"],
                            run_id=r.id,
                            commit=candidate["commit"],
                            manifest=candidate["manifest"],
                            attempt=r.repairs,
                            suite=r.result.get("suite", []),
                        )
                    )
            if publication:
                if status != "delivered" or (r.mode != "restore" and not r.result.get("reports")):
                    raise Stale()
                if r.result.get("requiresConfirmation") and r.result.get("confirmed") is not True:
                    raise Stale()
                if r.mode != "restore":
                    report = r.result["reports"][-1]
                    checks = report["checks"]
                    suite = r.result.get("suite", [])
                    suite_id = r.result.get("suiteId")
                    if r.result.get("plan", {}).get("requirements"):
                        links = r.result.get("coverage", [])
                        if (
                            len(links) != len(r.result["plan"]["acceptance"])
                            or report.get("requirementRevision")
                            != signature([r.result["plan"], links])
                            or any(
                                not ids or any(i < 1 or i > len(checks) for i in ids)
                                for ids in links
                            )
                        ):
                            raise Stale()
                    if publication.get("schema", {}).get("studio") and suite_id:
                        check_task = db.get(Assignment, (r.id, report.get("dispatch", "")))
                        if (
                            not check_task
                            or check_task.status != "done"
                            or check_task.actor != "QA"
                            or check_task.execution != report.get("executionId")
                            or check_task.candidate != publication["artifact"]
                            or check_task.evidence.get("reportId") != signature(report)
                            or report.get("candidateId") != publication["artifact"]
                            or report.get("commit") != publication["commit"]
                            or not report.get("environment")
                            or report.get("testRevision")
                            != observations.test_revision(
                                suite, r.result.get("bindings", {}), r.result.get("qaReaders", [])
                            )
                            or any(
                                c.get("actual") is None
                                or c.get("actual") != c.get("expected")
                                and not t.get("contains")
                                for c, t in zip(checks, suite, strict=False)
                            )
                        ):
                            raise Stale()
                    if suite_id and (
                        report.get("suiteId") != suite_id or signature(suite) != suite_id
                    ):
                        raise Stale()
                    if (
                        not suite
                        or len(suite) != len(checks)
                        or report["attempt"] != r.repairs
                        or report.get("manifest") != publication["manifest"]
                        or any(
                            not check["passed"]
                            or check["title"] != case["title"]
                            or check["expected"] != case["expected"]
                            for check, case in zip(checks, suite, strict=True)
                        )
                    ):
                        raise Stale()
                spec = publication["schema"]
                if r.mode == "restore":
                    source = db.get(Version, (p.id, r.scope["restore"]))
                    proof = db.get(Run, source.run_id).result
                    r.result = {
                        **r.result,
                        "suite": proof.get("suite", []),
                        "restoredFrom": source.number,
                        "sourceEvidence": proof.get("sourceEvidence", source.run_id),
                    }
                if spec.get("studio"):
                    from .instances import upgrade
                    from .runtime import BuildError

                    if r.mode != "restore":
                        sealed = db.get(Candidate, publication["artifact"])
                        if not sealed or (
                            sealed.run_id,
                            sealed.attempt,
                            sealed.commit,
                            sealed.manifest,
                            sealed.suite,
                        ) != (
                            r.id,
                            r.repairs,
                            publication["commit"],
                            publication["manifest"],
                            r.result.get("suite"),
                        ):
                            raise Stale()

                    parts = storage.unpack(storage.load(self.config, publication["artifact"]))
                    files = storage.sources(parts)
                    if signature(files) != publication["manifest"]:
                        raise Stale()
                    try:
                        info = upgrade(
                            db, self.config, p, publication["artifact"], files, r.mode == "restore"
                        )
                    except BuildError:
                        record(
                            db,
                            r,
                            "system",
                            "incompatible",
                            "目标版本的迁移或读写兼容检查失败，保留当前版本和数据。",
                        )
                        release(db, p, r, "blocked")
                        return
                    r.result = {**r.result, "database": info}
                prev = db.get(Version, (p.id, p.version)) if p.version else None
                if prev and p.records and not compatible(prev.schema_spec, spec):
                    record(
                        db,
                        r,
                        "Leader",
                        "schema",
                        "新版数据字段与现有记录不兼容，保留原版本和数据。",
                    )
                    release(db, p, r, "blocked")
                    return
                # A long first message is a provisional label only. Preserve later titles.
                name = r.result.get("_direction", {}).get("title", "").strip()
                if not p.version and name and p.title == r.text.strip().splitlines()[0][:32]:
                    p.title = " ".join(name.split())[:32]
                p.version += 1
                # Project policy follows the Git commit. Discard the pending edit.
                p.rules = ""
                r.scope = {k: v for k, v in r.scope.items() if k != "rules"}
                db.add(
                    Version(
                        project_id=p.id,
                        number=p.version,
                        run_id=r.id,
                        commit=publication["commit"],
                        artifact=publication["artifact"],
                        schema_spec=spec,
                    )
                )
                r.result = {**r.result, "version": p.version, "manifest": publication["manifest"]}
            elif status == "delivered":
                raise Stale()
            record(db, r, actor, kind, message)
            if status == "confirming":
                r.status = status
                r.lease = None
                r.expiry = 0
            elif status in TERMINAL:
                release(db, p, r, status)
            elif pause:
                enqueue_run(r, self.deployment)
                r.lease = None
                r.expiry = 0
            elif status:
                r.status = status
            p.updated = time()
