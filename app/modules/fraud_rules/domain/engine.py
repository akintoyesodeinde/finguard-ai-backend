"""Pure Python deterministic, declarative fraud detection rules engine.

Clean Architecture rule: ZERO FastAPI, SQLAlchemy, or executable eval/exec paths.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

ALLOWED_OPERATORS: frozenset[str] = frozenset(
    {"eq", "neq", "gt", "gte", "lt", "lte", "in", "not_in", "between"}
)

ALLOWED_FIELDS: frozenset[str] = frozenset(
    {
        "amount_minor",
        "amount_to_average_ratio",
        "transaction_count_1h",
        "transaction_count_24h",
        "total_amount_24h",
        "device_seen_before",
        "beneficiary_seen_before",
        "account_age_days",
        "hours_since_last_transaction",
        "failed_transaction_count",
        "channel_risk_score",
        "historical_anomaly_score",
        "currency",
        "channel",
        "country",
        "transaction_type",
        "hour_of_day",
        "rapid_channel_change",
        "location_anomaly",
    }
)


class RuleValidationError(ValueError):
    """Raised when a declarative rule condition tree is malformed or uses disallowed fields/ops."""


def validate_condition_tree(node: dict[str, Any], depth: int = 0) -> None:
    """Validate declarative JSON rule condition tree strictly (no arbitrary code allowed)."""
    if depth > 8:
        raise RuleValidationError("Rule condition nesting depth exceeds maximum allowed (8).")
    if not isinstance(node, dict) or not node:
        raise RuleValidationError("Rule condition node must be a non-empty JSON object.")

    keys = set(node.keys())
    if keys == {"all"} or keys == {"any"}:
        combinator = next(iter(keys))
        children = node[combinator]
        if not isinstance(children, list) or not children:
            raise RuleValidationError(f"'{combinator}' must be a non-empty list of conditions.")
        for child in children:
            validate_condition_tree(child, depth + 1)
        return

    if keys == {"not"}:
        validate_condition_tree(node["not"], depth + 1)
        return

    if keys == {"field", "op", "value"}:
        field = node["field"]
        op = node["op"]
        value = node["value"]
        if field not in ALLOWED_FIELDS:
            raise RuleValidationError(f"Field '{field}' is not in the whitelisted rule fields.")
        if op not in ALLOWED_OPERATORS:
            raise RuleValidationError(f"Operator '{op}' is not allowed.")
        if op == "between" and (not isinstance(value, list) or len(value) != 2):
            raise RuleValidationError("'between' operator requires a 2-element list [low, high].")
        if op in {"in", "not_in"} and not isinstance(value, list):
            raise RuleValidationError(f"'{op}' operator requires a list of values.")
        return

    raise RuleValidationError(
        "Rule node must be a leaf {'field','op','value'} or combinator {'all'|'any'|'not'}."
    )


def evaluate_condition_tree(node: dict[str, Any], context: dict[str, Any]) -> bool:
    """Deterministically evaluate a validated declarative condition tree against feature context."""
    if "all" in node:
        return all(evaluate_condition_tree(child, context) for child in node["all"])
    if "any" in node:
        return any(evaluate_condition_tree(child, context) for child in node["any"])
    if "not" in node:
        return not evaluate_condition_tree(node["not"], context)

    field = node["field"]
    op = node["op"]
    expected = node["value"]
    actual = context.get(field)

    if actual is None:
        return False

    if op == "eq":
        return actual == expected
    if op == "neq":
        return actual != expected
    if op == "gt":
        return float(actual) > float(expected)
    if op == "gte":
        return float(actual) >= float(expected)
    if op == "lt":
        return float(actual) < float(expected)
    if op == "lte":
        return float(actual) <= float(expected)
    if op == "in":
        return actual in expected
    if op == "not_in":
        return actual not in expected
    if op == "between":
        low, high = expected
        return float(low) <= float(actual) <= float(high)
    return False


@dataclass(frozen=True)
class ActiveRuleSpec:
    rule_id: uuid.UUID
    rule_version_id: uuid.UUID
    code: str
    name: str
    version: int
    priority: int
    weight: Decimal
    conditions: dict[str, Any]
    is_mandatory_override: bool = False
    override_recommendation: str | None = None


@dataclass(frozen=True)
class SingleRuleEvaluation:
    rule_version_id: uuid.UUID
    rule_code: str
    rule_name: str
    version: int
    matched: bool
    contribution: Decimal
    is_mandatory_override: bool
    override_recommendation: str | None


@dataclass(frozen=True)
class RulesEngineResult:
    rules_score: Decimal
    matched_reason_codes: list[str]
    evaluations: list[SingleRuleEvaluation]
    mandatory_override: bool
    override_recommendation: str | None


def evaluate_rules(
    rules: list[ActiveRuleSpec], context: dict[str, Any]
) -> RulesEngineResult:
    """Evaluate all active versioned rules deterministically in priority order."""
    ordered = sorted(rules, key=lambda r: (r.priority, r.code))
    evaluations: list[SingleRuleEvaluation] = []
    matched_codes: list[str] = []
    total_weight = Decimal("0.00")
    mandatory_override = False
    override_rec: str | None = None

    for rule in ordered:
        validate_condition_tree(rule.conditions)
        matched = evaluate_condition_tree(rule.conditions, context)
        contribution = rule.weight if matched else Decimal("0.00")
        if matched:
            total_weight += contribution
            matched_codes.append(rule.code)
            if rule.is_mandatory_override:
                mandatory_override = True
                override_rec = rule.override_recommendation or "DECLINE"
        evaluations.append(
            SingleRuleEvaluation(
                rule_version_id=rule.rule_version_id,
                rule_code=rule.code,
                rule_name=rule.name,
                version=rule.version,
                matched=matched,
                contribution=contribution,
                is_mandatory_override=rule.is_mandatory_override and matched,
                override_recommendation=rule.override_recommendation if matched else None,
            )
        )

    capped_score = min(Decimal("100.00"), total_weight.quantize(Decimal("0.01")))
    return RulesEngineResult(
        rules_score=capped_score,
        matched_reason_codes=matched_codes,
        evaluations=evaluations,
        mandatory_override=mandatory_override,
        override_recommendation=override_rec,
    )


# 16 Initial Sandbox Fraud Rules covering all 10 mandatory categories + 6 domain variations
DEFAULT_SANDBOX_RULES: list[dict[str, Any]] = [
    {
        "code": "UNUSUAL_AMOUNT",
        "name": "Unusual Transaction Amount vs Customer Average",
        "description": "Flags transactions exceeding 4x historical customer average and >= 200,000 NGN.",
        "category": "AMOUNT",
        "priority": 10,
        "weight": Decimal("28.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {
            "all": [
                {"field": "amount_to_average_ratio", "op": "gte", "value": 4.0},
                {"field": "amount_minor", "op": "gte", "value": 20000000},
            ]
        },
    },
    {
        "code": "NEW_DEVICE",
        "name": "Unfamiliar Customer Device Fingerprint",
        "description": "Identifies transactions initiated from a device never seen before for this customer.",
        "category": "DEVICE",
        "priority": 20,
        "weight": Decimal("18.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {"field": "device_seen_before", "op": "eq", "value": 0},
    },
    {
        "code": "HIGH_VELOCITY",
        "name": "High 1-Hour Transaction Velocity",
        "description": "Identifies rapid transaction frequency (>= 5 transactions within 1 hour).",
        "category": "VELOCITY",
        "priority": 15,
        "weight": Decimal("25.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {"field": "transaction_count_1h", "op": "gte", "value": 5},
    },
    {
        "code": "NEW_BENEFICIARY",
        "name": "High-Value Transfer to Unfamiliar Beneficiary",
        "description": "Flags transfers >= 100,000 NGN to a first-time beneficiary.",
        "category": "BENEFICIARY",
        "priority": 25,
        "weight": Decimal("16.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {
            "all": [
                {"field": "beneficiary_seen_before", "op": "eq", "value": 0},
                {"field": "amount_minor", "op": "gte", "value": 10000000},
            ]
        },
    },
    {
        "code": "RAPID_CHANNEL_CHANGE",
        "name": "Rapid Unexpected Channel Switch",
        "description": "Flags channel change within 30 minutes of prior transaction.",
        "category": "CHANNEL",
        "priority": 30,
        "weight": Decimal("15.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {
            "all": [
                {"field": "rapid_channel_change", "op": "eq", "value": 1},
                {"field": "hours_since_last_transaction", "op": "lte", "value": 0.5},
            ]
        },
    },
    {
        "code": "LOCATION_ANOMALY",
        "name": "Geographic Country Anomaly",
        "description": "Detects transactions originating outside the customer's established country.",
        "category": "LOCATION",
        "priority": 18,
        "weight": Decimal("22.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {"field": "location_anomaly", "op": "eq", "value": 1},
    },
    {
        "code": "DORMANT_ACCOUNT_ACTIVITY",
        "name": "Dormant Account Sudden High Activity",
        "description": "Detects high-value transactions after >= 30 days (720h) of account inactivity.",
        "category": "BEHAVIORAL",
        "priority": 35,
        "weight": Decimal("20.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {
            "all": [
                {"field": "hours_since_last_transaction", "op": "gte", "value": 720},
                {"field": "amount_minor", "op": "gte", "value": 15000000},
            ]
        },
    },
    {
        "code": "REPEATED_FAILURES",
        "name": "Repeated Prior Transaction Failures",
        "description": "Identifies accounts with >= 3 prior failed transactions (credential/card testing).",
        "category": "SECURITY",
        "priority": 22,
        "weight": Decimal("22.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {"field": "failed_transaction_count", "op": "gte", "value": 3},
    },
    {
        "code": "ACCOUNT_TAKEOVER_RISK",
        "name": "Combined Account Takeover Indicators",
        "description": "Flags simultaneous unfamiliar device, unfamiliar beneficiary, and >= 3x amount spike.",
        "category": "ACCOUNT_TAKEOVER",
        "priority": 5,
        "weight": Decimal("35.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {
            "all": [
                {"field": "device_seen_before", "op": "eq", "value": 0},
                {"field": "beneficiary_seen_before", "op": "eq", "value": 0},
                {"field": "amount_to_average_ratio", "op": "gte", "value": 3.0},
            ]
        },
    },
    {
        "code": "BEHAVIORAL_ANOMALY",
        "name": "Elevated Historical Behavioral Anomaly",
        "description": "Flags accounts with persistent elevated behavioral anomaly score >= 65.",
        "category": "BEHAVIORAL",
        "priority": 40,
        "weight": Decimal("20.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {"field": "historical_anomaly_score", "op": "gte", "value": 65.0},
    },
    {
        "code": "HIGH_VALUE_NIGHT_TRANSFER",
        "name": "Off-Hours High-Value Transfer",
        "description": "Flags transfers >= 500,000 NGN between 00:00 and 04:59 UTC.",
        "category": "AMOUNT",
        "priority": 45,
        "weight": Decimal("18.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {
            "all": [
                {"field": "hour_of_day", "op": "in", "value": [0, 1, 2, 3, 4]},
                {"field": "amount_minor", "op": "gte", "value": 50000000},
            ]
        },
    },
    {
        "code": "VELOCITY_24H_AMOUNT_SPIKE",
        "name": "24-Hour Cumulative Amount Spike",
        "description": "Flags cumulative 24-hour transaction value >= 2,000,000 NGN.",
        "category": "VELOCITY",
        "priority": 48,
        "weight": Decimal("20.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {"field": "total_amount_24h", "op": "gte", "value": 200000000},
    },
    {
        "code": "NEW_ACCOUNT_HIGH_VALUE",
        "name": "Newly Opened Account High-Value Activity",
        "description": "Flags accounts <= 14 days old executing transactions >= 300,000 NGN.",
        "category": "BEHAVIORAL",
        "priority": 50,
        "weight": Decimal("19.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {
            "all": [
                {"field": "account_age_days", "op": "lte", "value": 14},
                {"field": "amount_minor", "op": "gte", "value": 30000000},
            ]
        },
    },
    {
        "code": "CROSS_BORDER_NEW_BENEFICIARY",
        "name": "Cross-Border Transfer to New Beneficiary",
        "description": "Flags international transfers to a first-time beneficiary.",
        "category": "LOCATION",
        "priority": 32,
        "weight": Decimal("24.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {
            "all": [
                {"field": "country", "op": "not_in", "value": ["NG"]},
                {"field": "beneficiary_seen_before", "op": "eq", "value": 0},
            ]
        },
    },
    {
        "code": "EXTREME_VELOCITY_BURST",
        "name": "Sustained High Velocity Burst (1h + 24h)",
        "description": "Flags sustained bursting with >= 4 txns/1h and >= 15 txns/24h.",
        "category": "VELOCITY",
        "priority": 12,
        "weight": Decimal("26.00"),
        "is_mandatory_override": False,
        "override_recommendation": None,
        "conditions": {
            "all": [
                {"field": "transaction_count_1h", "op": "gte", "value": 4},
                {"field": "transaction_count_24h", "op": "gte", "value": 15},
            ]
        },
    },
    {
        "code": "MANDATORY_EXTREME_ATO_OVERRIDE",
        "name": "Mandatory Policy Override — Extreme Multi-Factor ATO",
        "description": "Mandatory decline recommendation when >= 5,000,000 NGN with new device, new beneficiary, and foreign country.",
        "category": "POLICY_OVERRIDE",
        "priority": 1,
        "weight": Decimal("50.00"),
        "is_mandatory_override": True,
        "override_recommendation": "DECLINE",
        "conditions": {
            "all": [
                {"field": "amount_minor", "op": "gte", "value": 500000000},
                {"field": "device_seen_before", "op": "eq", "value": 0},
                {"field": "beneficiary_seen_before", "op": "eq", "value": 0},
                {"field": "location_anomaly", "op": "eq", "value": 1},
            ]
        },
    },
]
