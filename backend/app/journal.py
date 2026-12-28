"""Transactional operations shared by the local worker and the HTTPS worker transport."""

from time import time

from sqlalchemy import or_, select, update

from . import storage
from .db import Progress, Project, Run, Version, uid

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


def release(db, p, r, status):
    r.lease = None
    r.expiry = 0
    r.status = status
    if p.active == r.id:
        p.active = None
        next_job = db.scalar(
            select(Run).where(Run.project_id == p.id, Run.status == "waiting").order_by(Run.created)
        )
        if next_job:
            next_job.status = "queued"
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

    def claim(self):
        with self.sessions.begin() as db:
            at = time()
            cond = or_(Run.status == "queued", (Run.lease.is_not(None) & (Run.expiry < at)))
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
                scope=row.scope,
                repairs=row.repairs,
                previous=previous,
                result=row.result,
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
            if not db.scalar(select(Version).filter_by(project_id=p.id, artifact=key)):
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
    ):
        # Upload the immutable object before acquiring SQL publication locks.
        pending = publication or candidate
        if pending and self.config.hosted:
            with self.sessions.begin() as db:
                self.check(db, job)
            storage.store(self.config, pending["artifact"], pending["payload"])
        with self.sessions.begin() as db:
            p, r = self.check(db, job)
            if seq <= r.seq:
                return
            if seq != r.seq + 1:
                raise Stale()
            if repair:
                if r.repairs >= 2 or r.status != "testing":
                    raise Stale()
                r.repairs += 1
            r.expiry = time() + LEASE_SECONDS
            if details:
                r.result = {**r.result, **details}
            if candidate:
                r.result = {**r.result, "draft": candidate["artifact"]}
            if publication:
                if status != "delivered" or (r.mode != "restore" and not r.result.get("reports")):
                    raise Stale()
                if r.mode != "restore":
                    report = r.result["reports"][-1]
                    checks = report["checks"]
                    suite = r.result.get("suite", [])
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
            if status in TERMINAL:
                release(db, p, r, status)
            elif status:
                r.status = status
            p.updated = time()
