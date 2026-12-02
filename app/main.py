"""FinGuard AI FastAPI ASGI application entrypoint."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.api.v1.router import api_v1_router
from app.core.config import get_settings
from app.core.database import dispose_engine
from app.core.exceptions import RateLimitExceededError, register_exception_handlers
from app.core.telemetry import (
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_TOTAL,
    configure_logging,
    configure_telemetry,
    set_correlation_id,
)
from app.infrastructure.persistence.redis_cache import get_redis_cache
from ml.inference.engine import get_inference_engine


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)
    configure_telemetry("finguard-ai-backend")
    get_inference_engine().load_from_manifest()
    yield
    await get_redis_cache().close()
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="FinGuard AI — Financial Fraud Detection & Risk Intelligence API",
        version=settings.APP_VERSION,
        description=(
            "Enterprise multi-tenant financial fraud detection, configurable rules engine, "
            "explainable machine learning (XGBoost, Isolation Forest, SHAP), and risk intelligence "
            "platform operating in controlled SANDBOX advisory mode."
        ),
        docs_url="/docs" if settings.APP_ENV != "production" else None,
        redoc_url="/redoc" if settings.APP_ENV != "production" else None,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "X-CSRF-Token",
            "X-Organization-ID",
            "X-Request-ID",
            "X-Paystack-Signature",
        ],
    )

    @app.middleware("http")
    async def observability_security_and_rate_limit_middleware(
        request: Request, call_next: object
    ) -> Response:
        cid = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        set_correlation_id(cid)
        t0 = time.perf_counter()

        # Basic IP-based rate limiting on API routes (bypassed on health/metrics)
        if request.url.path.startswith(settings.API_V1_PREFIX) and not request.url.path.endswith(
            ("/health/live", "/health/ready")
        ):
            client_ip = request.client.host if request.client else "unknown"
            allowed, _ = await get_redis_cache().check_rate_limit(
                f"ip:{client_ip}",
                limit=settings.RATE_LIMIT_REQUESTS_PER_MINUTE,
                window_seconds=60,
            )
            if not allowed:
                raise RateLimitExceededError("API rate limit exceeded. Please retry later.")

        response: Response = await call_next(request)  # type: ignore[operator]
        duration = time.perf_counter() - t0

        route_obj = request.scope.get("route")
        route_template = route_obj.path if route_obj is not None else request.url.path
        HTTP_REQUESTS_TOTAL.labels(
            method=request.method,
            route=route_template,
            status_code=str(response.status_code),
        ).inc()
        HTTP_REQUEST_DURATION_SECONDS.labels(
            method=request.method,
            route=route_template,
        ).observe(duration)

        # Defense-in-depth security headers
        response.headers["X-Request-ID"] = cid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        return response

    register_exception_handlers(app)
    app.include_router(api_v1_router, prefix=settings.API_V1_PREFIX)

    if settings.PROMETHEUS_ENABLED:

        @app.get("/metrics", include_in_schema=False)
        async def prometheus_metrics() -> Response:
            return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    FastAPIInstrumentor.instrument_app(app)
    return app


app = create_app()
