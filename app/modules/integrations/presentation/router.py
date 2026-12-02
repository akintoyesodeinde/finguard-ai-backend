"""Paystack Test Mode webhook ingestion & sandbox integration management routes."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_permission
from app.core.config import get_settings
from app.core.database import get_db_session
from app.core.exceptions import NotFoundError, UnauthorizedError, ValidationDomainError
from app.core.security import sha256_hex
from app.core.telemetry import WEBHOOK_VERIFICATION_FAILURES_TOTAL
from app.core.uuidv7 import generate_uuid7
from app.infrastructure.providers.paystack import PaystackTestModeProvider
from app.modules.audit.application.service import record_audit_event
from app.modules.identity.domain.rbac import AuthenticatedPrincipal, PermissionCode
from app.modules.integrations.infrastructure.models import (
    OrganizationIntegrationModel,
    PaymentProviderModel,
    ProviderEventModel,
    WebhookDeliveryModel,
)
from app.modules.transactions.application.service import ingest_transaction_idempotent

router = APIRouter(tags=["Sandbox Integrations & Webhooks"])


class CreateIntegrationRequest(BaseModel):
    provider_code: str = Field(default="PAYSTACK_TEST", pattern=r"^(PAYSTACK_TEST|INTERNAL_SIMULATOR)$")
    display_name: str = Field(min_length=2, max_length=160)
    webhook_secret_ref: str = Field(default="env:PAYSTACK_WEBHOOK_SECRET", max_length=255)
    api_key_ref: str = Field(default="env:PAYSTACK_SECRET_KEY", max_length=255)
    verify_with_provider_api: bool = False


def _resolve_secret_ref(ref: str, default_value: str) -> str:
    """Resolve sandbox secret reference cleanly (supports env: or sandbox local test secrets)."""
    settings = get_settings()
    if ref == "env:PAYSTACK_WEBHOOK_SECRET":
        return settings.PAYSTACK_WEBHOOK_SECRET
    if ref == "env:PAYSTACK_SECRET_KEY":
        return settings.PAYSTACK_SECRET_KEY
    if ref.startswith("sk_live_"):
        raise ValidationDomainError("Live payment credentials are strictly prohibited.")
    return ref or default_value


@router.get("/integrations")
async def list_integrations(
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.ORGANIZATIONS_MANAGE)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(OrganizationIntegrationModel)
            .where(OrganizationIntegrationModel.organization_id == principal.organization_id)
            .order_by(desc(OrganizationIntegrationModel.created_at))
        )
    ).scalars().all()
    events_rows = (
        await session.execute(
            select(ProviderEventModel)
            .where(ProviderEventModel.organization_id == principal.organization_id)
            .order_by(desc(ProviderEventModel.received_at))
            .limit(20)
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": str(i.id),
                "provider_code": i.provider_code,
                "environment": i.environment,
                "display_name": i.display_name,
                "webhook_endpoint": f"/api/v1/webhooks/paystack/{i.id}",
                "status": i.status,
                "config": i.config_json,
                "created_at": i.created_at.isoformat(),
            }
            for i in rows
        ],
        "recent_events": [
            {
                "id": str(e.id),
                "provider_code": e.provider_code,
                "provider_event_id": e.provider_event_id,
                "event_type": e.event_type,
                "status": e.status,
                "transaction_id": str(e.transaction_id) if e.transaction_id else None,
                "received_at": e.received_at.isoformat(),
            }
            for e in events_rows
        ],
    }


@router.post("/integrations", status_code=status.HTTP_201_CREATED)
async def create_integration(
    body: CreateIntegrationRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.ORGANIZATIONS_MANAGE, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    if body.api_key_ref.strip().startswith("sk_live_") or body.webhook_secret_ref.strip().startswith("sk_live_"):
        raise ValidationDomainError("Live Paystack credentials are strictly forbidden in FinGuard AI.")

    provider = (
        await session.execute(
            select(PaymentProviderModel).where(
                PaymentProviderModel.provider_code == body.provider_code
            )
        )
    ).scalar_one_or_none()
    if provider is None:
        raise NotFoundError(f"Payment provider '{body.provider_code}' not registered.")

    integ = OrganizationIntegrationModel(
        id=generate_uuid7(),
        organization_id=principal.organization_id,
        provider_id=provider.id,
        provider_code=provider.provider_code,
        environment="SANDBOX_TEST",
        display_name=body.display_name,
        webhook_secret_ref=body.webhook_secret_ref,
        api_key_ref=body.api_key_ref,
        config_json={"verify_with_provider_api": body.verify_with_provider_api},
        status="ACTIVE",
        created_by=principal.actor_id,
    )
    session.add(integ)
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="INTEGRATION_CREATED",
        resource_type="organization_integration",
        resource_id=str(integ.id),
        details={"provider_code": integ.provider_code, "environment": "SANDBOX_TEST"},
    )
    await session.commit()
    return {
        "id": str(integ.id),
        "provider_code": integ.provider_code,
        "environment": integ.environment,
        "display_name": integ.display_name,
        "webhook_endpoint": f"/api/v1/webhooks/paystack/{integ.id}",
        "status": integ.status,
    }


@router.post("/webhooks/paystack/{integration_id}")
async def receive_paystack_webhook(
    integration_id: uuid.UUID,
    request: Request,
    x_paystack_signature: str | None = Header(default=None, alias="X-Paystack-Signature"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Verify HMAC-SHA512 raw body, persist provider event before ack, dedup & score."""
    raw_body = await request.body()
    payload_hash = sha256_hex(raw_body)

    integ = (
        await session.execute(
            select(OrganizationIntegrationModel).where(
                OrganizationIntegrationModel.id == integration_id,
                OrganizationIntegrationModel.provider_code == "PAYSTACK_TEST",
                OrganizationIntegrationModel.status == "ACTIVE",
            )
        )
    ).scalar_one_or_none()
    if integ is None:
        WEBHOOK_VERIFICATION_FAILURES_TOTAL.labels(provider="paystack_test").inc()
        raise NotFoundError("Active Paystack Test Mode integration not found.")

    settings = get_settings()
    secret_key = _resolve_secret_ref(integ.api_key_ref, settings.PAYSTACK_SECRET_KEY)
    webhook_secret = _resolve_secret_ref(integ.webhook_secret_ref, settings.PAYSTACK_WEBHOOK_SECRET)
    adapter = PaystackTestModeProvider(
        secret_key=secret_key,
        webhook_secret=webhook_secret,
        base_url=settings.PAYSTACK_BASE_URL,
    )

    sig_valid = bool(x_paystack_signature and adapter.verify_webhook(raw_body, x_paystack_signature))
    if not sig_valid:
        WEBHOOK_VERIFICATION_FAILURES_TOTAL.labels(provider="paystack_test").inc()
        session.add(
            WebhookDeliveryModel(
                id=generate_uuid7(),
                organization_id=integ.organization_id,
                integration_id=integ.id,
                external_event_id="INVALID_SIGNATURE",
                payload_hash=payload_hash,
                signature_valid=False,
                http_status=401,
            )
        )
        await session.commit()
        raise UnauthorizedError("Invalid Paystack HMAC-SHA512 webhook signature.")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        raise ValidationDomainError("Malformed JSON webhook body.") from exc

    event_type = str(payload.get("event") or "unknown")
    data = payload.get("data") or {}
    provider_event_id = str(
        data.get("reference") or data.get("id") or payload_hash[:32]
    )

    # Persist authenticated provider_event before acknowledging; UNIQUE prevents duplicate commits
    provider_event = ProviderEventModel(
        id=generate_uuid7(),
        organization_id=integ.organization_id,
        integration_id=integ.id,
        provider_code="PAYSTACK_TEST",
        provider_event_id=provider_event_id,
        event_type=event_type,
        status="RECEIVED",
        payload_json=payload,
    )
    duplicate = False
    try:
        async with session.begin_nested():
            session.add(provider_event)
            await session.flush()
    except IntegrityError:
        duplicate = True

    if duplicate:
        existing_evt = (
            await session.execute(
                select(ProviderEventModel).where(
                    ProviderEventModel.organization_id == integ.organization_id,
                    ProviderEventModel.provider_code == "PAYSTACK_TEST",
                    ProviderEventModel.provider_event_id == provider_event_id,
                )
            )
        ).scalar_one_or_none()
        session.add(
            WebhookDeliveryModel(
                id=generate_uuid7(),
                organization_id=integ.organization_id,
                provider_event_id=existing_evt.id if existing_evt else None,
                integration_id=integ.id,
                external_event_id=provider_event_id,
                payload_hash=payload_hash,
                signature_valid=True,
                http_status=200,
            )
        )
        await session.commit()
        return {
            "received": True,
            "duplicate": True,
            "provider_event_id": provider_event_id,
            "transaction_id": str(existing_evt.transaction_id)
            if (existing_evt and existing_evt.transaction_id)
            else None,
        }

    session.add(
        WebhookDeliveryModel(
            id=generate_uuid7(),
            organization_id=integ.organization_id,
            provider_event_id=provider_event.id,
            integration_id=integ.id,
            external_event_id=provider_event_id,
            payload_hash=payload_hash,
            signature_valid=True,
            http_status=200,
        )
    )

    scoring_result: dict[str, Any] | None = None
    if event_type in {"charge.success", "transfer.success"}:
        normalized = adapter.normalize_event(payload)
        scoring_result, _ = await ingest_transaction_idempotent(
            session,
            organization_id=integ.organization_id,
            api_client_id=integ.id,
            idempotency_key=f"paystack:{provider_event_id}",
            payload=normalized,
            provider_code="PAYSTACK_TEST",
        )
        # Update provider_event status & transaction link
        reloaded = await session.get(ProviderEventModel, provider_event.id)
        if reloaded:
            reloaded.status = "PROCESSED"
            reloaded.transaction_id = uuid.UUID(scoring_result["transaction_id"])
            reloaded.processed_at = datetime.now(UTC).replace(tzinfo=None)
            await session.commit()
    else:
        provider_event.status = "IGNORED_UNSUPPORTED_EVENT"
        provider_event.processed_at = datetime.now(UTC).replace(tzinfo=None)
        await session.commit()

    return {
        "received": True,
        "duplicate": False,
        "provider_event_id": provider_event_id,
        "event_type": event_type,
        "scoring_result": scoring_result,
    }
