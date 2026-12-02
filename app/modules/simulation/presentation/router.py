"""Controlled synthetic financial transaction simulation laboratory endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_permission
from app.core.database import get_db_session
from app.core.exceptions import NotFoundError
from app.core.uuidv7 import generate_uuid7
from app.modules.audit.application.service import record_audit_event
from app.modules.identity.domain.rbac import AuthenticatedPrincipal, PermissionCode
from app.modules.simulation.infrastructure.models import SimulationRunModel
from app.modules.transactions.application.service import ingest_transaction_idempotent

router = APIRouter(tags=["Simulation Laboratory"])


class StartSimulationRequest(BaseModel):
    scenario: str = Field(
        default="MIXED_PORTFOLIO",
        pattern=r"^(NORMAL_TRAFFIC|ACCOUNT_TAKEOVER_BURST|VELOCITY_SMURFING|DORMANT_ACCOUNT_DRAIN|MIXED_PORTFOLIO)$",
    )
    count: int = Field(default=15, ge=1, le=200)
    seed: int = Field(default=42, ge=1, le=999999)
    currency: str = Field(default="NGN", min_length=3, max_length=3)


@router.get("/simulations")
async def list_simulations(
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.TRANSACTIONS_READ)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(SimulationRunModel)
            .where(SimulationRunModel.organization_id == principal.organization_id)
            .order_by(desc(SimulationRunModel.created_at))
            .limit(50)
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": str(r.id),
                "scenario": r.scenario,
                "seed": r.seed,
                "target_count": r.target_count,
                "processed_count": r.processed_count,
                "flagged_count": r.flagged_count,
                "status": r.status,
                "summary": r.summary_json,
                "started_at": r.started_at.isoformat(),
                "completed_at": r.completed_at.isoformat() if r.completed_at else None,
            }
            for r in rows
        ]
    }


@router.post("/simulations", status_code=status.HTTP_201_CREATED)
async def create_simulation(
    body: StartSimulationRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.SIMULATIONS_RUN, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Run controlled synthetic financial transactions directly through the live risk engine."""
    sim_id = generate_uuid7()
    sim = SimulationRunModel(
        id=sim_id,
        organization_id=principal.organization_id,
        scenario=body.scenario,
        seed=body.seed,
        target_count=body.count,
        processed_count=0,
        flagged_count=0,
        status="RUNNING",
        parameters_json={"currency": body.currency.upper(), "count": body.count},
        summary_json={},
        started_by=principal.actor_id,
    )
    session.add(sim)
    await session.commit()

    rng = np.random.default_rng(body.seed + int(sim_id.int % 10000))
    now = datetime.now(UTC).replace(tzinfo=None)
    client_id = principal.api_client_id or principal.actor_id
    processed = 0
    flagged = 0
    risk_levels: dict[str, int] = {"LOW": 0, "MEDIUM": 0, "HIGH": 0, "CRITICAL": 0}
    sample_txn_ids: list[str] = []

    for idx in range(body.count):
        ts = now - timedelta(seconds=(body.count - idx) * 15)
        is_attack = (
            body.scenario in {"ACCOUNT_TAKEOVER_BURST", "VELOCITY_SMURFING", "DORMANT_ACCOUNT_DRAIN"}
            or (body.scenario == "MIXED_PORTFOLIO" and rng.random() < 0.28)
        )

        if is_attack and body.scenario == "ACCOUNT_TAKEOVER_BURST":
            cust_ref = f"SIM-CUST-{100 + (idx % 3)}"
            amount = int(rng.integers(60_000_000, 180_000_000))
            channel = "API"
            country = str(rng.choice(["GB", "US", "AE"]))
            dev = f"unfamiliar-ato-dev-{sim_id.hex[:6]}-{idx}"
            ben = f"UNFAMILIAR-MULE-{idx}"
        elif is_attack and body.scenario == "VELOCITY_SMURFING":
            cust_ref = "SIM-CUST-BURST-01"
            amount = int(rng.integers(15_000_000, 45_000_000))
            channel = "WALLET"
            country = "NG"
            dev = f"burst-dev-{sim_id.hex[:6]}-{idx % 2}"
            ben = f"BURST-BEN-{idx}"
        elif is_attack:
            cust_ref = f"SIM-CUST-{200 + (idx % 5)}"
            amount = int(rng.integers(45_000_000, 140_000_000))
            channel = "INTERNET_BANKING"
            country = str(rng.choice(["NG", "GB", "ZA"]))
            dev = f"sim-anom-dev-{sim_id.hex[:6]}-{idx}"
            ben = f"SIM-EXT-BEN-{idx}"
        else:
            cust_ref = f"SIM-CUST-{10 + (idx % 8)}"
            amount = int(rng.integers(1_500_000, 8_500_000))
            channel = str(rng.choice(["MOBILE_BANKING", "POS", "WALLET"]))
            country = "NG"
            dev = f"known-dev-{cust_ref}"
            ben = f"KNOWN-BEN-{cust_ref}"

        ext_ref = f"SIM-{sim_id.hex[:8].upper()}-{idx:04d}"
        res, _ = await ingest_transaction_idempotent(
            session,
            organization_id=principal.organization_id,
            api_client_id=client_id,
            idempotency_key=f"sim:{ext_ref}",
            payload={
                "external_reference": ext_ref,
                "customer_reference": cust_ref,
                "amount_minor": amount,
                "currency": body.currency.upper(),
                "transaction_type": "TRANSFER",
                "channel": channel,
                "country": country,
                "device_reference": dev,
                "beneficiary_reference": ben,
                "occurred_at": ts.isoformat() + "Z",
            },
            provider_code="INTERNAL_SIMULATOR",
            actor_id=principal.actor_id,
        )
        processed += 1
        lvl = res["risk_assessment"]["risk_level"]
        risk_levels[lvl] = risk_levels.get(lvl, 0) + 1
        if lvl in {"HIGH", "CRITICAL"}:
            flagged += 1
        if len(sample_txn_ids) < 10:
            sample_txn_ids.append(res["transaction_id"])

    sim_row = await session.get(SimulationRunModel, sim_id)
    assert sim_row is not None
    sim_row.processed_count = processed
    sim_row.flagged_count = flagged
    sim_row.status = "COMPLETED"
    sim_row.completed_at = datetime.now(UTC).replace(tzinfo=None)
    sim_row.summary_json = {
        "risk_levels": risk_levels,
        "sample_transaction_ids": sample_txn_ids,
    }
    await record_audit_event(
        session,
        organization_id=principal.organization_id,
        actor_id=principal.actor_id,
        action="SIMULATION_COMPLETED",
        resource_type="simulation_run",
        resource_id=str(sim_row.id),
        details={"scenario": body.scenario, "processed": processed, "flagged": flagged},
    )
    await session.commit()
    return {
        "id": str(sim_row.id),
        "scenario": sim_row.scenario,
        "seed": sim_row.seed,
        "status": sim_row.status,
        "processed_count": processed,
        "flagged_count": flagged,
        "summary": sim_row.summary_json,
    }


