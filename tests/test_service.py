import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.crypto import generate_keypair, load_public_key, verify_token
from app.main import app


class FakeMailer:
    def __init__(self):
        self.sent = []

    def send_token(self, recipient, survey, token):
        self.sent.append((recipient, survey.survey_id, token))


def test_issue_once_without_storing_email_or_token(tmp_path: Path, monkeypatch):
    private = tmp_path / "private.pem"
    public = tmp_path / "public.pem"
    generate_keypair(private, public)
    db = tmp_path / "auth.db"
    cfg = tmp_path / "surveys.yml"
    cfg.write_text(
        f"""
app:
  database_path: "{db}"
  hmac_secret_env: "TEST_HMAC_SECRET"
  max_emails_per_minute: 0
smtp:
  host: "smtp.invalid"
  port: 587
  security: "starttls"
  from_email: "test@example.org"
surveys:
  docentes-2026:
    enabled: true
    title: "Test"
    description: ""
    allowed_domains: ["edu.xunta.gal"]
    form_url: "https://example.org/form"
    private_key: "{private}"
    public_key: "{public}"
    email_subject: "Code"
    email_body: |
      Token: {{token}}
      Form: {{form_url}}
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("CONFIG_PATH", str(cfg))
    monkeypatch.setenv("TEST_HMAC_SECRET", "x" * 48)

    fake = FakeMailer()
    with TestClient(app) as client:
        app.state.mailer = fake
        r = client.post("/s/docentes-2026", data={"email": "PERSOA@edu.xunta.gal"})
        assert r.status_code == 200
        assert len(fake.sent) == 1
        recipient, survey_id, token = fake.sent[0]
        assert recipient == "persoa@edu.xunta.gal"
        assert survey_id == "docentes-2026"
        assert verify_token(token, survey_id, load_public_key(public))

        # A second request for the same normalized address must not issue again.
        r = client.post("/s/docentes-2026", data={"email": "persoa@EDU.XUNTA.GAL"})
        assert r.status_code == 200
        assert len(fake.sent) == 1

    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT survey_id, email_hmac FROM issued").fetchall()
        columns = [row[1] for row in conn.execute("PRAGMA table_info(issued)")]
    assert len(rows) == 1
    assert columns == ["survey_id", "email_hmac"]
    serialized = db.read_bytes()
    assert b"persoa@edu.xunta.gal" not in serialized
    assert token.encode() not in serialized
