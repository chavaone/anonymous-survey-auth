from __future__ import annotations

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
    max_emails_per_minute: int


@dataclass(frozen=True)
class SecurityConfig:
    hmac_secret: str

    def secret_bytes(self) -> bytes:
        if len(self.hmac_secret) < 32:
            raise ConfigError("security.hmac_secret must contain a random secret of at least 32 characters")
        return self.hmac_secret.encode("utf-8")


@dataclass(frozen=True)
class SMTPConfig:
    host: str
    port: int
    security: str
    username: str | None
    password: str | None
    from_email: str
    from_name: str
    timeout_seconds: float

    def credentials(self) -> tuple[str | None, str | None]:
        if bool(self.username) != bool(self.password):
            raise ConfigError("smtp.username and smtp.password must both be configured, or neither")
        return self.username or None, self.password or None


@dataclass(frozen=True)
class SurveyConfig:
    survey_id: str
    enabled: bool
    title: str
    description: str
    allowed_domains: tuple[str, ...]
    form_url: str
    private_key_pem: str
    public_key_pem: str
    email_subject: str
    email_body: str


@dataclass(frozen=True)
class Settings:
    app: AppConfig
    security: SecurityConfig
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
    security_raw = _mapping(raw.get("security", {}), "security")
    smtp_raw = _mapping(raw.get("smtp", {}), "smtp")
    surveys_raw = _mapping(raw.get("surveys", {}), "surveys")

    app = AppConfig(
        title=str(app_raw.get("title", "Credenciais para enquisas")),
        database_path=Path(str(app_raw.get("database_path", "/data/auth.db"))),
        max_emails_per_minute=max(0, int(app_raw.get("max_emails_per_minute", 120))),
    )

    security = SecurityConfig(hmac_secret=str(security_raw.get("hmac_secret", "")))
    security.secret_bytes()  # fail early on weak/missing secrets

    smtp_security = str(smtp_raw.get("security", "starttls")).lower()
    if smtp_security not in {"starttls", "ssl", "plain"}:
        raise ConfigError("smtp.security must be starttls, ssl or plain")

    smtp = SMTPConfig(
        host=str(smtp_raw.get("host", "")),
        port=int(smtp_raw.get("port", 587)),
        security=smtp_security,
        username=(str(smtp_raw["username"]) if smtp_raw.get("username") else None),
        password=(str(smtp_raw["password"]) if smtp_raw.get("password") else None),
        from_email=str(smtp_raw.get("from_email", "")),
        from_name=str(smtp_raw.get("from_name", "Enquisas")),
        timeout_seconds=float(smtp_raw.get("timeout_seconds", 15)),
    )
    if not smtp.host or not smtp.from_email:
        raise ConfigError("smtp.host and smtp.from_email are required")
    smtp.credentials()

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

        signing_raw = _mapping(item.get("signing", {}), f"surveys.{survey_id}.signing")
        private_key_pem = str(signing_raw.get("private_key", "")).strip()
        public_key_pem = str(signing_raw.get("public_key", "")).strip()
        if bool(private_key_pem) != bool(public_key_pem):
            raise ConfigError(
                f"surveys.{survey_id}.signing.private_key and public_key must both be configured, or neither"
            )

        survey = SurveyConfig(
            survey_id=survey_id,
            enabled=bool(item.get("enabled", True)),
            title=str(item.get("title", survey_id)),
            description=str(item.get("description", "")),
            allowed_domains=domains,
            form_url=str(item.get("form_url", "")),
            private_key_pem=private_key_pem,
            public_key_pem=public_key_pem,
            email_subject=str(item.get("email_subject", f"Código de participación — {survey_id}")),
            email_body=email_body,
        )
        if survey.enabled and not (survey.private_key_pem and survey.public_key_pem):
            raise ConfigError(
                f"surveys.{survey_id} is enabled but has no signing keys; run init-keys first"
            )
        surveys[survey_id] = survey

    if not surveys:
        raise ConfigError("At least one survey must be configured")

    return Settings(app=app, security=security, smtp=smtp, surveys=surveys)
