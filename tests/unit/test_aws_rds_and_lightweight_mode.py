"""Unit tests for Amazon RDS MySQL 8.4 TLS config, structured DB_* env vars, and 1 GiB AWS lightweight mode."""

from __future__ import annotations

import ssl
from pathlib import Path

import pytest

from app.core.config import Settings, get_settings
from app.core.database import build_db_connect_args


@pytest.mark.unit
def test_structured_rds_env_vars_synthesize_url_with_special_chars() -> None:
    cfg = Settings(
        DB_HOST="finguard-sandbox.abc123.us-east-1.rds.amazonaws.com",
        DB_PORT=3306,
        DB_NAME="finguard_ai_db",
        DB_USER="finguard_app",
        DB_PASSWORD="P@ss/word#2026!",
        DB_POOL_SIZE=3,
        DB_MAX_OVERFLOW=2,
        LIGHTWEIGHT_OUTBOX_DIRECT_MODE=True,
        DISABLE_RUNTIME_ML_TRAINING=True,
    )
    assert "mysql+asyncmy://finguard_app:P%40ss%2Fword%232026%21@" in cfg.DATABASE_URL
    assert "finguard-sandbox.abc123.us-east-1.rds.amazonaws.com:3306/finguard_ai_db" in cfg.DATABASE_URL
    assert "mysql+pymysql://finguard_app:P%40ss%2Fword%232026%21@" in cfg.DATABASE_SYNC_URL
    assert cfg.DB_POOL_SIZE == 3
    assert cfg.DB_MAX_OVERFLOW == 2
    assert cfg.LIGHTWEIGHT_OUTBOX_DIRECT_MODE is True
    assert cfg.DISABLE_RUNTIME_ML_TRAINING is True


@pytest.mark.unit
def test_rds_tls_ssl_context_verification_and_missing_bundle_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Missing CA bundle must fail closed (never silently fall back to plaintext!)
    get_settings.cache_clear()
    monkeypatch.setenv("DB_SSL_CA", str(tmp_path / "nonexistent-rds-ca.pem"))
    with pytest.raises(FileNotFoundError):
        build_db_connect_args()

    # Valid system CA file produces verified CERT_REQUIRED + check_hostname SSLContext
    import certifi

    get_settings.cache_clear()
    monkeypatch.setenv("DB_SSL_CA", certifi.where())
    args = build_db_connect_args()
    assert "ssl" in args
    ctx = args["ssl"]
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True
    assert args["connect_timeout"] == 10

    # Clean up cache
    monkeypatch.delenv("DB_SSL_CA", raising=False)
    get_settings.cache_clear()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_sandbox_demo_accounts_endpoint_gated_by_sandbox_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.identity.presentation.router import auth_sandbox_demo_accounts

    monkeypatch.setenv("SANDBOX_MODE", "true")
    monkeypatch.setenv("ALLOW_LOCAL_DEMO_PASSWORD_LOGIN", "true")
    monkeypatch.setenv("SANDBOX_DEMO_PASSWORD", "SandboxUnitTestPw99")
    get_settings.cache_clear()

    res = await auth_sandbox_demo_accounts()
    assert res["enabled"] is True
    assert len(res["accounts"]) == 7
    assert res["accounts"][0]["email"] == "admin@finguard.example"
    assert res["accounts"][0]["password"] == "SandboxUnitTestPw99"
    assert res["accounts"][-1]["email"] == "demo@finguard.example"

    monkeypatch.setenv("ALLOW_LOCAL_DEMO_PASSWORD_LOGIN", "false")
    get_settings.cache_clear()
    disabled = await auth_sandbox_demo_accounts()
    assert disabled["enabled"] is False
    assert disabled["accounts"] == []

    monkeypatch.delenv("SANDBOX_MODE", raising=False)
    monkeypatch.delenv("ALLOW_LOCAL_DEMO_PASSWORD_LOGIN", raising=False)
    monkeypatch.delenv("SANDBOX_DEMO_PASSWORD", raising=False)
    get_settings.cache_clear()
