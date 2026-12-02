"""CLI script to train, evaluate, checksum, and persist all FinGuard AI ML models."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ml.training.train_pipeline import run_full_training_benchmark


def main() -> None:
    parser = argparse.ArgumentParser(description="Train FinGuard AI fraud detection models.")
    parser.add_argument("--transactions", type=int, default=12000)
    parser.add_argument("--customers", type=int, default=800)
    parser.add_argument("--fraud-rate", type=float, default=0.015)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--version", type=str, default="1.0.0")
    parser.add_argument("--artifacts-dir", type=str, default="./ml/artifacts")
    args = parser.parse_args()

    results = run_full_training_benchmark(
        artifacts_dir=Path(args.artifacts_dir),
        n_transactions=args.transactions,
        n_customers=args.customers,
        fraud_rate=args.fraud_rate,
        seed=args.seed,
        version_tag=args.version,
    )
    print(json.dumps(
        {
            "dataset": results["dataset"],
            "split_sizes": results["split_sizes"],
            "summary": {
                k: {
                    "version": v["version"],
                    "checksum": v["artifact_checksum"][:16] + "...",
                    "metrics": v["metrics"],
                }
                for k, v in results["models"].items()
            },
        },
        indent=2,
    ))


if __name__ == "__main__":
    main()
