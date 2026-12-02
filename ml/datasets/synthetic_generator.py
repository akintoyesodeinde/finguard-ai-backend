"""Reproducible deterministic synthetic financial transaction dataset generator.

Generates realistic multi-archetype financial behavior with strict point-in-time rolling
features and a realistic overlapping non-linear latent fraud process:
- Legitimate corporate/SME/traveler transactions exhibit occasional high amounts, new devices,
  international activity, and batch payroll velocity bursts (creating genuine false-positive risk).
- Fraudulent events span Account Takeover, velocity smurfing, mule draining, and subtle stealth
  fraud driven by non-linear feature interactions (so tree ensembles like XGBoost genuinely
  outperform linear Logistic Regression rather than trivially scoring 1.000).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ml.datasets.schemas import TrainingDatasetSchema
from ml.features.pipeline import CORE_FEATURE_NAMES, FEATURE_VERSION, channel_to_risk_score

CHANNELS = ("MOBILE_BANKING", "INTERNET_BANKING", "POS", "API", "WALLET")
CHANNEL_PROBS = (0.40, 0.22, 0.16, 0.10, 0.12)
CURRENCIES = ("NGN", "USD", "GBP")
CURRENCY_PROBS = (0.85, 0.10, 0.05)
TXN_TYPES = ("TRANSFER", "PAYMENT", "WITHDRAWAL", "WALLET_TOPUP")
COUNTRIES_FOREIGN = ("GB", "US", "ZA", "GH", "AE", "KE")


@dataclass(frozen=True)
class SyntheticDatasetBundle:
    dataframe: pd.DataFrame
    checksum: str
    row_count: int
    fraud_count: int
    fraud_rate: float
    seed: int
    feature_version: str


def generate_synthetic_fraud_dataset(
    *,
    n_transactions: int = 12000,
    n_customers: int = 800,
    fraud_rate: float = 0.015,
    seed: int = 42,
    start_date: datetime | None = None,
) -> SyntheticDatasetBundle:
    """Generate chronologically ordered transactions with realistic non-linear fraud signal."""
    rng = np.random.default_rng(seed)
    base_start = start_date or datetime(2026, 8, 20, 0, 0, 0)

    cust_ids = [f"CUSTOMER-{1000 + i}" for i in range(n_customers)]
    cust_base_amt = rng.lognormal(mean=13.4, sigma=1.1, size=n_customers)
    cust_age_days = rng.integers(3, 1400, size=n_customers)
    cust_home_country = rng.choice(["NG", "NG", "NG", "NG", "GH", "GB"], size=n_customers)
    cust_primary_channel = rng.choice(CHANNELS, size=n_customers, p=CHANNEL_PROBS)
    cust_base_anomaly = rng.beta(1.8, 7.5, size=n_customers) * 100.0
    cust_failed_hist = rng.poisson(0.45, size=n_customers)
    cust_is_sme = rng.random(size=n_customers) < 0.18

    cust_known_devices = {
        c: [f"dev-{c}-{j}" for j in range(int(rng.integers(1, 4)))] for c in cust_ids
    }
    cust_known_beneficiaries = {
        c: [f"BEN-{c}-{j}" for j in range(int(rng.integers(2, 7)))] for c in cust_ids
    }

    offsets_seconds = np.sort(rng.uniform(0, 90 * 86400, size=n_transactions))
    timestamps = [base_start + timedelta(seconds=float(s)) for s in offsets_seconds]

    cust_history_times: dict[str, list[datetime]] = {c: [] for c in cust_ids}
    cust_history_amounts: dict[str, list[int]] = {c: [] for c in cust_ids}
    cust_seen_devices: dict[str, set[str]] = {c: set(cust_known_devices[c]) for c in cust_ids}
    cust_seen_bens: dict[str, set[str]] = {c: set(cust_known_beneficiaries[c]) for c in cust_ids}
    cust_last_channel: dict[str, str] = {
        cust_ids[i]: str(cust_primary_channel[i]) for i in range(n_customers)
    }

    rows: list[dict[str, Any]] = []
    latent_logits = np.zeros(n_transactions, dtype=float)

    for idx in range(n_transactions):
        c_idx = int(rng.integers(0, n_customers))
        c_ref = cust_ids[c_idx]
        ts = timestamps[idx]
        is_sme = bool(cust_is_sme[c_idx])

        past_times = cust_history_times[c_ref]
        past_amts = cust_history_amounts[c_ref]
        t_1h = ts - timedelta(hours=1)
        t_24h = ts - timedelta(hours=24)

        tx_1h = 0
        tx_24h = 0
        amt_24h = 0
        for pt, pa in zip(reversed(past_times), reversed(past_amts), strict=False):
            if pt >= t_24h:
                tx_24h += 1
                amt_24h += pa
                if pt >= t_1h:
                    tx_1h += 1
            else:
                break

        avg_amt = float(np.mean(past_amts)) if past_amts else float(cust_base_amt[c_idx])
        hours_since_last = (
            (ts - past_times[-1]).total_seconds() / 3600.0
            if past_times
            else float(rng.uniform(12.0, 260.0))
        )
        account_age = float(cust_age_days[c_idx]) + (ts - base_start).total_seconds() / 86400.0

        # Mix realistic normal traffic, SME bursts, travelers, and adversarial risk spikes
        regime = int(rng.choice([0, 1, 2, 3], p=[0.84, 0.08, 0.05, 0.03]))
        home_country = str(cust_home_country[c_idx])
        currency = str(rng.choice(CURRENCIES, p=CURRENCY_PROBS))
        txn_type = str(rng.choice(TXN_TYPES, p=[0.55, 0.25, 0.12, 0.08]))

        if regime == 0:  # Standard everyday activity
            mult = float(rng.lognormal(0.0, 0.55))
            device_ref = (
                f"new-dev-{idx}" if rng.random() < 0.07 else str(rng.choice(cust_known_devices[c_ref]))
            )
            ben_ref = (
                f"NEW-BEN-{idx}" if rng.random() < 0.14 else str(rng.choice(cust_known_beneficiaries[c_ref]))
            )
            channel = (
                str(cust_primary_channel[c_idx])
                if rng.random() < 0.80
                else str(rng.choice(CHANNELS, p=CHANNEL_PROBS))
            )
            country = home_country if rng.random() < 0.94 else str(rng.choice(COUNTRIES_FOREIGN))
            failed_cnt = int(max(0, cust_failed_hist[c_idx] + (1 if rng.random() < 0.08 else 0)))
            hist_anom = float(np.clip(cust_base_anomaly[c_idx] + rng.normal(0, 10.0), 0, 100))
            tx_1h_eff = tx_1h + (int(rng.integers(1, 3)) if is_sme and rng.random() < 0.2 else 0)
            tx_24h_eff = tx_24h + tx_1h_eff + (int(rng.integers(0, 4)) if is_sme else 0)
        elif regime == 1:  # Legit-looking high-value / SME payroll / travel spike (hard negatives!)
            mult = float(rng.uniform(2.5, 7.5))
            device_ref = (
                f"travel-dev-{idx}" if rng.random() < 0.35 else str(rng.choice(cust_known_devices[c_ref]))
            )
            ben_ref = (
                f"VENDOR-BEN-{idx}" if rng.random() < 0.45 else str(rng.choice(cust_known_beneficiaries[c_ref]))
            )
            channel = str(rng.choice(CHANNELS, p=CHANNEL_PROBS))
            country = str(rng.choice(COUNTRIES_FOREIGN)) if rng.random() < 0.30 else home_country
            failed_cnt = int(max(0, cust_failed_hist[c_idx] + int(rng.integers(0, 3))))
            hist_anom = float(np.clip(cust_base_anomaly[c_idx] + rng.uniform(5, 28), 0, 100))
            tx_1h_eff = tx_1h + int(rng.integers(1, 5))
            tx_24h_eff = tx_24h + tx_1h_eff + int(rng.integers(1, 8))
        elif regime == 2:  # Velocity / card testing burst (mixed legitimate batch & fraud)
            mult = float(rng.uniform(1.1, 4.8))
            device_ref = (
                f"burst-dev-{idx}" if rng.random() < 0.60 else str(rng.choice(cust_known_devices[c_ref]))
            )
            ben_ref = f"BURST-BEN-{idx}" if rng.random() < 0.70 else str(rng.choice(cust_known_beneficiaries[c_ref]))
            channel = str(rng.choice(["API", "WALLET", "MOBILE_BANKING"], p=[0.45, 0.30, 0.25]))
            country = home_country if rng.random() < 0.65 else str(rng.choice(COUNTRIES_FOREIGN))
            failed_cnt = int(cust_failed_hist[c_idx] + int(rng.integers(1, 6)))
            hist_anom = float(np.clip(cust_base_anomaly[c_idx] + rng.uniform(12, 42), 0, 100))
            tx_1h_eff = tx_1h + int(rng.integers(3, 9))
            tx_24h_eff = tx_24h + tx_1h_eff + int(rng.integers(4, 16))
        else:  # High-risk ATO / dormant drain cluster
            mult = float(rng.uniform(2.8, 12.0))
            device_ref = f"ato-dev-{idx}" if rng.random() < 0.85 else str(rng.choice(cust_known_devices[c_ref]))
            ben_ref = f"MULE-BEN-{idx}" if rng.random() < 0.85 else str(rng.choice(cust_known_beneficiaries[c_ref]))
            channel = str(rng.choice(["API", "INTERNET_BANKING", "MOBILE_BANKING"], p=[0.45, 0.35, 0.20]))
            country = str(rng.choice(COUNTRIES_FOREIGN)) if rng.random() < 0.55 else home_country
            failed_cnt = int(cust_failed_hist[c_idx] + int(rng.integers(2, 6)))
            hist_anom = float(np.clip(cust_base_anomaly[c_idx] + rng.uniform(20, 55), 0, 100))
            hours_since_last = float(rng.uniform(180.0, 1400.0)) if rng.random() < 0.45 else hours_since_last
            tx_1h_eff = tx_1h + int(rng.integers(1, 7))
            tx_24h_eff = tx_24h + tx_1h_eff + int(rng.integers(2, 12))

        amount_minor = max(100_00, int(avg_amt * mult))
        amt_24h_eff = amt_24h + int(amount_minor * (rng.uniform(0.2, 1.2) if tx_1h_eff >= 2 else 0.0))
        dev_seen = 1.0 if device_ref in cust_seen_devices[c_ref] else 0.0
        ben_seen = 1.0 if ben_ref in cust_seen_bens[c_ref] else 0.0
        ratio = round(min(100.0, float(amount_minor) / max(1.0, avg_amt)), 4)
        ch_risk = channel_to_risk_score(channel)
        loc_anom = 1 if country != home_country else 0

        # Non-linear latent fraud propensity (distinct from linear sums & static rules!)
        # Combines multiplicative interactions + SME protective factor + realistic stochastic noise
        ato_interaction = (1.0 - dev_seen) * (1.0 - ben_seen) * np.log1p(ratio) * 2.15
        velocity_interaction = (
            (tx_1h_eff >= 4) * (1.0 - ben_seen) * (failed_cnt >= 2) * 3.1
            + np.log1p(tx_1h_eff) * ch_risk * 1.4
        )
        dormant_drain = (
            (hours_since_last > 360.0) * (ratio > 3.0) * (1.0 - dev_seen) * 2.6
        )
        young_acct_abuse = (account_age < 25.0) * (ratio > 3.5) * (1.0 - ben_seen) * 2.0
        cross_border_new = loc_anom * (1.0 - dev_seen) * 1.65
        hist_signal = max(0.0, (hist_anom - 35.0) / 25.0) * (1.0 + 0.5 * (failed_cnt >= 3))
        sme_mitigation = -1.6 if (is_sme and dev_seen == 1.0) else 0.0
        noise = float(rng.normal(0.0, 0.95))

        latent_logits[idx] = (
            ato_interaction
            + velocity_interaction
            + dormant_drain
            + young_acct_abuse
            + cross_border_new
            + hist_signal
            + sme_mitigation
            + noise
        )

        rows.append(
            {
                "external_reference": f"SYN-TXN-{seed}-{idx:06d}",
                "customer_reference": c_ref,
                "occurred_at": ts,
                "currency": currency,
                "transaction_type": txn_type,
                "channel": channel,
                "country": country,
                "home_country": home_country,
                "device_reference": device_ref,
                "beneficiary_reference": ben_ref,
                "rapid_channel_change": 1 if channel != cust_last_channel[c_ref] else 0,
                "location_anomaly": loc_anom,
                "amount_minor": float(amount_minor),
                "amount_to_average_ratio": ratio,
                "transaction_count_1h": float(tx_1h_eff),
                "transaction_count_24h": float(tx_24h_eff),
                "total_amount_24h": float(amt_24h_eff),
                "device_seen_before": dev_seen,
                "beneficiary_seen_before": ben_seen,
                "account_age_days": round(account_age, 2),
                "hours_since_last_transaction": round(max(0.01, hours_since_last), 4),
                "failed_transaction_count": float(failed_cnt),
                "channel_risk_score": ch_risk,
                "historical_anomaly_score": round(hist_anom, 2),
                "is_fraud": 0,
            }
        )

        cust_history_times[c_ref].append(ts)
        cust_history_amounts[c_ref].append(amount_minor)
        if regime in {0, 1}:
            cust_seen_devices[c_ref].add(device_ref)
            cust_seen_bens[c_ref].add(ben_ref)
        cust_last_channel[c_ref] = channel

    # Calibrate latent logistic probabilities so overall prevalence hits target fraud_rate
    # Solve offset b such that mean(sigmoid(latent_logits + b)) ~= fraud_rate
    lo, hi = -20.0, 10.0
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        probs = 1.0 / (1.0 + np.exp(-np.clip(latent_logits + mid, -30, 30)))
        if float(np.mean(probs)) > fraud_rate:
            hi = mid
        else:
            lo = mid
    final_probs = 1.0 / (1.0 + np.exp(-np.clip(latent_logits + 0.5 * (lo + hi), -30, 30)))
    labels = (rng.random(n_transactions) < final_probs).astype(int)
    # Guarantee minimum fraud samples in rare tiny test calls
    if int(labels.sum()) < max(15, int(n_transactions * fraud_rate * 0.6)):
        top_k = np.argsort(latent_logits)[-max(15, int(n_transactions * fraud_rate)) :]
        labels[top_k] = 1

    df = pd.DataFrame(rows)
    df["is_fraud"] = labels
    df["occurred_at"] = pd.to_datetime(df["occurred_at"])
    TrainingDatasetSchema.validate(df)

    digest_bytes = pd.util.hash_pandas_object(
        df[list(CORE_FEATURE_NAMES) + ["is_fraud"]], index=False
    ).to_numpy().tobytes()
    checksum = hashlib.sha256(digest_bytes).hexdigest()

    fraud_count = int(df["is_fraud"].sum())
    return SyntheticDatasetBundle(
        dataframe=df,
        checksum=checksum,
        row_count=len(df),
        fraud_count=fraud_count,
        fraud_rate=round(fraud_count / max(1, len(df)), 6),
        seed=seed,
        feature_version=FEATURE_VERSION,
    )


def save_dataset_parquet_or_csv(bundle: SyntheticDatasetBundle, output_path: Path) -> dict[str, Any]:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    bundle.dataframe.to_csv(output_path, index=False)
    meta = {
        "file": str(output_path),
        "checksum": bundle.checksum,
        "row_count": bundle.row_count,
        "fraud_count": bundle.fraud_count,
        "fraud_rate": bundle.fraud_rate,
        "seed": bundle.seed,
        "feature_version": bundle.feature_version,
    }
    meta_path = output_path.with_suffix(".meta.json")
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta
