# Machine Learning Lifecycle & Governance Architecture

## End-to-End Reproducible ML Pipeline

```mermaid
flowchart LR
    Data["Synthetic Fraud Generator\n+ Public Dataset Adapters\n(PaySim, IEEE-CIS, CreditCard, BankSim)"]
    Validate["Pandera Schema Validation\n(Zero Nulls / Bounds / Types)"]
    Split["Strict Chronological Split\n70% Train / 15% Val / 15% Test\n(Zero Temporal Leakage)"]
    Fit["Train-Only Preprocessors\n+ Class-Imbalance Weighting"]

    subgraph Models["4 Benchmarked Models"]
        LR["Logistic Regression\n(Interpretable Baseline)"]
        RF["Random Forest\n(Bagged Tree Ensemble)"]
        XGB["XGBoost Classifier\n(Primary .ubj Model)"]
        ISO["Isolation Forest\n(Unsupervised Anomaly)"]
    end

    Eval["Holdout Evaluation\nPR-AUC, ROC-AUC, Recall, Precision,\nFPR, Brier, Expected Fraud Cost, p95 Latency"]
    SHAP["SHAP Explanations\n(Global + Per-Transaction Attributions)"]
    Gate["Promotion Gates\nRecall>=80%, FPR<=2%,\nPR-AUC>Baseline, p95<100ms"]
    Reg["SHA-256 Manifest + MLflow 3.18\n+ Maker-Checker Deployment"]
    Drift["Daily PSI & KS Drift Monitor\n(WARNING >=0.15, CRITICAL >=0.25)"]

    Data --> Validate --> Split --> Fit
    Fit --> LR & RF & XGB & ISO
    LR & RF & XGB & ISO --> Eval --> SHAP --> Gate --> Reg --> Drift
```

## Governance State Machines

### Model Version Lifecycle

```mermaid
stateDiagram-v2
    [*] --> CANDIDATE : Training Run Completed
    CANDIDATE --> STAGING : Passes Automated Quality Gates
    CANDIDATE --> REJECTED : Fails Recall / FPR / Latency Gate
    STAGING --> ACTIVE : Maker-Checker Promotion Approved
    ACTIVE --> ROLLED_BACK : Emergency Rollback by Distinct Approver
    ACTIVE --> RETIRED : Superseded by New Active Version
```

### Investigation Case Lifecycle

```mermaid
stateDiagram-v2
    [*] --> OPEN : Alert Escalated to Case
    OPEN --> IN_REVIEW : Analyst Assigned
    IN_REVIEW --> ESCALATED : Escalated to Senior Analyst / Compliance
    ESCALATED --> IN_REVIEW : Returned with Guidance
    IN_REVIEW --> CONFIRMED : Fraud Confirmed (+ Pending FraudLabel)
    IN_REVIEW --> FALSE_POSITIVE : Legitimate Confirmed (+ Pending FraudLabel)
    ESCALATED --> CONFIRMED : Confirmed by Compliance
    ESCALATED --> FALSE_POSITIVE : Dismissed by Compliance
    CONFIRMED --> CLOSED : Final Audit Sign-off
    FALSE_POSITIVE --> CLOSED : Final Audit Sign-off
```
