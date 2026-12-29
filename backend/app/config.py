import base64
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import dotenv_values
from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE = Path(__file__).resolve().parents[1]
TEMPLATE = BASE.parent / "template"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE / ".env", env_file_encoding="utf-8", extra="ignore"
    )
    data_dir: Path = Path("/tmp/atoms") if os.getenv("VERCEL") else BASE / ".atoms"
    worker_secret: SecretStr | None = None
    worker_url: str = ""
    vercel_cli: str = ""
    hosted: bool = bool(os.getenv("VERCEL"))
    demo_access_key: SecretStr | None = None
    database_url: str = ""
    openai_api_key: SecretStr | None = None
    openai_api_base: str = ""
    openai_model: str = "gpt-6.1-sol" if os.getenv("VERCEL") else ""
    router_model: str = "gpt-6-luna" if os.getenv("VERCEL") else ""
    leader_model: str = Field(
        default="gpt-6.3-astra" if os.getenv("VERCEL") else "",
        validation_alias=AliasChoices("ATOMS_LEADER_MODEL", "leader_model"),
    )
    light_leader_model: str = Field(
        default="gpt-6.1-sol" if os.getenv("VERCEL") else "",
        validation_alias=AliasChoices("ATOMS_LIGHT_LEADER_MODEL", "light_leader_model"),
    )
    engineer_model: str = Field(
        default="",
        validation_alias=AliasChoices("ATOMS_ENGINEER_MODEL", "engineer_model"),
    )
    qa_model: str = Field(
        default="gpt-6.1-terra" if os.getenv("VERCEL") else "",
        validation_alias=AliasChoices("ATOMS_QA_MODEL", "qa_model"),
    )
    vercel_token: SecretStr | None = None
    vercel_team_id: str = ""
    vercel_project_id: str = ""
    sandbox_timeout: int = Field(default=1200, ge=120, le=2700)
    browser_channel: str = "msedge"
    secure_cookie: bool = bool(os.getenv("VERCEL"))
    allow_ai: bool = True
    fullstack: bool = True

    @property
    def url(self):
        if (
            not self.database_url
            and not self.hosted
            and self.data_dir == BASE / ".atoms"
            and (self.data_dir / "platform-pg.enabled").is_file()
        ):
            return dotenv_values(self.data_dir / ".env.postgres")["PLATFORM_URL"]
        url = self.database_url or "sqlite:///" + (self.data_dir / "platform.sqlite3").as_posix()
        if url.startswith(("postgres://", "postgresql://")):
            return "postgresql+psycopg://" + url.split("://", 1)[1]
        if not url.startswith(("postgresql+psycopg://", "sqlite:///")):
            raise ValueError("Expected PostgreSQL or local SQLite")
        return url

    @property
    def ai(self):
        return bool(self.allow_ai and self.openai_api_key and self.openai_model.strip())

    @property
    def cloud(self):
        return bool(
            self.hosted
            or (self.vercel_team_id and self.vercel_project_id and self.vercel_token)
            or (
                not self.hosted
                and (BASE.parent / ".vercel/project.json").exists()
                and (BASE.parent / ".env.local").exists()
            )
        )

    def credentials(self):
        if self.hosted and not self.vercel_token:
            from vercel.oidc import get_credentials

            auth = get_credentials()
            return auth.token, auth.team_id, auth.project_id
        if self.vercel_token:
            return self.vercel_token.get_secret_value(), self.vercel_team_id, self.vercel_project_id
        project = json.loads((BASE.parent / ".vercel/project.json").read_text())
        token = dotenv_values(BASE.parent / ".env.local")["VERCEL_OIDC_TOKEN"]
        info = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
        if info["exp"] < time.time() + 900:
            # Decode only for refresh scheduling. Vercel verifies the actual credential.
            filename = "vercel.cmd" if os.name == "nt" else "vercel"
            local = BASE.parent / "ops/node_modules/.bin" / filename
            cli = self.vercel_cli or (str(local) if local.is_file() else shutil.which(filename))
            if not cli:
                raise RuntimeError("Refresh .env.local with vercel env pull.")
            with TemporaryDirectory(dir=self.data_dir) as tmp:
                out = Path(tmp) / ".env.local"
                subprocess.run(
                    [cli, "env", "pull", str(out), "--environment", "development", "--yes"],
                    cwd=BASE.parent,
                    timeout=45,
                    capture_output=True,
                    check=True,
                )
                token = dotenv_values(out)["VERCEL_OIDC_TOKEN"]
                if not token:
                    raise RuntimeError("Vercel did not return a credential.")
                from dotenv import set_key

                set_key(BASE.parent / ".env.local", "VERCEL_OIDC_TOKEN", token)
        return token, project["orgId"], project["projectId"]
