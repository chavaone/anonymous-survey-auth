from pathlib import Path

from app.db import claim_email, init_db, release_email


def test_claim_is_unique(tmp_path: Path):
    db = tmp_path / "auth.db"
    init_db(db)
    fp = b"x" * 32
    assert claim_email(db, "survey", fp)
    assert not claim_email(db, "survey", fp)
    assert claim_email(db, "another", fp)
    release_email(db, "survey", fp)
    assert claim_email(db, "survey", fp)
