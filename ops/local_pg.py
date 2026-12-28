"""Start a project-private PostgreSQL on Windows. No service or global settings."""

import argparse
import secrets
import shutil
import subprocess
from pathlib import Path

import psycopg
from dotenv import dotenv_values, set_key
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "backend/.atoms"
BIN = DATA / "embedded/node_modules/@embedded-postgres/windows-x64/native/bin"
DB = DATA / "pg17"
CONFIG = DATA / ".env.postgres"
PORT = 55483


def tool(name, *args):
    subprocess.run(
        [str(BIN / f"{name}.exe"), *map(str, args)],
        check=True,
        timeout=80,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
    )


def start():
    DATA.mkdir(exist_ok=True)
    if not (BIN / "initdb.exe").exists():
        subprocess.run(
            [
                shutil.which("npm.cmd"),
                "install",
                "--prefix",
                str(DATA / "embedded"),
                "--ignore-scripts",
                "--no-audit",
                "--no-fund",
                "@embedded-postgres/windows-x64@17.12.0-beta.19",
            ],
            check=True,
        )
    if not CONFIG.exists():
        if DB.exists():
            raise RuntimeError("An existing cluster needs its original local configuration")
        CONFIG.write_text(
            "PG_PASSWORD="
            + secrets.token_urlsafe(32)
            + "\nAPP_PASSWORD="
            + secrets.token_urlsafe(32)
            + "\n"
        )
    cfg = dotenv_values(CONFIG)
    if not (DB / "PG_VERSION").is_file():
        pw = DATA / (".init-" + secrets.token_hex(5))
        try:
            pw.write_text(cfg["PG_PASSWORD"] + "\n")
            tool(
                "initdb",
                "-D",
                DB,
                "--username=workbench",
                "--auth=scram-sha-256",
                "--pwfile=" + str(pw),
                "--no-locale",
                "-E",
                "UTF8",
            )
        finally:
            pw.unlink(missing_ok=True)
    if not (DB / "postmaster.pid").is_file():
        tool(
            "pg_ctl",
            "-D",
            DB,
            "-o",
            f"-p {PORT} -h 127.0.0.1 -c max_connections=50 -c shared_buffers=64MB",
            "-l",
            DATA / "pg.log",
            "-w",
            "start",
        )
    with psycopg.connect(
        host="127.0.0.1",
        port=PORT,
        dbname="postgres",
        user="workbench",
        password=cfg["PG_PASSWORD"],
        autocommit=True,
    ) as db:
        if not db.execute("select 1 from pg_roles where rolname='studio_api'").fetchone():
            db.execute(
                sql.SQL("CREATE ROLE studio_api LOGIN PASSWORD {}").format(
                    sql.Literal(cfg["APP_PASSWORD"])
                )
            )
        if not cfg.get("PLATFORM_PASSWORD"):
            cfg["PLATFORM_PASSWORD"] = secrets.token_urlsafe(32)
            set_key(CONFIG, "PLATFORM_PASSWORD", cfg["PLATFORM_PASSWORD"])
        if not db.execute("select 1 from pg_roles where rolname='atoms_platform'").fetchone():
            db.execute(
                sql.SQL("CREATE ROLE atoms_platform LOGIN PASSWORD {}").format(
                    sql.Literal(cfg["PLATFORM_PASSWORD"])
                )
            )
        if not db.execute("select 1 from pg_database where datname='atoms_platform'").fetchone():
            db.execute("CREATE DATABASE atoms_platform OWNER atoms_platform")
            db.execute("REVOKE CONNECT ON DATABASE atoms_platform FROM PUBLIC")
            db.execute("GRANT CONNECT ON DATABASE atoms_platform TO atoms_platform")
        if not cfg.get("PLATFORM_URL"):
            set_key(
                CONFIG,
                "PLATFORM_URL",
                f"postgresql+psycopg://atoms_platform:{cfg['PLATFORM_PASSWORD']}@127.0.0.1:{PORT}/atoms_platform",
            )
        for name in ("studio_dev", "studio_qa", "studio_preview", "studio_upgrade"):
            if not db.execute("select 1 from pg_database where datname=%s", (name,)).fetchone():
                db.execute(
                    sql.SQL("CREATE DATABASE {} OWNER studio_api").format(sql.Identifier(name))
                )
            key = name.upper() + "_URL"
            if not cfg.get(key):
                set_key(
                    CONFIG,
                    key,
                    f"postgresql+psycopg://studio_api:{cfg['APP_PASSWORD']}@127.0.0.1:{PORT}/{name}",
                )
        print("PostgreSQL", db.info.server_version, "ready on loopback", PORT)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stop", action="store_true")
    if parser.parse_args().stop:
        tool("pg_ctl", "-D", DB, "-m", "fast", "-w", "stop")
    else:
        start()
