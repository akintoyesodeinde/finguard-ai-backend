"""Versioned /api/v1 router aggregating all FinGuard AI domain modules."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.health import router as health_router
from app.modules.alerts.presentation.router import router as alerts_router
from app.modules.analytics.presentation.router import router as analytics_router
from app.modules.audit.presentation.router import router as audit_router
from app.modules.customers.presentation.router import router as customers_router
from app.modules.fraud_rules.presentation.router import router as fraud_rules_router
from app.modules.identity.presentation.router import router as identity_router
from app.modules.integrations.presentation.router import router as integrations_router
from app.modules.investigations.presentation.router import router as investigations_router
from app.modules.machine_learning.presentation.router import router as ml_router
from app.modules.notifications.presentation.router import router as notifications_router
from app.modules.organizations.presentation.router import router as organizations_router
from app.modules.reporting.presentation.router import router as reporting_router
from app.modules.risk_scoring.presentation.router import router as risk_scoring_router
from app.modules.simulation.presentation.router import router as simulation_router
from app.modules.transactions.presentation.router import router as transactions_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(identity_router)
api_v1_router.include_router(organizations_router)
api_v1_router.include_router(customers_router)
api_v1_router.include_router(transactions_router)
api_v1_router.include_router(fraud_rules_router)
api_v1_router.include_router(risk_scoring_router)
api_v1_router.include_router(alerts_router)
api_v1_router.include_router(investigations_router)
api_v1_router.include_router(ml_router)
api_v1_router.include_router(analytics_router)
api_v1_router.include_router(reporting_router)
api_v1_router.include_router(notifications_router)
api_v1_router.include_router(integrations_router)
api_v1_router.include_router(simulation_router)
api_v1_router.include_router(audit_router)
