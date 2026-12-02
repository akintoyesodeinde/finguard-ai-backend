"""Reproducible API latency & throughput performance benchmark script (Section 26.4)."""

from __future__ import annotations

import asyncio
import json
import statistics
import time
from datetime import UTC, datetime

import httpx


async def run_benchmark(
    *,
    base_url: str = "http://127.0.0.1:8000/api/v1",
    api_bearer: str,
    n_requests: int = 100,
    concurrency: int = 10,
) -> dict[str, object]:
    sem = asyncio.Semaphore(concurrency)
    scoring_latencies_ms: list[float] = []
    read_latencies_ms: list[float] = []
    errors = 0

    async with httpx.AsyncClient(base_url=base_url, timeout=30.0) as client:
        t_start = time.perf_counter()

        async def _post_one(idx: int) -> None:
            nonlocal errors
            async with sem:
                t0 = time.perf_counter()
                ref = f"PERF-TXN-{int(t_start)}-{idx:05d}"
                try:
                    resp = await client.post(
                        "/transactions",
                        headers={
                            "Authorization": f"Bearer {api_bearer}",
                            "Idempotency-Key": f"perf-{ref}",
                        },
                        json={
                            "external_reference": ref,
                            "customer_reference": f"PERF-CUST-{idx % 40}",
                            "amount_minor": 12_500_000 + (idx * 1000),
                            "currency": "NGN",
                            "transaction_type": "TRANSFER",
                            "channel": "MOBILE_BANKING",
                            "country": "NG",
                            "device_reference": f"perf-dev-{idx % 40}",
                            "beneficiary_reference": f"PERF-BEN-{idx % 20}",
                            "occurred_at": datetime.now(UTC).isoformat(),
                        },
                    )
                    elapsed = (time.perf_counter() - t0) * 1000.0
                    if resp.status_code in {201, 202}:
                        scoring_latencies_ms.append(elapsed)
                    else:
                        errors += 1
                except Exception:
                    errors += 1

        await asyncio.gather(*[_post_one(i) for i in range(n_requests)])
        total_sec = time.perf_counter() - t_start

        for _ in range(30):
            t0 = time.perf_counter()
            r = await client.get("/health/live")
            if r.status_code == 200:
                read_latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    scoring_sorted = sorted(scoring_latencies_ms)
    read_sorted = sorted(read_latencies_ms)

    def pct(arr: list[float], p: float) -> float:
        if not arr:
            return 0.0
        idx = min(len(arr) - 1, int(round((p / 100.0) * (len(arr) - 1))))
        return round(arr[idx], 2)

    return {
        "n_requests": n_requests,
        "concurrency": concurrency,
        "errors": errors,
        "total_duration_seconds": round(total_sec, 3),
        "throughput_tps": round(len(scoring_sorted) / max(0.001, total_sec), 2),
        "scoring_latency_p50_ms": pct(scoring_sorted, 50),
        "scoring_latency_p95_ms": pct(scoring_sorted, 95),
        "scoring_latency_mean_ms": round(statistics.mean(scoring_sorted), 2) if scoring_sorted else 0.0,
        "standard_api_p95_ms": pct(read_sorted, 95),
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/api/v1")
    parser.add_argument("--bearer", required=True)
    parser.add_argument("--requests", type=int, default=60)
    parser.add_argument("--concurrency", type=int, default=6)
    args = parser.parse_args()
    out = asyncio.run(
        run_benchmark(
            base_url=args.base_url,
            api_bearer=args.bearer,
            n_requests=args.requests,
            concurrency=args.concurrency,
        )
    )
    print(json.dumps(out, indent=2))
