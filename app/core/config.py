"""Twelve-Factor application settings validated via Pydantic v2."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal
from urllib.parse import quote_plus

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized, strongly-typed configuration for FinGuard AI Backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    APP_NAME: str = "FinGuard AI"
    APP_ENV: Literal["development", "test", "sandbox"] = "development"
    APP_DEBUG: bool = False
    APP_VERSION: str = "1.0.0"
    API_V1_PREFIX: str = "/api/v1"
    SANDBOX_MODE: bool = True
    ALLOW_SANDBOX_RESET: bool = False

    # MySQL 8.4 LTS (supports either full DATABASE_URL or structured Amazon RDS DB_* env vars)
    DB_HOST: str = ""
    DB_PORT: int = Field(default=3306, ge=1, le=65535)
    DB_NAME: str = "finguard_ai_db"
    DB_USER: str = ""
    DB_PASSWORD: str = ""
    DB_SSL_CA: str = ""
    DB_CONNECT_TIMEOUT: int = Field(default=10, ge=2, le=60)
    DB_POOL_TIMEOUT: int = Field(default=15, ge=5, le=120)
    DATABASE_URL: str = (
        "mysql+asyncmy://finguard_app:change_me_local_mysql_password"
        "@127.0.0.1:3307/finguard_ai_db?charset=utf8mb4"
    )
    DATABASE_SYNC_URL: str = (
        "mysql+pymysql://finguard_app:change_me_local_mysql_password"
        "@127.0.0.1:3307/finguard_ai_db?charset=utf8mb4"
    )
    MIGRATION_DATABASE_URL: str = ""
    DB_POOL_SIZE: int = Field(default=15, ge=1, le=100)
    DB_MAX_OVERFLOW: int = Field(default=20, ge=0, le=100)
    DB_POOL_RECYCLE: int = Field(default=1800, ge=60)

    # Redis
    REDIS_URL: str = "redis://:change_me_local_redis_password@127.0.0.1:6380/0"

    # RabbitMQ / Celery & Lightweight 1 GiB EC2 Direct RDS Outbox Mode
    CELERY_BROKER_URL: str = (
        "amqp://finguard_mq:change_me_local_rabbit_password@127.0.0.1:5673/finguard"
    )
    CELERY_RESULT_BACKEND: str = "redis://:change_me_local_redis_password@127.0.0.1:6380/1"
    CELERY_TASK_ALWAYS_EAGER: bool = False
    LIGHTWEIGHT_OUTBOX_DIRECT_MODE: bool = False
    OUTBOX_MAX_ATTEMPTS: int = Field(default=5, ge=1, le=20)
    DISABLE_RUNTIME_ML_TRAINING: bool = False

    # Sessions, Cookies & CSRF
    SESSION_SECRET_KEY: str = (
        "change_me_32_byte_hex_session_secret_key_for_local_dev_only"  # noqa: S105
    )
    SESSION_COOKIE_NAME: str = "finguard_session"
    CSRF_COOKIE_NAME: str = "finguard_csrf"
    SESSION_TTL_SECONDS: int = Field(default=28800, ge=300, le=86400)
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"
    CORS_ORIGINS: str = (
        "http://localhost:8088,http://127.0.0.1:8088,"
        "http://localhost:3000,http://127.0.0.1:3000,"
        "http://localhost:5173,http://127.0.0.1:5173"
    )

    # OIDC (Keycloak locally / Cognito in AWS sandbox)
    OIDC_PROVIDER: Literal["keycloak", "cognito"] = "keycloak"
    OIDC_ISSUER_URL: str = "http://localhost:8180/realms/finguard"
    OIDC_INTERNAL_ISSUER_URL: str = "http://keycloak:8080/realms/finguard"
    OIDC_CLIENT_ID: str = "finguard-web"
    OIDC_CLIENT_SECRET: str = "finguard-local-dev-client-secret"  # noqa: S105
    OIDC_REDIRECT_URI: str = "http://localhost:8000/api/v1/auth/callback"
    OIDC_AUDIENCE: str = "finguard-web"
    FRONTEND_BASE_URL: str = "http://localhost:8088"
    ALLOW_LOCAL_DEMO_PASSWORD_LOGIN: bool = True
    SANDBOX_DEMO_PASSWORD: str = ""  # noqa: S105

    # Paystack Test Mode ONLY
    PAYSTACK_SECRET_KEY: str = "sk_test_sandbox_placeholder"  # noqa: S105
    PAYSTACK_WEBHOOK_SECRET: str = "whsec_test_sandbox_placeholder"  # noqa: S105
    PAYSTACK_BASE_URL: str = "https://api.paystack.co"

    # Storage (local or private S3)
    STORAGE_BACKEND: Literal["local", "s3"] = "local"
    LOCAL_STORAGE_PATH: str = "./local_storage"
    S3_BUCKET_NAME: str = ""
    AWS_REGION: str = "us-east-1"

    # SMTP (Mailpit locally)
    SMTP_HOST: str = "127.0.0.1"
    SMTP_PORT: int = 1026
    SMTP_FROM_EMAIL: str = "alerts@finguard.example"

    # Machine Learning & MLflow
    ML_ARTIFACTS_DIR: str = "./ml/artifacts"
    MLFLOW_TRACKING_URI: str = "file:./mlruns"
    ML_INFERENCE_TIMEOUT_SECONDS: float = Field(default=1.5, gt=0.1, le=30.0)
    ML_FALLBACK_MODE: Literal["RULES_ONLY_REVIEW", "UNAVAILABLE"] = "RULES_ONLY_REVIEW"

    # Rate Limiting
    RATE_LIMIT_REQUESTS_PER_MINUTE: int = Field(default=600, ge=10)

    # Observability
    OTEL_EXPORTER_OTLP_ENDPOINT: str = ""
    LOG_LEVEL: str = "INFO"
    PROMETHEUS_ENABLED: bool = True

    @field_validator("PAYSTACK_SECRET_KEY")
    @classmethod
    def reject_live_paystack_key(cls, value: str) -> str:
        """Hard security guardrail: never accept live Paystack credentials."""
        if value and value.strip().startswith("sk_live_"):
            raise ValueError(
                "Live Paystack secret keys (sk_live_*) are strictly prohibited in FinGuard AI."
            )
        return value

    @model_validator(mode="after")
    def assemble_rds_database_urls(self) -> Settings:
        """Synthesize asyncmy/pymysql URLs cleanly when structured DB_HOST/DB_USER/DB_PASSWORD are set."""
        if self.DB_HOST and self.DB_USER and self.DB_PASSWORD:
            user_enc = quote_plus(self.DB_USER)
            pass_enc = quote_plus(self.DB_PASSWORD)
            db_enc = quote_plus(self.DB_NAME)
            self.DATABASE_URL = (
                f"mysql+asyncmy://{user_enc}:{pass_enc}@{self.DB_HOST}:{self.DB_PORT}"
                f"/{db_enc}?charset=utf8mb4"
            )
            self.DATABASE_SYNC_URL = (
                f"mysql+pymysql://{user_enc}:{pass_enc}@{self.DB_HOST}:{self.DB_PORT}"
                f"/{db_enc}?charset=utf8mb4"
            )
        return self

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
