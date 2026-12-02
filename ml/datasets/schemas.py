"""Pandera dataset validation schemas for training and inference integrity."""

from __future__ import annotations

import pandera.pandas as pa

FeatureMatrixSchema = pa.DataFrameSchema(
    {
        "amount_minor": pa.Column(float, checks=pa.Check.gt(0), nullable=False),
        "amount_to_average_ratio": pa.Column(float, checks=pa.Check.ge(0), nullable=False),
        "transaction_count_1h": pa.Column(float, checks=pa.Check.ge(0), nullable=False),
        "transaction_count_24h": pa.Column(float, checks=pa.Check.ge(0), nullable=False),
        "total_amount_24h": pa.Column(float, checks=pa.Check.ge(0), nullable=False),
        "device_seen_before": pa.Column(float, checks=pa.Check.isin([0.0, 1.0]), nullable=False),
        "beneficiary_seen_before": pa.Column(float, checks=pa.Check.isin([0.0, 1.0]), nullable=False),
        "account_age_days": pa.Column(float, checks=pa.Check.ge(0), nullable=False),
        "hours_since_last_transaction": pa.Column(float, checks=pa.Check.ge(0), nullable=False),
        "failed_transaction_count": pa.Column(float, checks=pa.Check.ge(0), nullable=False),
        "channel_risk_score": pa.Column(float, checks=pa.Check.in_range(0.0, 1.0), nullable=False),
        "historical_anomaly_score": pa.Column(float, checks=pa.Check.in_range(0.0, 100.0), nullable=False),
    },
    strict=False,
    coerce=True,
)

TrainingDatasetSchema = pa.DataFrameSchema(
    {
        "occurred_at": pa.Column("datetime64[ns]", nullable=False),
        "amount_minor": pa.Column(float, checks=pa.Check.gt(0), nullable=False),
        "amount_to_average_ratio": pa.Column(float, checks=pa.Check.ge(0), nullable=False),
        "transaction_count_1h": pa.Column(float, checks=pa.Check.ge(0), nullable=False),
        "transaction_count_24h": pa.Column(float, checks=pa.Check.ge(0), nullable=False),
        "total_amount_24h": pa.Column(float, checks=pa.Check.ge(0), nullable=False),
        "device_seen_before": pa.Column(float, checks=pa.Check.isin([0.0, 1.0]), nullable=False),
        "beneficiary_seen_before": pa.Column(float, checks=pa.Check.isin([0.0, 1.0]), nullable=False),
        "account_age_days": pa.Column(float, checks=pa.Check.ge(0), nullable=False),
        "hours_since_last_transaction": pa.Column(float, checks=pa.Check.ge(0), nullable=False),
        "failed_transaction_count": pa.Column(float, checks=pa.Check.ge(0), nullable=False),
        "channel_risk_score": pa.Column(float, checks=pa.Check.in_range(0.0, 1.0), nullable=False),
        "historical_anomaly_score": pa.Column(float, checks=pa.Check.in_range(0.0, 100.0), nullable=False),
        "is_fraud": pa.Column(int, checks=pa.Check.isin([0, 1]), nullable=False),
    },
    strict=False,
    coerce=True,
)
