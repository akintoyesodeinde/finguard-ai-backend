# FinGuard AI Holdout Model Evaluation & Benchmark Report

All metrics below were measured verbatim from the chronological holdout test split (`n = 2,250`, `33` fraud cases, `1.47%` holdout fraud prevalence, seed `42`, recorded in `ml/artifacts/manifest.json` and MLflow SQLite tracking DB `mlruns/mlflow.db`).

## Supervised & Unsupervised Benchmark Comparison

| Model | Version | Threshold | Recall | Precision | F1 | PR-AUC | ROC-AUC | FPR | Brier Score | Expected Fraud Cost (NGN) | p95 Single-Row Latency | Promotion Gate |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **Logistic Regression** (Baseline) | `logistic-v1.0.0` | `0.90` | `87.88%` | `35.80%` | `0.5088` | `0.6006` | `0.9917` | `2.35%` | `0.0398` | `₦1,260,000` | `27.68 ms` | **FAIL** (`FPR 2.35% > 2.0%`) |
| **Random Forest** | `rf-v1.0.0` | `0.47` | `84.85%` | `43.08%` | `0.5714` | `0.6652` | `0.9925` | `1.67%` | `0.0114` | `₦1,435,000` | `328.21 ms` | **FAIL** (`p95 328.21 ms > 100 ms`) |
| **XGBoost** (**Selected Primary**) | `xgboost-v1.0.0` | `0.22` | **`90.91%`** | **`41.10%`** | **`0.5660`** | **`0.6253`** | **`0.9919`** | **`1.94%`** | **`0.0116`** | **`₦965,000`** | **`48.02 ms`** | **PASS** (All 4 Gates Met) |
| **Isolation Forest** (Unsupervised) | `isoforest-v1.0.0` | `0.70` | — | — | — | `0.2133` | — | — | — | — | — | Companion Anomaly Signal |

## Holdout Confusion Matrices (`n = 2,250`)

| Model | True Negatives (TN) | False Positives (FP) | False Negatives (FN) | True Positives (TP) |
|---|---:|---:|---:|---:|
| Logistic Regression | `2,165` | `52` | `4` | `29` |
| Random Forest | `2,180` | `37` | `5` | `28` |
| **XGBoost (Active)** | **`2,174`** | **`43`** | **`3`** | **`30`** |

## Key Engineering Findings

1. **Cost-Optimal Recall Under FPR Cap:** XGBoost captures `30 / 33` holdout fraud events (`90.91%` recall) while holding customer friction to `1.94%` FPR (`43` false positives), achieving the lowest expected fraud loss (`₦965,000`, saving `₦295,000` over Logistic Regression and `₦470,000` over Random Forest on the 2,250-row test window).
2. **Latency Gate Governance:** Random Forest achieved strong PR-AUC (`0.6652`), yet honestly failed the `< 100 ms` p95 single-row latency SLA (`328.21 ms`) — demonstrating why FinGuard AI enforces multi-dimensional promotion gates rather than optimizing offline PR-AUC in isolation.
3. **Drift Baselines Saved:** Decile histograms and reference distributions for all 12 features are frozen in `ml/artifacts/reference_stats_v1.0.0.json` to power continuous PSI & Kolmogorov-Smirnov (KS) drift detection (`ml/monitoring/drift.py`).
