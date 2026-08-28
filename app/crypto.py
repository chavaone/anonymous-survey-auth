from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

TOKEN_VERSION = "v1"
NONCE_BYTES = 16


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64u_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def email_fingerprint(secret: bytes, survey_id: str, normalized_email: str) -> bytes:
    """Pseudonymous per-survey identifier; never store the email itself."""
    message = survey_id.encode("utf-8") + b"\0" + normalized_email.encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).digest()


def generate_keypair_pem() -> tuple[str, str]:
    """Generate an Ed25519 keypair serialized as PEM strings."""
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    public_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    return private_pem, public_pem


def load_private_key_pem(pem: str) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(pem.encode("ascii"), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise TypeError("Configured private key is not Ed25519")
    return key


def load_public_key_pem(pem: str) -> Ed25519PublicKey:
    key = serialization.load_pem_public_key(pem.encode("ascii"))
    if not isinstance(key, Ed25519PublicKey):
        raise TypeError("Configured public key is not Ed25519")
    return key


def _payload(survey_id: str, nonce_b64: str) -> bytes:
    # survey_id is signed as well: tokens cannot be moved between surveys.
    return f"{TOKEN_VERSION}|{survey_id}|{nonce_b64}".encode("ascii")


def issue_token(survey_id: str, private_key: Ed25519PrivateKey) -> str:
    nonce_b64 = _b64u_encode(secrets.token_bytes(NONCE_BYTES))
    signature = private_key.sign(_payload(survey_id, nonce_b64))
    return f"{TOKEN_VERSION}.{survey_id}.{nonce_b64}.{_b64u_encode(signature)}"


def verify_token(token: str, expected_survey_id: str, public_key: Ed25519PublicKey) -> bool:
    try:
        version, survey_id, nonce_b64, signature_b64 = token.strip().split(".")
        if version != TOKEN_VERSION or survey_id != expected_survey_id:
            return False
        nonce = _b64u_decode(nonce_b64)
        signature = _b64u_decode(signature_b64)
        if len(nonce) != NONCE_BYTES or len(signature) != 64:
            return False
        if _b64u_encode(nonce) != nonce_b64 or _b64u_encode(signature) != signature_b64:
            return False
        public_key.verify(signature, _payload(survey_id, nonce_b64))
        return True
    except (ValueError, InvalidSignature):
        return False
