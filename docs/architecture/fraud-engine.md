# Fraud Detection, Hybrid Risk Scoring & Transactional Outbox Architecture

## End-to-End Real-Time Scoring & Event Delivery Flow

```mermaid
sequenceDiagram
    autonumber
    participant Client as External API Client
    participant API as FastAPI Transaction Router
    participant Redis as Redis 7.4 (Cache & Velocity)
    participant MySQL as MySQL 8.4 LTS (ACID Tx)
    participant Rules as Declarative Rule Engine
    participant ML as XGBoost + IsoForest + SHAP
    participant Outbox as Outbox Publisher
    participant RMQ as RabbitMQ Exchange
    participant Celery as Celery Workers

    Client->>API: POST /api/v1/transactions (Bearer + Idempotency-Key)
    API->>MySQL: Reserve Idempotency-Key (check payload SHA-256)
    alt Replay with identical payload
        API-->>Client: Return stored response_json (201/200)
    else Replay with mismatched payload
        API-->>Client: 409 Conflict (IDEMPOTENCY_CONFLICT)
    end

    API->>Redis: Read velocity counters (1h/24h) & active rules cache
    alt Redis unavailable
        API->>MySQL: Fallback query for velocity & active rules
    end
    API->>Rules: Evaluate active declarative rules (10 categories)
    API->>ML: Predict fraud_probability, anomaly_score & SHAP values
    API->>API: Compute hybrid score (0.60 ML + 0.25 Rules + 0.15 Anomaly)<br/>or Approved Fallback (0.85 Rules + 0.15 Behavioral Baseline)
    API->>MySQL: COMMIT Transaction + Features + RuleEvaluations +<br/>RiskAssessment + RiskFactors + RiskDecision +<br/>FraudAlert (if >=55) + OutboxEvents
    API->>Redis: Best-effort update velocity counters
    API-->>Client: 201 Created (Risk Score, Level, Advisory Recommendation, Reason Codes)

    loop Every 2 seconds
        Outbox->>MySQL: SELECT PENDING outbox_events FOR UPDATE SKIP LOCKED
        Outbox->>RMQ: Publish durable JSON event (correlation_id, event_id)
        Outbox->>MySQL: Mark PUBLISHED
    end

    RMQ->>Celery: Deliver to specialized queue (8 queues)
    Celery->>MySQL: INSERT INTO processed_events (event_id, consumer_name)
    alt Already processed
        Celery-->>RMQ: ACK (idempotent no-op)
    else First delivery
        Celery->>MySQL: Execute async task (notifications, analytics, webhooks, reports)
        Celery-->>RMQ: ACK
    end
```

## Hybrid Risk Scoring Formula

| Mode | Formula | Condition |
|---|---|---|
| **Standard Hybrid** | $\text{RiskScore} = 0.60 \times (\text{MLProb} \times 100) + 0.25 \times \text{RulesScore} + 0.15 \times \text{AnomalyScore}$ | Integrity-verified ML model available |
| **Mandatory Policy Override** | $\text{RiskScore} = 100.00$, `CRITICAL`, rule's override recommendation (e.g., `DECLINE`) | Any matched rule sets `mandatory_override = true` (e.g., sanctioned destination / compromised device) |
| **Approved ML Fallback** | $\text{RiskScore} = 0.85 \times \text{RulesScore} + 0.15 \times \text{BehavioralBaseline}$ + reason code `ML_UNAVAILABLE_FALLBACK_ACTIVE` | ML inference error, timeout, or artifact checksum failure (`ml_fallback_active = true`) |

## Default Risk Bands & Advisory Recommendations

| Score Range | Risk Level | Advisory Recommendation | Automatic Alert |
|---|---|---|---|
| `0.00 – 29.99` | `LOW` | `ALLOW` | No |
| `30.00 – 59.99` | `MEDIUM` | `STEP_UP` | No |
| `60.00 – 79.99` | `HIGH` | `REVIEW` | Yes (`HIGH` severity) |
| `80.00 – 100.00` | `CRITICAL` | `DECLINE` | Yes (`CRITICAL` severity) |
