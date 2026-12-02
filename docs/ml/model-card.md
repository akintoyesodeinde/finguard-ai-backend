# FinGuard AI Primary Fraud Model Card (`xgboost-v1.0.0`)

## Model Details

| Field | Value |
|---|---|
| **Model Name / Version** | `finguard-xgboost` / `xgboost-v1.0.0` |
| **Companion Anomaly Model** | `finguard-isolation-forest` / `isoforest-v1.0.0` |
| **Algorithm** | Gradient Boosted Decision Trees (`xgboost 3.4.1`, `tree_method="hist"`) |
| **Artifact Format** | Native XGBoost Universal Binary JSON (`xgboost_v1.0.0.ubj`) — zero arbitrary pickle execution |
| **Artifact SHA-256** | `095873225c1caff1dd32743c669a7a2da992360d9a529b65f147b1a6896500e4` |
| **MLflow Run ID** | `bd13aa2ec8bc426ca0a6ab72f95f51db` |
| **Decision Threshold** | `0.22` (selected strictly on chronological validation split targeting `FPR <= 2.0%`) |
| **Promotion Gate Result** | **PASSED** (`Recall 90.91% >= 80%`, `FPR 1.94% <= 2%`, `PR-AUC 0.6253 > LR baseline 0.6006`, `p95 48.02 ms < 100 ms`) |

## Intended Use & Out-of-Scope Boundaries

- **Intended Use:** Produces calibrated fraud probability (`0.0–1.0`) and per-transaction **SHAP TreeExplainer** feature attributions feeding FinGuard AI's hybrid risk engine (`0.60 ML + 0.25 Rules + 0.15 Isolation Forest`) to advise fraud analysts and institutional risk policies in sandbox mode.
- **Out-of-Scope:** Must NOT be used as an unmonitored autonomous payment blocker without institutional risk policy rules, human investigation review, and real-production dataset retraining.

## Explainability (Top Global SHAP Drivers — Holdout Test Set)

| Rank | Feature | Mean `|SHAP|` | Analyst Reason Code |
|---|---|---|---|
| 1 | `device_seen_before` | `1.5310` | `UNFAMILIAR_DEVICE_SIGNAL` |
| 2 | `historical_anomaly_score` | `1.4054` | `HISTORICAL_ANOMALY_PATTERN` |
| 3 | `amount_to_average_ratio` | `1.1379` | `UNUSUAL_AMOUNT_RATIO` |
| 4 | `transaction_count_1h` | `1.0276` | `HIGH_1H_VELOCITY` |
| 5 | `transaction_count_24h` | `0.9930` | `HIGH_24H_VELOCITY` |
| 6 | `beneficiary_seen_before` | `0.7846` | `UNFAMILIAR_BENEFICIARY_SIGNAL` |
| 7 | `hours_since_last_transaction` | `0.7565` | `IRREGULAR_ACTIVITY_GAP` |
| 8 | `account_age_days` | `0.6153` | `YOUNG_ACCOUNT_AGE` |

## Operational Failure Mode & Fallback

Before loading `xgboost_v1.0.0.ubj`, `FraudMLInferenceEngine` verifies its SHA-256 digest against `manifest.json`. If verification fails or inference errors occur, the hybrid risk engine fails safely into the **Approved Fallback Policy** (`0.85 × RulesScore + 0.15 × BehavioralBaseline`) and emits `ML_UNAVAILABLE_FALLBACK_ACTIVE` + Prometheus counter `finguard_ml_fallback_total`.
