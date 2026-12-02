"""Unit tests for security primitives: Paystack live-key rejection, HMAC-SHA512, audit hashing & OIDC PKCE."""

from __future__ import annotations

import hashlib
import hmac

import pytest

from app.core.config import Settings
from app.core.security import (
    canonical_json_hash,
    compute_audit_event_hash,
    generate_pkce_pair,
    verify_hmac_sha512,
)
from app.infrastructure.providers.paystack import PaystackTestModeProvider


@pytest.mark.unit
def test_rejects_live_paystack_credentials() -> None:
    with pytest.raises(ValueError, match="sk_live_"):
        Settings(PAYSTACK_SECRET_KEY="sk_live_forbidden_key_12345")
    with pytest.raises(ValueError, match="sk_live_"):
        PaystackTestModeProvider(secret_key="sk_live_forbidden_key_12345")


@pytest.mark.unit
def test_paystack_hmac_sha512_constant_time_verification() -> None:
    secret = "whsec_test_sandbox_secret"
    raw = b'{"event":"charge.success","data":{"reference":"REF-100","amount":500000}}'
    valid_sig = hmac.new(secret.encode(), raw, hashlib.sha512).hexdigest()
    provider = PaystackTestModeProvider(secret_key="sk_test_abc", webhook_secret=secret)
    assert provider.verify_webhook(raw, valid_sig) is True
    assert provider.verify_webhook(raw, "0" * 128) is False
    assert verify_hmac_sha512(raw + b" ", secret, valid_sig) is False


@pytest.mark.unit
def test_pkce_s256_and_canonical_hash() -> None:
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) >= 43
    assert verifier != challenge
    assert canonical_json_hash({"b": 1, "a": 2}) == canonical_json_hash({"a": 2, "b": 1})
    h1 = compute_audit_event_hash("0" * 64, {"action": "TEST"})
    h2 = compute_audit_event_hash(h1, {"action": "TEST_2"})
    assert len(h1) == 64 and h1 != h2
