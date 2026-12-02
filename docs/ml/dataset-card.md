# FinGuard AI Dataset Card (`finguard-synthetic-v1`)

## Dataset Identity & Provenance

| Attribute | Value |
|---|---|
| **Dataset Name** | `finguard-synthetic-v1` |
| **Generator Module** | `ml/datasets/synthetic_generator.py` |
| **Feature Contract Version** | `v1.0.0` (12 core engineered features validated by `ml/datasets/schemas.py` Pandera schema) |
| **Benchmark Row Count** | `15,000` chronologically ordered transactions (`800` customers, 30-day window) |
| **Fraud Prevalence** | `226` fraudulent transactions (`1.5067%`) — realistic severe class imbalance |
| **Deterministic Seed** | `42` |
| **Dataset SHA-256 Checksum** | `60bcb77aa4a4057526403b97ddf8c17d3747224acfe21500de4c90b81067ad23` |
| **Supported Public Dataset Adapters** | `PaySimAdapter`, `IEEECISAdapter`, `CreditCardFraudAdapter`, `BankSimAdapter` (`ml/datasets/adapters.py`) |

## Realism & Non-Trivial Overlap Characteristics

To prevent unrealistic `ROC-AUC = 1.00` overfitting, `generate_synthetic_fraud_dataset` deliberately models overlapping legitimate and fraudulent behavioral regimes:
- **Legitimate High-Value / Travel Spikes:** Business SMEs and traveling customers periodically trigger unfamiliar devices, new beneficiaries, or elevated amount ratios without being fraudulent.
- **Fraud Typologies Simulated:** Account Takeover (ATO), rapid velocity bursts, structuring/smurfing just below review thresholds, mule-account cash-out chains, and credential stuffing following prior failed transactions.
- **Strict Temporal Splitting (`ml/preprocessing/splitter.py`):**
  - Training Set: `10,500` rows (`162` frauds) — earliest 70% by `occurred_at`
  - Validation Set: `2,250` rows (`31` frauds) — next 15% (used exclusively for threshold optimization at `FPR <= 2%`)
  - Holdout Test Set: `2,250` rows (`33` frauds) — final 15% (never touched during training, scaling, or threshold tuning)

## Privacy & Regulatory Posture

Contains **100% synthetic sandbox records** with zero real customer PII, real PANs, real BVNs, or live banking balances.
