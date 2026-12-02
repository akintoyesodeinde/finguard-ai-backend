"""Security primitives: Argon2 hashing, PKCE, standard OIDC JWKS validation, MFA, CSRF & SHA-256."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from typing import Any

import jwt
import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from jwt import PyJWKClient

_password_hasher = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)


def hash_secret(plain_value: str) -> str:
    """Hash passwords or API client secrets using Argon2id."""
    return _password_hasher.hash(plain_value)


def verify_secret(hashed_value: str, plain_value: str) -> bool:
    """Verify an Argon2id secret hash safely."""
    try:
        return _password_hasher.verify(hashed_value, plain_value)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def sha256_hex(data: bytes | str) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def canonical_json_hash(payload: Any) -> str:
    """Deterministic SHA-256 digest of a JSON-serializable payload."""
    serialized = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    )
    return sha256_hex(serialized)


def constant_time_equals(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def verify_hmac_sha512(raw_body: bytes, secret: str, expected_signature: str) -> bool:
    """Constant-time HMAC-SHA512 verification (used for Paystack Test Mode webhooks)."""
    if not secret or not expected_signature:
        return False
    computed = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(computed.lower(), expected_signature.strip().lower())


def generate_opaque_token(nbytes: int = 32) -> str:
    """Generate cryptographically secure URL-safe opaque token."""
    return secrets.token_urlsafe(nbytes)


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE S256 (code_verifier, code_challenge)."""
    code_verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return code_verifier, code_challenge


def generate_totp_secret() -> str:
    return pyotp.random_base32()


def verify_totp_code(secret: str, code: str) -> bool:
    if not secret or not code:
        return False
    totp = pyotp.TOTP(secret)
    return bool(totp.verify(code.strip(), valid_window=1))


def verify_oidc_jwt(
    *,
    token: str,
    jwks_uri: str,
    issuer: str,
    audience: str,
) -> dict[str, Any]:
    """Verify an OIDC JWT using standard PyJWT + provider JWKS (no custom JWT crypto)."""
    jwk_client = PyJWKClient(jwks_uri)
    signing_key = jwk_client.get_signing_key_from_jwt(token)
    claims: dict[str, Any] = jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256", "ES256"],
        issuer=issuer,
        audience=audience,
        options={"require": ["exp", "iat", "iss", "sub"]},
    )
    return claims


def compute_audit_event_hash(previous_hash: str, event_payload: dict[str, Any]) -> str:
    """Compute chained SHA-256 hash for tamper-evident audit logging."""
    canonical = json.dumps(event_payload, sort_keys=True, separators=(",", ":"), default=str)
    return sha256_hex(f"{previous_hash}|{canonical}")
