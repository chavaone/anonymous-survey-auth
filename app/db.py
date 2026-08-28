from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS issued (
    survey_id TEXT NOT NULL,
    email_hmac BLOB NOT NULL,
    PRIMARY KEY (survey_id, email_hmac)
) WITHOUT ROWID;
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    return conn


def init_db(path: Path) -> None:
    with connect(path) as conn:
        conn.executescript(SCHEMA)


def claim_email(path: Path, survey_id: str, fingerprint: bytes) -> bool:
    """
    Atomically mark an email fingerprint as having received a credential.

    It is intentionally stored *before* SMTP delivery to prevent concurrent
    requests from producing two valid tokens. release_email() removes it if
    SMTP explicitly fails.
    """
    try:
        with connect(path) as conn:
            conn.execute(
                "INSERT INTO issued (survey_id, email_hmac) VALUES (?, ?)",
                (survey_id, fingerprint),
            )
        return True
    except sqlite3.IntegrityError:
        return False


def release_email(path: Path, survey_id: str, fingerprint: bytes) -> None:
    with connect(path) as conn:
        conn.execute(
            "DELETE FROM issued WHERE survey_id = ? AND email_hmac = ?",
            (survey_id, fingerprint),
        )


def reset_email(path: Path, survey_id: str, fingerprint: bytes) -> bool:
    with connect(path) as conn:
        cur = conn.execute(
            "DELETE FROM issued WHERE survey_id = ? AND email_hmac = ?",
            (survey_id, fingerprint),
        )
        return cur.rowcount > 0
