"""Customer listing and behavioral risk profile endpoints."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_permission
from app.core.database import get_db_session
from app.core.exceptions import NotFoundError
from app.modules.customers.infrastructure.models import (
    BeneficiaryModel,
    CustomerDeviceModel,
    CustomerModel,
    CustomerProfileModel,
)
from app.modules.identity.domain.rbac import AuthenticatedPrincipal, PermissionCode
from app.modules.risk_scoring.infrastructure.models import RiskAssessmentModel
from app.modules.transactions.infrastructure.models import (
    TransactionMetadataModel,
    TransactionModel,
)

router = APIRouter(tags=["Customers & Behavioral Profiles"])


@router.get("/customers")
async def list_customers(
    search: str | None = Query(default=None),
    risk_level: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.TRANSACTIONS_READ)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    stmt = (
        select(CustomerModel, CustomerProfileModel)
        .outerjoin(CustomerProfileModel, CustomerProfileModel.customer_id == CustomerModel.id)
        .where(CustomerModel.organization_id == principal.organization_id)
    )
    if search:
        stmt = stmt.where(CustomerModel.external_reference.ilike(f"%{search}%"))
    if risk_level:
        stmt = stmt.where(CustomerModel.risk_level == risk_level.upper())

    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        await session.execute(
            stmt.order_by(desc(CustomerModel.updated_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()

    return {
        "items": [
            {
                "id": str(c.id),
                "external_reference": c.external_reference,
                "display_name": c.display_name,
                "country": c.country,
                "risk_level": c.risk_level,
                "status": c.status,
                "average_amount": p.average_amount if p else 0,
                "transaction_count": p.transaction_count if p else 0,
                "historical_anomaly_score": float(p.historical_anomaly_score) if p else 0.0,
                "last_transaction_at": (
                    p.last_transaction_at.isoformat() if (p and p.last_transaction_at) else None
                ),
            }
            for c, p in rows
        ],
        "total": int(total),
        "page": page,
        "page_size": page_size,
    }


@router.get("/customers/{customer_id}/risk-profile")
async def get_customer_risk_profile(
    customer_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.TRANSACTIONS_READ)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    customer = (
        await session.execute(
            select(CustomerModel).where(
                CustomerModel.id == customer_id,
                CustomerModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if customer is None:
        raise NotFoundError("Customer not found in active organization.")

    profile = await session.get(CustomerProfileModel, customer.id)
    devices = (
        await session.execute(
            select(CustomerDeviceModel)
            .where(
                CustomerDeviceModel.customer_id == customer.id,
                CustomerDeviceModel.organization_id == principal.organization_id,
            )
            .order_by(desc(CustomerDeviceModel.last_seen_at))
            .limit(20)
        )
    ).scalars().all()

    beneficiaries = (
        await session.execute(
            select(BeneficiaryModel)
            .where(
                BeneficiaryModel.customer_id == customer.id,
                BeneficiaryModel.organization_id == principal.organization_id,
            )
            .order_by(desc(BeneficiaryModel.last_seen_at))
            .limit(20)
        )
    ).scalars().all()

    recent_txns = (
        await session.execute(
            select(TransactionModel, TransactionMetadataModel, RiskAssessmentModel)
            .join(TransactionMetadataModel, TransactionMetadataModel.transaction_id == TransactionModel.id)
            .outerjoin(RiskAssessmentModel, RiskAssessmentModel.transaction_id == TransactionModel.id)
            .where(
                TransactionModel.customer_id == customer.id,
                TransactionModel.organization_id == principal.organization_id,
            )
            .order_by(desc(TransactionModel.occurred_at))
            .limit(25)
        )
    ).all()

    return {
        "customer": {
            "id": str(customer.id),
            "external_reference": customer.external_reference,
            "display_name": customer.display_name,
            "country": customer.country,
            "risk_level": customer.risk_level,
            "status": customer.status,
            "account_opened_at": customer.account_opened_at.isoformat(),
        },
        "behavioral_profile": {
            "average_amount": profile.average_amount if profile else 0,
            "max_amount": profile.max_amount if profile else 0,
            "transaction_count": profile.transaction_count if profile else 0,
            "failed_transaction_count": profile.failed_transaction_count if profile else 0,
            "historical_anomaly_score": float(profile.historical_anomaly_score) if profile else 0.0,
            "last_channel": profile.last_channel if profile else None,
            "last_country": profile.last_country if profile else None,
            "last_transaction_at": (
                profile.last_transaction_at.isoformat()
                if (profile and profile.last_transaction_at)
                else None
            ),
        },
        "devices": [
            {
                "id": str(d.id),
                "device_label": d.device_label,
                "fingerprint_hash": d.fingerprint_hash[:16] + "...",
                "is_trusted": d.is_trusted,
                "first_seen_at": d.first_seen_at.isoformat(),
                "last_seen_at": d.last_seen_at.isoformat(),
            }
            for d in devices
        ],
        "beneficiaries": [
            {
                "id": str(b.id),
                "beneficiary_alias": b.beneficiary_alias,
                "country": b.country,
                "first_seen_at": b.first_seen_at.isoformat(),
                "last_seen_at": b.last_seen_at.isoformat(),
            }
            for b in beneficiaries
        ],
        "recent_transactions": [
            {
                "id": str(t.id),
                "external_reference": t.external_reference,
                "amount_minor": t.amount_minor,
                "currency": t.currency,
                "channel": m.channel,
                "country": m.country,
                "occurred_at": t.occurred_at.isoformat(),
                "risk_score": float(ra.risk_score) if ra else None,
                "risk_level": ra.risk_level if ra else None,
            }
            for t, m, ra in recent_txns
        ],
    }
