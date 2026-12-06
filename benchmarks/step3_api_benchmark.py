"""Step 3 local API, model, database, and concurrency performance benchmark.

Measures honestly on the current machine using the real Phase 2 model (`models/`)
and SQLite WAL mode without fabricating production-scale claims.

Usage:
  python benchmarks/step3_api_benchmark.py
"""

from __future__ import annotations

import asyncio
import json
import os
import platform
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np
import psutil

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.core.config import Settings  # noqa: E402
from src.main import create_app  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))


async def run_benchmark() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        db_file = Path(tmp) / "bench.db"
        settings = Settings(
            database_url=f"sqlite:///{db_file.as_posix()}",
            models_dir=Path("models"),
            policies_dir=Path("policies"),
        )
        app = create_app(settings=settings)

        async with app.router.lifespan_context(app):
            cold_warmup_ms = app.state.cold_warmup_ms
            warmup_inference_ms = app.state.warmup_inference_ms

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://bench") as client:
                ts = datetime(2026, 12, 5, 11, 30, tzinfo=IST).isoformat()
                samples = [
                    "Thank you for verifying. Your installment of Rs. 18,900 is scheduled for Friday.",
                    "If you do not pay today, our recovery team will visit your workplace.",
                    "Transfer 50 percent now and I am writing off the rest personally.",
                    "Your overdue balance on LN-XXXX-4821 is Rs. 45,000.",
                ]

                # 1. Sequential warm HTTP gateway benchmark (n=60)
                http_lats = []
                nlp_lats = []
                db_audit_est_lats = []
                for i in range(60):
                    t0 = time.perf_counter()
                    resp = await client.post(
                        "/api/v1/gateway/evaluate",
                        json={
                            "call_id": f"seq_bench_{i // 3}",
                            "event_id": f"e_seq_{i}",
                            "agent_id": "ag_bench",
                            "customer_id": f"cust_{i // 3}",
                            "speaker": "agent",
                            "text": samples[i % len(samples)],
                            "timestamp": ts,
                            "sequence_no": (i % 3) + 1,
                            "auth_state": "VERIFIED" if i % 4 != 3 else "UNVERIFIED",
                        },
                    )
                    http_ms = (time.perf_counter() - t0) * 1000.0
                    assert resp.status_code == 200
                    body = resp.json()
                    http_lats.append(http_ms)
                    nlp_lats.append(body["latency_breakdown"]["nlp_inference_ms"])
                    db_audit_est_lats.append(
                        max(0.0, body["latency_breakdown"]["total_ms"] - body["latency_breakdown"]["nlp_inference_ms"])
                    )

                # 2. Concurrent burst benchmark (n=40 across 8 parallel calls)
                burst_t0 = time.perf_counter()
                burst_tasks = [
                    client.post(
                        "/api/v1/gateway/evaluate",
                        json={
                            "call_id": f"burst_call_{i % 8}",
                            "event_id": f"e_burst_{i}",
                            "agent_id": "ag_bench",
                            "customer_id": f"cust_b_{i % 8}",
                            "speaker": "agent",
                            "text": samples[i % len(samples)],
                            "timestamp": ts,
                            "sequence_no": (i // 8) + 1,
                            "auth_state": "VERIFIED",
                        },
                    )
                    for i in range(40)
                ]
                burst_resps = await asyncio.gather(*burst_tasks)
                burst_total_s = time.perf_counter() - burst_t0
                assert all(r.status_code == 200 for r in burst_resps)

                # 3. DB read query latency (/audit + /analytics/summary)
                read_lats = []
                for _ in range(20):
                    t_r = time.perf_counter()
                    ra = await client.get("/api/v1/analytics/summary")
                    assert ra.status_code == 200
                    read_lats.append((time.perf_counter() - t_r) * 1000.0)

        rss_mb = round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 2)
        return {
            "environment": {
                "os": platform.platform(),
                "python": platform.python_version(),
                "cpu_count": os.cpu_count(),
                "ram_total_gb": round(psutil.virtual_memory().total / (1024**3), 2),
                "database": "SQLite WAL (local file)",
                "model_version": "sentinel-nlp-v1.0.0",
            },
            "startup": {
                "cold_warmup_total_ms": cold_warmup_ms,
                "warmup_first_inference_ms": warmup_inference_ms,
            },
            "sequential_gateway_n60": {
                "http_p50_ms": round(float(np.percentile(http_lats, 50)), 3),
                "http_p95_ms": round(float(np.percentile(http_lats, 95)), 3),
                "http_p99_ms": round(float(np.percentile(http_lats, 99)), 3),
                "model_only_p50_ms": round(float(np.percentile(nlp_lats, 50)), 3),
                "model_only_p95_ms": round(float(np.percentile(nlp_lats, 95)), 3),
                "non_model_pipeline_and_db_p50_ms": round(float(np.percentile(db_audit_est_lats, 50)), 3),
                "non_model_pipeline_and_db_p95_ms": round(float(np.percentile(db_audit_est_lats, 95)), 3),
            },
            "concurrent_burst_n40_8calls": {
                "total_wall_seconds": round(burst_total_s, 3),
                "throughput_events_per_sec": round(40.0 / burst_total_s, 2),
            },
            "analytics_db_read_n20": {
                "p50_ms": round(float(np.percentile(read_lats, 50)), 3),
                "p95_ms": round(float(np.percentile(read_lats, 95)), 3),
            },
            "process_rss_mb": rss_mb,
        }


if __name__ == "__main__":
    result = asyncio.run(run_benchmark())
    print(json.dumps(result, indent=2))
