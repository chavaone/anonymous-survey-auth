from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

SURVEY_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class AppConfig:
    title: str
    database_path: Path
    hmac_secret_env: str
    max_emails_per_minute: int

    def hmac_secret(self) -> bytes:
        value = os.getenv(self.hmac_secret_env, "")
        if len(value) < 32:
            raise ConfigError(
                f"Environment variable {self.hmac_secret_env!r} must contain "
                "a random secret of at least 32 characters"
            )
        return value.encode("utf-8")


@dataclass(frozen=True)
class SMTPConfig:
    host: str
    port: int
    security: str
    username_env: str | None
    password_env: str | None
    from_email: str
    from_name: str
    timeout_seconds: float

    def credentials(self) -> tuple[str | None, str | None]:
        username = os.getenv(self.username_env, "") if self.username_env else None
        password = os.getenv(self.password_env, "") if self.password_env else None
        if bool(username) != bool(password):
            raise ConfigError("SMTP username and password must both be configured, or neither")
        return username or None, password or None


@dataclass(frozen=True)
class SurveyConfig:
    survey_id: str
    enabled: bool
    title: str
    description: str
    allowed_domains: tuple[str, ...]
    form_url: str
    private_key: Path
    public_key: Path
    email_subject: str
    email_body: str


@dataclass(frozen=True)
class Settings:
    app: AppConfig
    smtp: SMTPConfig
    surveys: dict[str, SurveyConfig]


def _mapping(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{name} must be a YAML mapping")
    return value


def load_config(path: str | Path) -> Settings:
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError as exc:
        raise ConfigError(f"Configuration file not found: {path}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from exc

    raw = _mapping(raw, "root")
    app_raw = _mapping(raw.get("app", {}), "app")
    smtp_raw = _mapping(raw.get("smtp", {}), "smtp")
    surveys_raw = _mapping(raw.get("surveys", {}), "surveys")

    app = AppConfig(
        title=str(app_raw.get("title", "Credenciais para enquisas")),
        database_path=Path(str(app_raw.get("database_path", "/data/auth.db"))),
        hmac_secret_env=str(app_raw.get("hmac_secret_env", "HMAC_SECRET")),
        max_emails_per_minute=max(0, int(app_raw.get("max_emails_per_minute", 120))),
    )

    security = str(smtp_raw.get("security", "starttls")).lower()
    if security not in {"starttls", "ssl", "plain"}:
        raise ConfigError("smtp.security must be starttls, ssl or plain")

    smtp = SMTPConfig(
        host=str(smtp_raw.get("host", "")),
        port=int(smtp_raw.get("port", 587)),
        security=security,
        username_env=(str(smtp_raw["username_env"]) if smtp_raw.get("username_env") else None),
        password_env=(str(smtp_raw["password_env"]) if smtp_raw.get("password_env") else None),
        from_email=str(smtp_raw.get("from_email", "")),
        from_name=str(smtp_raw.get("from_name", "Enquisas")),
        timeout_seconds=float(smtp_raw.get("timeout_seconds", 15)),
    )
    if not smtp.host or not smtp.from_email:
        raise ConfigError("smtp.host and smtp.from_email are required")

    surveys: dict[str, SurveyConfig] = {}
    for survey_id, item in surveys_raw.items():
        survey_id = str(survey_id)
        if not SURVEY_ID_RE.fullmatch(survey_id):
            raise ConfigError(
                f"Invalid survey id {survey_id!r}; use lowercase letters, digits, _ or -"
            )
        item = _mapping(item, f"surveys.{survey_id}")
        domains_raw = item.get("allowed_domains", [])
        if not isinstance(domains_raw, list) or not domains_raw:
            raise ConfigError(f"surveys.{survey_id}.allowed_domains must be a non-empty list")
        domains = tuple(str(d).strip().lower().rstrip(".") for d in domains_raw)

        email_body = str(item.get("email_body", ""))
        if "{token}" not in email_body:
            raise ConfigError(f"surveys.{survey_id}.email_body must contain {{token}}")

        survey = SurveyConfig(
            survey_id=survey_id,
            enabled=bool(item.get("enabled", True)),
            title=str(item.get("title", survey_id)),
            description=str(item.get("description", "")),
            allowed_domains=domains,
            form_url=str(item.get("form_url", "")),
            private_key=Path(str(item.get("private_key", f"/keys/{survey_id}-private.pem"))),
            public_key=Path(str(item.get("public_key", f"/keys/{survey_id}-public.pem"))),
            email_subject=str(item.get("email_subject", f"Código de participación — {survey_id}")),
            email_body=email_body,
        )
        surveys[survey_id] = survey

    if not surveys:
        raise ConfigError("At least one survey must be configured")

    return Settings(app=app, smtp=smtp, surveys=surveys)
