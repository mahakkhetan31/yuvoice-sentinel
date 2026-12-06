"""Step 4 comprehensive per-stage latency, concurrency, and memory benchmark.

Profiles the real Phase 2 model (`models/`) + SQLite WAL backend across:
- Cold startup & warmup inference
- Sequential HTTP gateway calls (n=80) with full stage breakdown
- Customer ingestion path (n=40)
- Concurrent multi-call burst (n=48 across 8 calls)
- Analytics & audit query latency (n=20)

Usage:
  python benchmarks/step4_perf_benchmark.py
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


def _pct(arr: list[float]) -> dict[str, float]:
    return {
        "p50_ms": round(float(np.percentile(arr, 50)), 3),
        "p95_ms": round(float(np.percentile(arr, 95)), 3),
        "p99_ms": round(float(np.percentile(arr, 99)), 3),
        "mean_ms": round(float(np.mean(arr)), 3),
    }


async def run_benchmark() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        db_file = Path(tmp) / "step4_bench.db"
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

                # 1. Customer ingestion path (n=40, bypasses agent NLP classifier)
                cust_http = []
                for i in range(40):
                    t0 = time.perf_counter()
                    rc = await client.post(
                        "/api/v1/events/ingest",
                        json={
                            "call_id": f"cust_bench_{i // 4}",
                            "event_id": f"c_seq_{i}",
                            "agent_id": "ag_bench",
                            "customer_id": f"cust_{i // 4}",
                            "speaker": "customer",
                            "text": "I can pay the installment on Monday morning.",
                            "timestamp": ts,
                            "sequence_no": (i % 4) + 1,
                            "auth_state": "VERIFIED",
                        },
                    )
                    cust_http.append((time.perf_counter() - t0) * 1000.0)
                    assert rc.status_code == 200

                # 2. Sequential warm HTTP agent gateway benchmark (n=80)
                stages: dict[str, list[float]] = {
                    "http_total": [],
                    "pipeline_total": [],
                    "validation": [],
                    "context": [],
                    "rule_engine": [],
                    "nlp_inference": [],
                    "decision_engine": [],
                    "gateway": [],
                    "audit_and_db_overhead": [],
                    "http_serialize_overhead": [],
                }
                for i in range(80):
                    t0 = time.perf_counter()
                    resp = await client.post(
                        "/api/v1/gateway/evaluate",
                        json={
                            "call_id": f"seq_bench_{i // 4}",
                            "event_id": f"e_seq_{i}",
                            "agent_id": "ag_bench",
                            "customer_id": f"cust_s_{i // 4}",
                            "speaker": "agent",
                            "text": samples[i % len(samples)],
                            "timestamp": ts,
                            "sequence_no": (i % 4) + 1,
                            "auth_state": "VERIFIED" if i % 4 != 3 else "UNVERIFIED",
                        },
                    )
                    http_ms = (time.perf_counter() - t0) * 1000.0
                    assert resp.status_code == 200
                    lb = resp.json()["latency_breakdown"]
                    stages["http_total"].append(http_ms)
                    stages["pipeline_total"].append(lb["total_ms"])
                    stages["validation"].append(lb["validation_ms"])
                    stages["context"].append(lb["context_ms"])
                    stages["rule_engine"].append(lb["rule_engine_ms"])
                    stages["nlp_inference"].append(lb["nlp_inference_ms"])
                    stages["decision_engine"].append(lb["decision_engine_ms"])
                    stages["gateway"].append(lb["gateway_ms"])
                    measured_compute = (
                        lb["validation_ms"]
                        + lb["context_ms"]
                        + lb["rule_engine_ms"]
                        + lb["nlp_inference_ms"]
                        + lb["decision_engine_ms"]
                        + lb["gateway_ms"]
                    )
                    stages["audit_and_db_overhead"].append(max(0.0, lb["total_ms"] - measured_compute))
                    stages["http_serialize_overhead"].append(max(0.0, http_ms - lb["total_ms"]))

                # 3. Concurrent multi-call burst (n=48 across 8 calls)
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
                    for i in range(48)
                ]
                burst_resps = await asyncio.gather(*burst_tasks)
                burst_total_s = time.perf_counter() - burst_t0
                assert all(r.status_code == 200 for r in burst_resps)

                # 4. Read query latency (/analytics/summary + /audit)
                analytics_lats = []
                audit_lats = []
                for _ in range(20):
                    t_a = time.perf_counter()
                    ra = await client.get("/api/v1/analytics/summary")
                    assert ra.status_code == 200
                    analytics_lats.append((time.perf_counter() - t_a) * 1000.0)

                    t_u = time.perf_counter()
                    ru = await client.get("/api/v1/audit?limit=50")
                    assert ru.status_code == 200
                    audit_lats.append((time.perf_counter() - t_u) * 1000.0)

        rss_mb = round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 2)
        return {
            "environment": {
                "os": platform.platform(),
                "python": platform.python_version(),
                "cpu_count": os.cpu_count(),
                "ram_total_gb": round(psutil.virtual_memory().total / (1024**3), 2),
                "database": "SQLite WAL (local file)",
                "model_version": app.state.nlp_service.model_version,
                "torch_threads": os.getenv("SENTINEL_TORCH_THREADS", "default(min(2,cpu))"),
            },
            "startup": {
                "cold_warmup_total_ms": cold_warmup_ms,
                "warmup_first_inference_ms": warmup_inference_ms,
            },
            "customer_ingest_n40": _pct(cust_http),
            "sequential_agent_gateway_n80": {k: _pct(v) for k, v in stages.items()},
            "concurrent_burst_n48_8calls": {
                "total_wall_seconds": round(burst_total_s, 3),
                "throughput_events_per_sec": round(48.0 / burst_total_s, 2),
            },
            "queries_n20": {
                "analytics_summary": _pct(analytics_lats),
                "audit_list_50": _pct(audit_lats),
            },
            "process_rss_mb": rss_mb,
        }


if __name__ == "__main__":
    result = asyncio.run(run_benchmark())
    print(json.dumps(result, indent=2))
