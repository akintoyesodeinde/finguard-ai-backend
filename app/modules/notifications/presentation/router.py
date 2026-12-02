"""In-app notifications endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_principal
from app.core.database import get_db_session
from app.core.exceptions import NotFoundError
from app.modules.identity.domain.rbac import AuthenticatedPrincipal
from app.modules.notifications.infrastructure.models import NotificationModel

router = APIRouter(tags=["Notifications"])


@router.get("/notifications")
async def list_notifications(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(NotificationModel)
            .where(
                NotificationModel.organization_id == principal.organization_id,
                NotificationModel.user_id == principal.actor_id,
            )
            .order_by(desc(NotificationModel.created_at))
            .limit(50)
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": str(n.id),
                "type": n.type,
                "channel": n.channel,
                "title": n.title,
                "message": n.message,
                "status": n.status,
                "read_at": n.read_at.isoformat() if n.read_at else None,
                "created_at": n.created_at.isoformat(),
            }
            for n in rows
        ]
    }


@router.post("/notifications/{notification_id}/read")
async def mark_notification_read(
    notification_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    notif = (
        await session.execute(
            select(NotificationModel).where(
                NotificationModel.id == notification_id,
                NotificationModel.organization_id == principal.organization_id,
                NotificationModel.user_id == principal.actor_id,
            )
        )
    ).scalar_one_or_none()
    if notif is None:
        raise NotFoundError("Notification not found.")
    notif.status = "READ"
    notif.read_at = datetime.now(UTC).replace(tzinfo=None)
    await session.commit()
    return {"id": str(notif.id), "status": notif.status}
