from app.crypto import (
    email_fingerprint,
    generate_keypair_pem,
    issue_token,
    load_private_key_pem,
    load_public_key_pem,
    verify_token,
)


def test_token_roundtrip_and_tamper():
    private_pem, public_pem = generate_keypair_pem()
    token = issue_token("docentes-2026", load_private_key_pem(private_pem))
    pub = load_public_key_pem(public_pem)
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
