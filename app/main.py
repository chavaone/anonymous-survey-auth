from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from email_validator import EmailNotValidError, validate_email
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates

from .config import Settings, SurveyConfig, load_config
from .crypto import email_fingerprint, issue_token, load_private_key_pem, load_public_key_pem
from .db import claim_email, init_db, release_email
from .mailer import Mailer
from .ratelimit import GlobalRateLimiter

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))


@asynccontextmanager
async def lifespan(app: FastAPI):
    config_path = os.getenv("CONFIG_PATH", "/config/config.yml")
    settings = load_config(config_path)
    # Fail at startup if configured signing keys are invalid.
    settings.security.secret_bytes()
    for survey in settings.surveys.values():
        if survey.enabled:
            load_private_key_pem(survey.private_key_pem)
            load_public_key_pem(survey.public_key_pem)

    init_db(settings.app.database_path)
    app.state.settings = settings
    app.state.mailer = Mailer(settings.smtp)
    app.state.limiter = GlobalRateLimiter(settings.app.max_emails_per_minute)
    yield


app = FastAPI(
    title="Survey credential issuer",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)


@app.middleware("http")
async def privacy_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    )
    return response


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _survey_or_404(request: Request, survey_id: str) -> SurveyConfig:
    survey = _settings(request).surveys.get(survey_id)
    if not survey or not survey.enabled:
        raise HTTPException(status_code=404, detail="Survey not found")
    return survey


def _render(request: Request, name: str, **context):
    return templates.TemplateResponse(
        request=request,
        name=name,
        context={"app_title": _settings(request).app.title, **context},
    )


@app.get("/health", response_class=PlainTextResponse, include_in_schema=False)
def health() -> str:
    return "ok\n"


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    surveys = [s for s in _settings(request).surveys.values() if s.enabled]
    return _render(request, "index.html", surveys=surveys)


@app.get("/s/{survey_id}", response_class=HTMLResponse)
def survey_page(request: Request, survey_id: str):
    survey = _survey_or_404(request, survey_id)
    return _render(request, "survey.html", survey=survey, error=None)


@app.post("/s/{survey_id}", response_class=HTMLResponse)
def request_token(
    request: Request,
    survey_id: str,
    email: str = Form(...),
    website: str = Form(""),  # honeypot; humans never fill this field
):
    survey = _survey_or_404(request, survey_id)
    settings = _settings(request)

    # Quietly absorb obvious bot submissions without sending anything.
    if website.strip():
        return _render(request, "sent.html", survey=survey)

    if not request.app.state.limiter.allow():
        return _render(
            request,
            "survey.html",
            survey=survey,
            error="Hai demasiadas solicitudes neste momento. Proba de novo nuns minutos.",
        )

    try:
        normalized = validate_email(email, check_deliverability=False).normalized.casefold()
    except EmailNotValidError:
        return _render(
            request,
            "survey.html",
            survey=survey,
            error="Introduce un enderezo de correo válido.",
        )

    domain = normalized.rsplit("@", 1)[1].rstrip(".")
    if domain not in survey.allowed_domains:
        allowed = ", ".join("@" + d for d in survey.allowed_domains)
        return _render(
            request,
            "survey.html",
            survey=survey,
            error=f"Esta enquisa só admite enderezos {allowed}.",
        )

    fingerprint = email_fingerprint(
        settings.security.secret_bytes(), survey.survey_id, normalized
    )

    # Claim before SMTP so concurrent requests cannot generate two valid tokens.
    # The row contains only the HMAC, never the email or token.
    if not claim_email(settings.app.database_path, survey.survey_id, fingerprint):
        return _render(request, "sent.html", survey=survey)

    try:
        private_key = load_private_key_pem(survey.private_key_pem)
        token = issue_token(survey.survey_id, private_key)
        request.app.state.mailer.send_token(normalized, survey, token)
    except Exception:
        # Explicit delivery failure: let the address try again.
        # Deliberately do not log email or token here.
        release_email(settings.app.database_path, survey.survey_id, fingerprint)
        return _render(
            request,
            "survey.html",
            survey=survey,
            error="Non foi posible enviar o correo. Proba de novo máis tarde.",
        )

    return _render(request, "sent.html", survey=survey)


@app.get("/keys/{survey_id}.pem", response_class=PlainTextResponse)
def public_key(request: Request, survey_id: str):
    survey = _survey_or_404(request, survey_id)
    return PlainTextResponse(
        survey.public_key_pem + ("\n" if not survey.public_key_pem.endswith("\n") else ""),
        media_type="application/x-pem-file",
        headers={"Content-Disposition": f'inline; filename="{survey_id}-public.pem"'},
    )
