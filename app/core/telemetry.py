"""Structured logging (with secret redaction), correlation IDs, OpenTelemetry & Prometheus."""

from __future__ import annotations

import logging
import re
from collections.abc import MutableMapping
from contextvars import ContextVar
from typing import Any

import structlog
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from prometheus_client import Counter, Gauge, Histogram

_correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="")

SENSITIVE_KEY_PATTERN = re.compile(
    r"(password|passwd|secret|token|authorization|cookie|api[_-]?key|signature|bvn|nin|cvv|card|pin|private[_-]?key)",
    re.IGNORECASE,
)
EMAIL_PATTERN = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[A-Za-z]{2,}")


def set_correlation_id(cid: str) -> None:
    _correlation_id_ctx.set(cid)


def get_correlation_id() -> str:
    return _correlation_id_ctx.get()


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return EMAIL_PATTERN.sub("[REDACTED_EMAIL]", value)
    if isinstance(value, dict):
        return {
            k: "[REDACTED]" if SENSITIVE_KEY_PATTERN.search(str(k)) else _redact_value(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    return value


def _redact_sensitive_processor(
    _logger: Any, _method_name: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for key in list(event_dict.keys()):
        if SENSITIVE_KEY_PATTERN.search(str(key)):
            event_dict[key] = "[REDACTED]"
        else:
            event_dict[key] = _redact_value(event_dict[key])
    cid = get_correlation_id()
    if cid:
        event_dict.setdefault("correlation_id", cid)
    span = trace.get_current_span()
    span_ctx = span.get_span_context() if span else None
    if span_ctx and span_ctx.is_valid:
        event_dict.setdefault("trace_id", format(span_ctx.trace_id, "032x"))
    return event_dict


def configure_logging(log_level: str = "INFO") -> None:
    logging.basicConfig(level=getattr(logging, log_level.upper(), logging.INFO))
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _redact_sensitive_processor,
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )


def configure_telemetry(service_name: str = "finguard-ai-backend") -> None:
    if not isinstance(trace.get_tracer_provider(), TracerProvider):
        resource = Resource.create({"service.name": service_name})
        provider = TracerProvider(resource=resource)
        trace.set_tracer_provider(provider)


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)


# ---------------------------------------------------------------------------
# Prometheus Application Metrics (strictly low-cardinality labels ONLY!)
# ---------------------------------------------------------------------------
HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total HTTP requests handled by FinGuard AI",
    ["method", "route", "status_code"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.5, 5.0),
)

TRANSACTIONS_INGESTED_TOTAL = Counter(
    "transactions_ingested_total",
    "Total financial transactions ingested",
    ["channel", "currency", "status"],
)

FRAUD_SCORING_DURATION_SECONDS = Histogram(
    "fraud_scoring_duration_seconds",
    "End-to-end synchronous fraud risk scoring duration in seconds",
    ["mode"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.0),
)

FRAUD_ALERTS_CREATED_TOTAL = Counter(
    "fraud_alerts_created_total",
    "Total fraud alerts generated",
    ["severity"],
)

FRAUD_SCORING_FAILURES_TOTAL = Counter(
    "fraud_scoring_failures_total",
    "Total fraud risk scoring failures",
    ["reason"],
)

OUTBOX_UNPUBLISHED_EVENTS = Gauge(
    "outbox_unpublished_events",
    "Current backlog of unpublished transactional outbox events",
)

WORKER_QUEUE_DEPTH = Gauge(
    "worker_queue_depth",
    "Current worker queue depth per named queue",
    ["queue"],
)

DATABASE_CONNECTION_POOL_USAGE = Gauge(
    "database_connection_pool_usage",
    "Current checked-out SQLAlchemy database connections",
)

WEBHOOK_VERIFICATION_FAILURES_TOTAL = Counter(
    "webhook_verification_failures_total",
    "Total webhook HMAC signature or tenant verification failures",
    ["provider"],
)

# ---------------------------------------------------------------------------
# Prometheus Machine Learning Metrics (low-cardinality labels ONLY!)
# ---------------------------------------------------------------------------
MODEL_INFERENCE_DURATION_SECONDS = Histogram(
    "model_inference_duration_seconds",
    "Supervised ML model inference latency in seconds",
    ["model_name", "model_version"],
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.2, 0.5),
)

MODEL_PREDICTION_DISTRIBUTION = Histogram(
    "model_prediction_distribution",
    "Distribution of predicted fraud probabilities",
    ["model_version"],
    buckets=(0.01, 0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 0.85, 0.95, 1.0),
)

MODEL_FEATURE_DRIFT_SCORE = Gauge(
    "model_feature_drift_score",
    "Latest PSI feature drift score per model version",
    ["model_version"],
)

MODEL_MISSING_FEATURE_RATIO = Gauge(
    "model_missing_feature_ratio",
    "Fraction of missing input features observed at inference time",
    ["model_version"],
)

MODEL_PREDICTION_ERRORS_TOTAL = Counter(
    "model_prediction_errors_total",
    "Total ML model inference errors",
    ["model_version", "error_type"],
)

MODEL_FALSE_POSITIVE_RATE = Gauge(
    "model_false_positive_rate",
    "Latest validated false positive rate from verified ground-truth labels",
    ["model_version"],
)

MODEL_RECALL = Gauge(
    "model_recall",
    "Latest validated fraud recall from verified ground-truth labels",
    ["model_version"],
)

MODEL_PRECISION = Gauge(
    "model_precision",
    "Latest validated fraud precision from verified ground-truth labels",
    ["model_version"],
)
