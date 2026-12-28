from time import time
from uuid import uuid4

from sqlalchemy import JSON, Float, ForeignKey, String, Text, UniqueConstraint, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import Settings


class Base(DeclarativeBase):
    pass


def uid() -> str:
    return uuid4().hex


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(96))
    revision: Mapped[int] = mapped_column(default=0)
    version: Mapped[int] = mapped_column(default=0)
    active: Mapped[str | None] = mapped_column(String(32))
    updated: Mapped[float] = mapped_column(Float(53), default=time)
    data_rev: Mapped[int] = mapped_column(default=0)
    records: Mapped[list] = mapped_column(JSON, default=list)
    rules: Mapped[str] = mapped_column(Text, default="")


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (UniqueConstraint("owner", "request_id"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(String(64), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    request_id: Mapped[str] = mapped_column(String(64))
    ticket: Mapped[str] = mapped_column(String(32), default=uid)
    mode: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    base_version: Mapped[int]
    repairs: Mapped[int] = mapped_column(default=0)
    seq: Mapped[int] = mapped_column(default=0)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    lease: Mapped[str | None] = mapped_column(String(64))
    expiry: Mapped[float] = mapped_column(Float(53), default=0)
    scope: Mapped[dict] = mapped_column(JSON, default=dict)
    created: Mapped[float] = mapped_column(Float(53), default=time)
    updated: Mapped[float] = mapped_column(Float(53), default=time)


class Progress(Base):
    __tablename__ = "events"
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    seq: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(40))
    message: Mapped[str] = mapped_column(Text)
    created: Mapped[float] = mapped_column(Float(53), default=time)


class Version(Base):
    __tablename__ = "versions"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), unique=True)
    commit: Mapped[str] = mapped_column(String(64))
    artifact: Mapped[str] = mapped_column(String(32))
    schema_spec: Mapped[dict] = mapped_column(JSON, default=dict)
    created: Mapped[float] = mapped_column(Float(53), default=time)


class Ticket(Base):
    __tablename__ = "tickets"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    goal: Mapped[str] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(default=1)
    run_id: Mapped[str] = mapped_column(String(32))


class Input(Base):
    __tablename__ = "operations"
    owner: Mapped[str] = mapped_column(String(64), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    revision: Mapped[int]
    text: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(20))


class Assignment(Base):
    __tablename__ = "assignments"
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    dispatch: Mapped[str] = mapped_column(String(90), primary_key=True)
    actor: Mapped[str] = mapped_column(String(20))
    execution: Mapped[str] = mapped_column(String(32), default=uid)
    candidate: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(18), default="assigned")
    evidence: Mapped[dict] = mapped_column(JSON, default=dict)


class Candidate(Base):
    __tablename__ = "candidates"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    commit: Mapped[str] = mapped_column(String(64))
    manifest: Mapped[str] = mapped_column(String(64))
    attempt: Mapped[int]
    suite: Mapped[list] = mapped_column(JSON)


class Instance(Base):
    __tablename__ = "application_instances"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    data_ref: Mapped[str | None] = mapped_column(String(32))
    vm: Mapped[str | None] = mapped_column(String(150))
    artifact: Mapped[str | None] = mapped_column(String(32))
    tables: Mapped[dict] = mapped_column(JSON, default=dict)
    writes: Mapped[int] = mapped_column(default=0)
    calls: Mapped[int] = mapped_column(default=0)
    updated: Mapped[float] = mapped_column(Float(53), default=time)


class PreviewSession(Base):
    __tablename__ = "preview_sessions"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    jar: Mapped[list] = mapped_column(JSON)
    expires: Mapped[float] = mapped_column(Float(53), index=True)


class PreferenceRevision(Base):
    __tablename__ = "preference_revisions"
    owner: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    rules: Mapped[str] = mapped_column(Text)
    created: Mapped[float] = mapped_column(Float(53), default=time)


class Preferences(Base):
    __tablename__ = "preferences"
    owner: Mapped[str] = mapped_column(String(64), primary_key=True)
    rules: Mapped[str] = mapped_column(Text)


def database(config: Settings):
    config.data_dir.mkdir(exist_ok=True, parents=True)
    local = config.url.startswith("sqlite")
    eng = create_engine(
        config.url,
        pool_pre_ping=True,
        connect_args={"check_same_thread": False, "timeout": 70}
        if local
        else {"prepare_threshold": None},
        pool_size=4,
        max_overflow=4,
        hide_parameters=True,
    )
    if local:

        @event.listens_for(eng, "connect")
        def setup(conn, record):
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")

    return sessionmaker(bind=eng, expire_on_commit=False)
