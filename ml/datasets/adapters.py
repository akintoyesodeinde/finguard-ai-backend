"""Dataset adapters mapping heterogeneous financial research benchmarks into FinGuard schemas.

Per Section 15.1: Different financial research datasets do NOT share identical feature definitions.
Each adapter explicitly maps available columns, flags unavailable features cleanly, and validates
output against FinGuard's Pandera schema.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Protocol

import numpy as np
import pandas as pd

from ml.datasets.schemas import TrainingDatasetSchema
from ml.features.pipeline import DEFAULT_IMPUTE_VALUES, channel_to_risk_score


class FraudDatasetAdapter(Protocol):
    name: str
    license_note: str

    def transform(self, raw_df: pd.DataFrame) -> pd.DataFrame:
        ...


class PaySimAdapter:
    """Adapter for PaySim synthetic mobile money dataset (step, type, amount, balances, isFraud)."""

    name = "paysim"
    license_note = "CC BY-SA 4.0 (Kaggle / NTNU PaySim synthetic mobile money benchmark)"

    def transform(self, raw_df: pd.DataFrame) -> pd.DataFrame:
        base_ts = datetime(2026, 1, 1, 0, 0, 0)
        df = pd.DataFrame(index=raw_df.index)
        steps = pd.to_numeric(raw_df["step"], errors="coerce").fillna(0).astype(int)
        df["occurred_at"] = [base_ts + timedelta(hours=int(s)) for s in steps]
        amounts = pd.to_numeric(raw_df["amount"], errors="coerce").fillna(1.0).clip(lower=0.01)
        df["amount_minor"] = (amounts * 100.0).astype(float)

        old_bal = pd.to_numeric(raw_df.get("oldbalanceOrg", amounts), errors="coerce").fillna(amounts)
        df["amount_to_average_ratio"] = (amounts / old_bal.clip(lower=1.0)).clip(0.0, 100.0)
        df["transaction_count_1h"] = 1.0
        df["transaction_count_24h"] = 1.0
        df["total_amount_24h"] = df["amount_minor"]
        # PaySim does not contain device fingerprints; explicitly defaulted
        df["device_seen_before"] = DEFAULT_IMPUTE_VALUES["device_seen_before"]
        df["beneficiary_seen_before"] = DEFAULT_IMPUTE_VALUES["beneficiary_seen_before"]
        df["account_age_days"] = 90.0
        df["hours_since_last_transaction"] = DEFAULT_IMPUTE_VALUES["hours_since_last_transaction"]
        df["failed_transaction_count"] = 0.0
        tx_type = raw_df.get("type", pd.Series("TRANSFER", index=raw_df.index)).astype(str)
        df["channel_risk_score"] = tx_type.map(
            lambda t: 0.65 if t in {"TRANSFER", "CASH_OUT"} else 0.35
        ).astype(float)
        df["historical_anomaly_score"] = (df["amount_to_average_ratio"] * 10.0).clip(0.0, 100.0)
        df["is_fraud"] = pd.to_numeric(raw_df["isFraud"], errors="coerce").fillna(0).astype(int)
        return TrainingDatasetSchema.validate(df)


class CreditCardFraudAdapter:
    """Adapter for ULB European Credit Card Fraud Detection benchmark (Time, V1..V28, Amount, Class)."""

    name = "credit_card_fraud"
    license_note = "DbCL v1.0 (ULB Machine Learning Group benchmark)"

    def transform(self, raw_df: pd.DataFrame) -> pd.DataFrame:
        base_ts = datetime(2026, 1, 1, 0, 0, 0)
        df = pd.DataFrame(index=raw_df.index)
        secs = pd.to_numeric(raw_df["Time"], errors="coerce").fillna(0.0)
        df["occurred_at"] = [base_ts + timedelta(seconds=float(s)) for s in secs]
        amounts = pd.to_numeric(raw_df["Amount"], errors="coerce").fillna(1.0).clip(lower=0.01)
        df["amount_minor"] = (amounts * 100.0).astype(float)
        median_amt = float(amounts.median()) or 1.0
        df["amount_to_average_ratio"] = (amounts / median_amt).clip(0.0, 100.0)
        df["transaction_count_1h"] = 1.0
        df["transaction_count_24h"] = 1.0
        df["total_amount_24h"] = df["amount_minor"]
        df["device_seen_before"] = DEFAULT_IMPUTE_VALUES["device_seen_before"]
        df["beneficiary_seen_before"] = DEFAULT_IMPUTE_VALUES["beneficiary_seen_before"]
        df["account_age_days"] = 180.0
        df["hours_since_last_transaction"] = DEFAULT_IMPUTE_VALUES["hours_since_last_transaction"]
        df["failed_transaction_count"] = 0.0
        df["channel_risk_score"] = channel_to_risk_score("CARD")
        v_cols = [c for c in raw_df.columns if c.startswith("V")]
        if v_cols:
            norm = np.sqrt((raw_df[v_cols].fillna(0.0) ** 2).sum(axis=1))
            df["historical_anomaly_score"] = (norm * 5.0).clip(0.0, 100.0)
        else:
            df["historical_anomaly_score"] = DEFAULT_IMPUTE_VALUES["historical_anomaly_score"]
        df["is_fraud"] = pd.to_numeric(raw_df["Class"], errors="coerce").fillna(0).astype(int)
        return TrainingDatasetSchema.validate(df)


class IEEECISAdapter:
    """Adapter for IEEE-CIS Fraud Detection dataset (TransactionDT, TransactionAmt, isFraud)."""

    name = "ieee_cis"
    license_note = "Kaggle Competition License (research & non-commercial benchmark validation only)"

    def transform(self, raw_df: pd.DataFrame) -> pd.DataFrame:
        base_ts = datetime(2026, 1, 1, 0, 0, 0)
        df = pd.DataFrame(index=raw_df.index)
        dt_sec = pd.to_numeric(raw_df["TransactionDT"], errors="coerce").fillna(0.0)
        df["occurred_at"] = [base_ts + timedelta(seconds=float(s)) for s in dt_sec]
        amounts = pd.to_numeric(raw_df["TransactionAmt"], errors="coerce").fillna(1.0).clip(lower=0.01)
        df["amount_minor"] = (amounts * 100.0).astype(float)
        df["amount_to_average_ratio"] = (amounts / max(1.0, float(amounts.median()))).clip(0.0, 100.0)
        df["transaction_count_1h"] = 1.0
        df["transaction_count_24h"] = 1.0
        df["total_amount_24h"] = df["amount_minor"]
        df["device_seen_before"] = raw_df.get("DeviceInfo", pd.Series(None, index=raw_df.index)).notna().astype(float)
        df["beneficiary_seen_before"] = DEFAULT_IMPUTE_VALUES["beneficiary_seen_before"]
        df["account_age_days"] = pd.to_numeric(raw_df.get("D1", 30.0), errors="coerce").fillna(30.0).clip(lower=0.0)
        df["hours_since_last_transaction"] = DEFAULT_IMPUTE_VALUES["hours_since_last_transaction"]
        df["failed_transaction_count"] = 0.0
        df["channel_risk_score"] = channel_to_risk_score("CARD")
        df["historical_anomaly_score"] = DEFAULT_IMPUTE_VALUES["historical_anomaly_score"]
        df["is_fraud"] = pd.to_numeric(raw_df["isFraud"], errors="coerce").fillna(0).astype(int)
        return TrainingDatasetSchema.validate(df)


class BankSimAdapter:
    """Adapter for BankSim synthetic bank payments dataset (step, amount, category, fraud)."""

    name = "banksim"
    license_note = "CC BY-SA 4.0 (BankSim agent-based synthetic bank payments dataset)"

    def transform(self, raw_df: pd.DataFrame) -> pd.DataFrame:
        base_ts = datetime(2026, 1, 1, 0, 0, 0)
        df = pd.DataFrame(index=raw_df.index)
        steps = pd.to_numeric(raw_df["step"], errors="coerce").fillna(0).astype(int)
        df["occurred_at"] = [base_ts + timedelta(days=int(s)) for s in steps]
        amounts = pd.to_numeric(raw_df["amount"], errors="coerce").fillna(1.0).clip(lower=0.01)
        df["amount_minor"] = (amounts * 100.0).astype(float)
        df["amount_to_average_ratio"] = (amounts / max(1.0, float(amounts.median()))).clip(0.0, 100.0)
        df["transaction_count_1h"] = 1.0
        df["transaction_count_24h"] = 1.0
        df["total_amount_24h"] = df["amount_minor"]
        df["device_seen_before"] = DEFAULT_IMPUTE_VALUES["device_seen_before"]
        df["beneficiary_seen_before"] = DEFAULT_IMPUTE_VALUES["beneficiary_seen_before"]
        df["account_age_days"] = 120.0
        df["hours_since_last_transaction"] = 24.0
        df["failed_transaction_count"] = 0.0
        df["channel_risk_score"] = channel_to_risk_score("BANK_TRANSFER")
        df["historical_anomaly_score"] = DEFAULT_IMPUTE_VALUES["historical_anomaly_score"]
        df["is_fraud"] = pd.to_numeric(raw_df["fraud"], errors="coerce").fillna(0).astype(int)
        return TrainingDatasetSchema.validate(df)


ADAPTER_REGISTRY: dict[str, FraudDatasetAdapter] = {
    "paysim": PaySimAdapter(),
    "credit_card_fraud": CreditCardFraudAdapter(),
    "ieee_cis": IEEECISAdapter(),
    "banksim": BankSimAdapter(),
}
