import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.crypto import generate_keypair_pem, load_public_key_pem, verify_token
from app.main import app


class FakeMailer:
    def __init__(self):
        self.sent = []

    def send_token(self, recipient, survey, token):
        self.sent.append((recipient, survey.survey_id, token))


def test_issue_once_without_storing_email_or_token(tmp_path: Path, monkeypatch):
    private_pem, public_pem = generate_keypair_pem()
    db = tmp_path / "auth.db"
    cfg = tmp_path / "config.yml"
    cfg.write_text(
        f"""
app:
  database_path: "{db}"
  max_emails_per_minute: 0
security:
  hmac_secret: "{'x' * 48}"
smtp:
  host: "smtp.invalid"
  port: 587
  security: "starttls"
  username: "test-user"
  password: "test-password"
  from_email: "test@example.org"
surveys:
  docentes-2026:
    enabled: true
    title: "Test"
    description: ""
    allowed_domains: ["edu.xunta.gal"]
    form_url: "https://example.org/form"
    email_subject: "Code"
    email_body: |
      Token: {{token}}
      Form: {{form_url}}
    signing:
      private_key: |
{''.join('        ' + line for line in private_pem.splitlines(True))}
      public_key: |
{''.join('        ' + line for line in public_pem.splitlines(True))}
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("CONFIG_PATH", str(cfg))

    fake = FakeMailer()
    with TestClient(app) as client:
        app.state.mailer = fake
        r = client.post("/s/docentes-2026", data={"email": "PERSOA@edu.xunta.gal"})
        assert r.status_code == 200
        assert len(fake.sent) == 1
        recipient, survey_id, token = fake.sent[0]
        assert recipient == "persoa@edu.xunta.gal"
        assert survey_id == "docentes-2026"
        assert verify_token(token, survey_id, load_public_key_pem(public_pem))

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
