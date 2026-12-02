"""Liveness, readiness, and dependency health endpoints (Phase 18 & 19)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import check_database_health, get_db_session
from app.infrastructure.messaging.models import OutboxEventModel
from app.infrastructure.persistence.redis_cache import get_redis_cache
from ml.inference.engine import get_inference_engine

router = APIRouter(tags=["System Health"])


@router.get("/health/live")
async def health_live() -> dict[str, Any]:
    settings = get_settings()
    return {
        "status": "alive",
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": "SANDBOX" if settings.SANDBOX_MODE else settings.APP_ENV,
        "timestamp_utc": datetime.now(UTC).isoformat(),
    }


@router.get("/health/ready")
async def health_ready(
    response: Response,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    db_ok = await check_database_health()
    redis_ok = await get_redis_cache().ping()
    ml_engine = get_inference_engine()
    ml_ok = ml_engine.is_ready()

    outbox_backlog = 0
    if db_ok:
        try:
            outbox_backlog = int(
                (
                    await session.execute(
                        select(func.count(OutboxEventModel.id)).where(
                            OutboxEventModel.published_at.is_(None)
                        )
                    )
                ).scalar_one()
            )
        except Exception:
            outbox_backlog = -1

    # MySQL is the authoritative system of record; if MySQL is down, readiness MUST be 503
    ready = db_ok
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": "ready" if ready else "degraded",
        "dependencies": {
            "mysql": {"status": "up" if db_ok else "down", "authoritative": True},
            "redis": {"status": "up" if redis_ok else "degraded", "authoritative": False},
            "ml_inference": {
                "status": "up" if ml_ok else "fallback",
                "active_model_version": ml_engine.active_version,
            },
            "outbox": {"unpublished_events": outbox_backlog},
        },
        "timestamp_utc": datetime.now(UTC).isoformat(),
    }
