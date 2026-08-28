from pathlib import Path

from app.crypto import (
    email_fingerprint,
    generate_keypair,
    issue_token,
    load_private_key,
    load_public_key,
    verify_token,
)


def test_token_roundtrip_and_tamper(tmp_path: Path):
    private = tmp_path / "private.pem"
    public = tmp_path / "public.pem"
    assert generate_keypair(private, public)
    assert not generate_keypair(private, public)

    token = issue_token("docentes-2026", load_private_key(private))
    pub = load_public_key(public)
    assert verify_token(token, "docentes-2026", pub)
    assert not verify_token(token, "outra-enquisa", pub)

    tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
    assert not verify_token(tampered, "docentes-2026", pub)


def test_fingerprint_is_per_survey():
    secret = b"x" * 32
    email = "persoa@edu.xunta.gal"
    a = email_fingerprint(secret, "a", email)
    b = email_fingerprint(secret, "b", email)
    assert a != b
    assert a == email_fingerprint(secret, "a", email)