@router.get("/simulations/{simulation_id}")
async def get_simulation(
    simulation_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.TRANSACTIONS_READ)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    sim = (
        await session.execute(
            select(SimulationRunModel).where(
                SimulationRunModel.id == simulation_id,
                SimulationRunModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if sim is None:
        raise NotFoundError("Simulation run not found in active organization.")
    return {
        "id": str(sim.id),
        "scenario": sim.scenario,
        "seed": sim.seed,
        "target_count": sim.target_count,
        "processed_count": sim.processed_count,
        "flagged_count": sim.flagged_count,
        "status": sim.status,
        "summary": sim.summary_json,
        "started_at": sim.started_at.isoformat(),
        "completed_at": sim.completed_at.isoformat() if sim.completed_at else None,
    }


@router.post("/simulations/{simulation_id}/cancel")
async def cancel_simulation(
    simulation_id: uuid.UUID,
    principal: AuthenticatedPrincipal = Depends(
        require_permission(PermissionCode.SIMULATIONS_RUN, disallow_demo_viewer=True)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    sim = (
        await session.execute(
            select(SimulationRunModel).where(
                SimulationRunModel.id == simulation_id,
                SimulationRunModel.organization_id == principal.organization_id,
            )
        )
    ).scalar_one_or_none()
    if sim is None:
        raise NotFoundError("Simulation run not found.")
    if sim.status in {"QUEUED", "RUNNING"}:
        sim.status = "CANCELLED"
        sim.completed_at = datetime.now(UTC).replace(tzinfo=None)
        await session.commit()
    return {"id": str(sim.id), "status": sim.status}
