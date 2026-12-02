"""ML pipeline tests: Pandera validation, zero temporal leakage, dataset adapters, checksum & SHAP."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from ml.datasets.adapters import (
    BankSimAdapter,
    CreditCardFraudAdapter,
    IEEECISAdapter,
    PaySimAdapter,
)
from ml.datasets.schemas import TrainingDatasetSchema
from ml.datasets.synthetic_generator import generate_synthetic_fraud_dataset
from ml.features.pipeline import CORE_FEATURE_NAMES
from ml.inference.engine import FraudMLInferenceEngine, verify_artifact_checksum
from ml.monitoring.drift import compute_drift_report
from ml.preprocessing.splitter import chronological_train_val_test_split


@pytest.mark.ml
def test_synthetic_generator_reproducibility_and_pandera_schema() -> None:
    b1 = generate_synthetic_fraud_dataset(n_transactions=800, n_customers=80, fraud_rate=0.02, seed=77)
    b2 = generate_synthetic_fraud_dataset(n_transactions=800, n_customers=80, fraud_rate=0.02, seed=77)
    assert b1.checksum == b2.checksum
    assert b1.row_count == 800
    TrainingDatasetSchema.validate(b1.dataframe)


@pytest.mark.ml
def test_chronological_split_has_zero_temporal_leakage() -> None:
    bundle = generate_synthetic_fraud_dataset(n_transactions=1000, n_customers=100, fraud_rate=0.02, seed=11)
    split = chronological_train_val_test_split(bundle.dataframe)
    assert len(split.X_train) == 700
    assert len(split.X_val) == 150
    assert len(split.X_test) == 150
    assert split.train_end <= split.val_end


@pytest.mark.ml
def test_external_benchmark_dataset_adapters() -> None:
    paysim = pd.DataFrame({"step": [1, 2], "type": ["TRANSFER", "PAYMENT"], "amount": [5000.0, 200.0], "oldbalanceOrg": [10000.0, 5000.0], "isFraud": [1, 0]})
    assert len(PaySimAdapter().transform(paysim)) == 2

    cc = pd.DataFrame({"Time": [10, 20], "Amount": [120.5, 45.0], "V1": [2.3, -0.4], "V2": [-1.2, 0.2], "Class": [1, 0]})
    assert len(CreditCardFraudAdapter().transform(cc)) == 2

    ieee = pd.DataFrame({"TransactionDT": [86400, 90000], "TransactionAmt": [250.0, 30.0], "DeviceInfo": ["iOS", None], "D1": [5, 120], "isFraud": [1, 0]})
    assert len(IEEECISAdapter().transform(ieee)) == 2

    banksim = pd.DataFrame({"step": [1, 2], "amount": [150.0, 12.0], "fraud": [1, 0]})
    assert len(BankSimAdapter().transform(banksim)) == 2


@pytest.mark.ml
def test_trained_artifacts_verify_checksum_predict_and_explain_shap() -> None:
    engine = FraudMLInferenceEngine(artifacts_dir=Path("ml/artifacts"))
    assert engine.load_from_manifest("xgboost") is True

    sample_features = {
        "amount_minor": 95_000_000.0,
        "amount_to_average_ratio": 8.5,
        "transaction_count_1h": 6.0,
        "transaction_count_24h": 14.0,
        "total_amount_24h": 180_000_000.0,
        "device_seen_before": 0.0,
        "beneficiary_seen_before": 0.0,
        "account_age_days": 12.0,
        "hours_since_last_transaction": 0.2,
        "failed_transaction_count": 4.0,
        "channel_risk_score": 0.65,
        "historical_anomaly_score": 78.0,
    }
    res = engine.predict(sample_features)
    assert res.available is True
    assert res.fraud_probability is not None
    assert 0.0 <= res.fraud_probability <= 1.0
    assert res.anomaly_score is not None
    assert 0.0 <= res.anomaly_score <= 100.0
    assert set(res.shap_contributions.keys()) == set(CORE_FEATURE_NAMES)
    # Warm inference latency check (excludes cold-start model load)
    res_warm = engine.predict(sample_features)
    assert res_warm.inference_latency_ms < 500.0

    # Tampered checksum must be rejected
    manifest = engine.get_manifest()
    assert manifest is not None
    xgb_path = Path(manifest["models"]["xgboost"]["artifact_path"])
    assert verify_artifact_checksum(xgb_path, "0" * 64) is False


@pytest.mark.ml
def test_drift_monitoring_detects_shifted_distribution() -> None:
    engine = FraudMLInferenceEngine(artifacts_dir=Path("ml/artifacts"))
    manifest = engine.get_manifest()
    assert manifest is not None
    ref_path = manifest["reference_stats_path"]

    shifted = pd.DataFrame(
        [
            {
                "amount_minor": 999_000_000.0,
                "amount_to_average_ratio": 45.0,
                "transaction_count_1h": 12.0,
                "transaction_count_24h": 40.0,
                "total_amount_24h": 2_000_000_000.0,
                "device_seen_before": 0.0,
                "beneficiary_seen_before": 0.0,
                "account_age_days": 1.0,
                "hours_since_last_transaction": 0.01,
                "failed_transaction_count": 9.0,
                "channel_risk_score": 0.65,
                "historical_anomaly_score": 95.0,
            }
            for _ in range(50)
        ]
    )
    drift = compute_drift_report(
        reference_stats_path=ref_path,
        current_features_df=shifted,
        current_probabilities=[0.92] * 50,
    )
    assert drift["drift_score"] > 0.20
    assert drift["alert_triggered"] is True
