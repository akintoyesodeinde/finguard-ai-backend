"""Idempotent Celery background consumer tasks with bounded exponential backoff + jitter."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.core.database import get_session_factory
from app.core.telemetry import get_logger
from app.core.uuidv7 import generate_uuid7
from app.infrastructure.messaging.outbox import claim_event_for_consumer
from app.infrastructure.providers.email_sender import send_sandbox_email
from app.modules.identity.infrastructure.models import (
    MembershipRoleModel,
    RoleModel,
    UserModel,
)
from app.modules.notifications.infrastructure.models import NotificationModel
from app.modules.organizations.infrastructure.models import OrganizationMembershipModel
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


async def _handle_domain_event_async(consumer_name: str, envelope: dict[str, Any]) -> dict[str, Any]:
    event_id = uuid.UUID(str(envelope["event_id"]))
    org_id = uuid.UUID(str(envelope["organization_id"])) if envelope.get("organization_id") else None
    event_type = str(envelope.get("event_type", "UNKNOWN"))
    data = envelope.get("data") or {}

    factory = get_session_factory()
    async with factory() as session:
        claimed = await claim_event_for_consumer(
            session,
            consumer_name=consumer_name,
            event_id=event_id,
            organization_id=org_id,
        )
        if not claimed:
            logger.info("duplicate_event_ignored", consumer=consumer_name, event_id=str(event_id))
            return {"status": "DUPLICATE_IGNORED", "event_id": str(event_id)}

        if event_type in {
            "FraudAlertCreated",
            "InvestigationCaseOpened",
            "InvestigationCaseResolved",
            "ModelPromotionApproved",
            "ModelDriftDetected",
        } and org_id is not None:
            # Notify organization Risk Managers & Fraud Analysts (in-app + Mailpit sandbox email)
            recipients = (
                await session.execute(
                    select(UserModel)
                    .join(OrganizationMembershipModel, OrganizationMembershipModel.user_id == UserModel.id)
                    .join(MembershipRoleModel, MembershipRoleModel.membership_id == OrganizationMembershipModel.id)
                    .join(RoleModel, RoleModel.id == MembershipRoleModel.role_id)
                    .where(
                        OrganizationMembershipModel.organization_id == org_id,
                        OrganizationMembershipModel.status == "ACTIVE",
                        RoleModel.name.in_(["RISK_MANAGER", "FRAUD_ANALYST", "COMPLIANCE_OFFICER"]),
                    )
                    .distinct()
                )
            ).scalars().all()
            title = f"FinGuard Event: {event_type}"
            msg = f"Event {event_type} recorded for organization {org_id}. Details: {data}"
            now = datetime.now(UTC).replace(tzinfo=None)
            for user in recipients:
                sent = send_sandbox_email(user.email, title, msg)
                session.add(
                    NotificationModel(
                        id=generate_uuid7(),
                        organization_id=org_id,
                        user_id=user.id,
                        type=event_type,
                        channel="EMAIL_AND_IN_APP" if sent else "IN_APP",
                        title=title,
                        message=msg,
                        status="SENT" if sent else "DELIVERED_IN_APP",
                        metadata_json=data,
                        sent_at=now if sent else None,
                    )
                )

        await session.commit()
        return {"status": "PROCESSED", "event_id": str(event_id), "event_type": event_type}


@celery_app.task(
    name="finguard.process_domain_event",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=60,
    retry_jitter=True,
    max_retries=4,
)
def process_domain_event(self: Any, envelope: dict[str, Any], consumer_name: str = "default_consumer") -> dict[str, Any]:
    """Idempotent Celery event consumer supporting at-least-once delivery."""
    return asyncio.run(_handle_domain_event_async(consumer_name, envelope))
