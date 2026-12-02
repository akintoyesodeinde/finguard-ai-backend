"""Canonical FinGuard AI domain events (all 13 required event types) and queue routing."""

from __future__ import annotations

from enum import StrEnum


class DomainEventType(StrEnum):
    TRANSACTION_RECEIVED = "TransactionReceived"
    TRANSACTION_SCORED = "TransactionScored"
    TRANSACTION_SCORING_FAILED = "TransactionScoringFailed"
    FRAUD_RULE_MATCHED = "FraudRuleMatched"
    FRAUD_ALERT_CREATED = "FraudAlertCreated"
    INVESTIGATION_CASE_OPENED = "InvestigationCaseOpened"
    INVESTIGATION_CASE_RESOLVED = "InvestigationCaseResolved"
    FRAUD_LABEL_VERIFIED = "FraudLabelVerified"
    MODEL_TRAINING_REQUESTED = "ModelTrainingRequested"
    MODEL_TRAINING_COMPLETED = "ModelTrainingCompleted"
    MODEL_PROMOTION_APPROVED = "ModelPromotionApproved"
    MODEL_DRIFT_DETECTED = "ModelDriftDetected"
    REPORT_GENERATION_REQUESTED = "ReportGenerationRequested"


EVENT_ROUTING_MAP: dict[DomainEventType, str] = {
    DomainEventType.TRANSACTION_RECEIVED: "fraud.scoring",
    DomainEventType.TRANSACTION_SCORED: "fraud.alerts",
    DomainEventType.TRANSACTION_SCORING_FAILED: "fraud.scoring",
    DomainEventType.FRAUD_RULE_MATCHED: "fraud.alerts",
    DomainEventType.FRAUD_ALERT_CREATED: "fraud.notifications",
    DomainEventType.INVESTIGATION_CASE_OPENED: "fraud.notifications",
    DomainEventType.INVESTIGATION_CASE_RESOLVED: "fraud.notifications",
    DomainEventType.FRAUD_LABEL_VERIFIED: "ml.monitoring",
    DomainEventType.MODEL_TRAINING_REQUESTED: "ml.training",
    DomainEventType.MODEL_TRAINING_COMPLETED: "fraud.notifications",
    DomainEventType.MODEL_PROMOTION_APPROVED: "fraud.notifications",
    DomainEventType.MODEL_DRIFT_DETECTED: "ml.monitoring",
    DomainEventType.REPORT_GENERATION_REQUESTED: "reports.generation",
}
