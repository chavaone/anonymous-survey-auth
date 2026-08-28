from pathlib import Path
from types import SimpleNamespace

import yaml

from app.cli import cmd_init_config, cmd_init_keys
from app.config import load_config
from app.crypto import load_public_key_pem


def test_init_config_and_keys(tmp_path: Path):
    example = tmp_path / "example.yml"
    example.write_text(
        """
app:
  database_path: /data/auth.db
  max_emails_per_minute: 0
security:
  hmac_secret: CHANGE_ME
smtp:
  host: smtp.example.org
  port: 587
  security: starttls
  username: user
  password: pass
  from_email: test@example.org
surveys:
  test-2026:
    enabled: true
    allowed_domains: [edu.xunta.gal]
    form_url: https://example.org/form
    email_body: "Token: {token}"
    signing:
      private_key: ""
      public_key: ""
""",
        encoding="utf-8",
    )
    config = tmp_path / "config.yml"
    assert cmd_init_config(SimpleNamespace(config=str(config), example=str(example))) == 0
    raw = yaml.safe_load(config.read_text())
    assert len(raw["security"]["hmac_secret"]) >= 32

    assert cmd_init_keys(SimpleNamespace(config=str(config), survey=None)) == 0
    settings = load_config(config)
    survey = settings.surveys["test-2026"]
    assert "BEGIN PRIVATE KEY" in survey.private_key_pem
    load_public_key_pem(survey.public_key_pem)
