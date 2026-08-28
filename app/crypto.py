from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from pathlib import Path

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


def generate_keypair(private_path: Path, public_path: Path) -> bool:
    """Generate an Ed25519 keypair. Returns False when both files already exist."""
    if private_path.exists() or public_path.exists():
        if private_path.exists() and public_path.exists():
            return False
        raise RuntimeError(
            f"Only one key file exists ({private_path}, {public_path}); refusing to overwrite"
        )

    private_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.parent.mkdir(parents=True, exist_ok=True)

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()

    private_path.write_bytes(
        private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    public_path.write_bytes(
        public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    private_path.chmod(0o600)
    public_path.chmod(0o644)
    return True


def load_private_key(path: Path) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise TypeError(f"Private key at {path} is not Ed25519")
    return key


def load_public_key(path: Path) -> Ed25519PublicKey:
    key = serialization.load_pem_public_key(path.read_bytes())
    if not isinstance(key, Ed25519PublicKey):
        raise TypeError(f"Public key at {path} is not Ed25519")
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
        # Re-encoding catches non-canonical base64 variants.
        if _b64u_encode(nonce) != nonce_b64 or _b64u_encode(signature) != signature_b64:
            return False
        public_key.verify(signature, _payload(survey_id, nonce_b64))
        return True
    except (ValueError, InvalidSignature):
        return False
