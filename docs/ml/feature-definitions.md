# Feature Engineering Contract (`FEATURE_VERSION = "v1.0.0"`)

All 12 core model features are defined in a **single shared contract** (`ml/features/pipeline.py`) consumed identically by offline training (`ml/training/train_pipeline.py`), live transaction scoring (`app/modules/transactions/application/service.py`), and drift monitoring (`ml/monitoring/drift.py`) to eliminate training-serving skew.

| # | Feature Name | Type | Domain Range | Online Source | Fraud Signal Rationale |
|---|---|---|---|---|---|
| 1 | `amount_minor` | `float64` (from `BIGINT`) | `>= 0` | Request payload | Raw transaction magnitude in integer minor units (e.g., kobo/cents) |
| 2 | `amount_to_average_ratio` | `float64` | `>= 0` | `amount_minor / customer_profile.avg_amount_minor` | Detects abrupt spend spikes relative to customer's historical baseline |
| 3 | `transaction_count_1h` | `float64` | `>= 0` | Redis 1h sliding counter (MySQL fallback) | Captures rapid velocity burst / automated card-testing or ATO drain |
| 4 | `transaction_count_24h` | `float64` | `>= 0` | Redis 24h sliding counter (MySQL fallback) | Captures sustained structuring / smurfing waves across a day |
| 5 | `total_amount_24h` | `float64` | `>= 0` | Redis/MySQL 24h cumulative volume | Detects cumulative daily cash-out exceeding normal profile |
| 6 | `device_seen_before` | `float64` (`0.0`/`1.0`) | `{0, 1}` | `customer_devices` lookup | Primary Account Takeover indicator when an unknown device transacts |
| 7 | `beneficiary_seen_before` | `float64` (`0.0`/`1.0`) | `{0, 1}` | `beneficiaries` lookup | Flags first-time mule beneficiary payouts |
| 8 | `account_age_days` | `float64` | `>= 0` | `(occurred_at - customer.created_at).days` | Newly opened synthetic-identity or mule accounts carry higher baseline risk |
| 9 | `hours_since_last_transaction` | `float64` | `>= 0` | `customer_profile.last_transaction_at` | Dormant account awakening combined with large transfer signals compromise |
| 10 | `failed_transaction_count` | `float64` | `>= 0` | `customer_profile.failed_tx_count` | Prior failed attempts indicate credential/PIN probing or velocity testing |
| 11 | `channel_risk_score` | `float64` | `0.0 – 1.0` | Canonical channel risk map (`API`, `WEB`, `MOBILE`, `POS`, `ATM`, `USSD`) | Encodes empirical exposure level across payment rails |
| 12 | `historical_anomaly_score` | `float64` | `0.0 – 100.0` | `customer_profile.historical_anomaly_score` | Carries customer's rolling historical risk trajectory |

## Snapshot Immutability

Every scored transaction persists its exact feature vector and `feature_version` into `transaction_features` (`MySQL 8.4`) so retrospective audits, rescoring comparisons, and model retraining datasets never suffer from point-in-time drift.
