"""Tamper-evident hash-chained audit logging service."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import compute_audit_event_hash
from app.core.telemetry import get_correlation_id
from app.core.uuidv7 import generate_uuid7
from app.modules.audit.infrastructure.models import AuditLogModel

GENESIS_HASH = "0" * 64


async def record_audit_event(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID | None,
    actor_id: uuid.UUID | None,
    actor_type: str = "USER",
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    ip_address: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLogModel:
    """Append a hash-chained audit record inside the active transaction."""
    prev_stmt = (
        select(AuditLogModel.event_hash)
        .where(AuditLogModel.organization_id == organization_id)
        .order_by(desc(AuditLogModel.id))
        .limit(1)
    )
    prev_hash = (await session.execute(prev_stmt)).scalar_one_or_none() or GENESIS_HASH

    event_id = generate_uuid7()
    # Truncate microseconds to match MySQL DATETIME second precision for exact hash round-trip.
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    canonical_payload = {
        "id": str(event_id),
        "organization_id": str(organization_id) if organization_id else None,
        "actor_id": str(actor_id) if actor_id else None,
        "actor_type": actor_type,
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "details": details or {},
        "created_at": now.isoformat(),
    }
    event_hash = compute_audit_event_hash(prev_hash, canonical_payload)

    row = AuditLogModel(
        id=event_id,
        organization_id=organization_id,
        actor_id=actor_id,
        actor_type=actor_type,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        ip_address=ip_address,
        correlation_id=get_correlation_id() or None,
        details_json=details or {},
        previous_hash=prev_hash,
        event_hash=event_hash,
        created_at=now,
    )
    session.add(row)
    await session.flush()
    return row


async def verify_audit_chain(
    session: AsyncSession, organization_id: uuid.UUID
) -> tuple[bool, int, str | None]:
    """Verify hash-chain continuity across an organization's audit records."""
    stmt = (
        select(AuditLogModel)
        .where(AuditLogModel.organization_id == organization_id)
        .order_by(AuditLogModel.id.asc())
    )
    rows = list((await session.execute(stmt)).scalars().all())
    expected_prev = GENESIS_HASH
    for row in rows:
        if row.previous_hash != expected_prev:
            return False, len(rows), f"Chain link mismatch at audit record {row.id}"
        canonical_payload = {
            "id": str(row.id),
            "organization_id": str(row.organization_id) if row.organization_id else None,
            "actor_id": str(row.actor_id) if row.actor_id else None,
            "actor_type": row.actor_type,
            "action": row.action,
            "resource_type": row.resource_type,
            "resource_id": row.resource_id,
            "details": row.details_json or {},
            "created_at": row.created_at.replace(microsecond=0).isoformat(),
        }
        recomputed = compute_audit_event_hash(row.previous_hash, canonical_payload)
        if recomputed != row.event_hash:
            return False, len(rows), f"Hash tamper detected at audit record {row.id}"
        expected_prev = row.event_hash
    return True, len(rows), None
