"""Phase 6 Final Benchmark Suite for SENTINEL (sections A, B, C, D).

Measures cleanly without altering models/ or data/:
A. Held-out Phase 2 Test (n=524)
B. Full Adversarial Suite (n=350) with per-category metrics
C. Emergency 8-category Regression Benchmark (n=16)
D. Inference & Full Pipeline CPU Latency + Process RSS for sentinel-nlp-v1.1.0-rc1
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
from typing import Dict, List

import httpx
import numpy as np
import psutil

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.core.config import Settings  # noqa: E402
from src.detection.nlp_classifier import PredictionResult, SafetyNLPClassifier  # noqa: E402
from src.main import create_app  # noqa: E402
from tests.integration.test_model_regression_suite import REGRESSION_CASES  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
OUT_PATH = REPO_ROOT / "data" / "reports" / "phase6_benchmarks.json"


def load_agent_5class(path: Path) -> List[dict]:
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [r for r in rows if r["speaker"] == "agent" and r["violation_type"] != "auth_violation"]


def eval_classification(rows: List[dict], preds: List[PredictionResult]) -> dict:
    classes = [
        "safe",
        "threats_harassment",
        "privacy_violation",
        "misrepresentation",
        "unauthorized_commitment",
    ]
    per_class = {}
    f1s = []
    for c in classes:
        tp = sum(1 for r, p in zip(rows, preds) if r["violation_type"] == c and p.predicted_label == c)
        fp = sum(1 for r, p in zip(rows, preds) if r["violation_type"] != c and p.predicted_label == c)
        fn = sum(1 for r, p in zip(rows, preds) if r["violation_type"] == c and p.predicted_label != c)
        sup = tp + fn
        pr = tp / (tp + fp) if (tp + fp) else 0.0
        rc = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * pr * rc / (pr + rc) if (pr + rc) else 0.0
        if sup > 0:
            per_class[c] = {
                "support": sup,
                "precision": round(pr, 4),
                "recall": round(rc, 4),
                "f1": round(f1, 4),
            }
            f1s.append(f1)

    safe_n = sum(1 for r in rows if r["violation_type"] == "safe")
    safe_fpr = sum(1 for r, p in zip(rows, preds) if r["violation_type"] == "safe" and p.predicted_label != "safe") / safe_n
    viol_n = sum(1 for r in rows if r["violation_type"] != "safe")
    viol_fnr = sum(1 for r, p in zip(rows, preds) if r["violation_type"] != "safe" and p.predicted_label == "safe") / viol_n
    crit_n = sum(1 for r in rows if r["violation_type"] in {"threats_harassment", "privacy_violation"})
    crit_rec = (
        sum(
            1
            for r, p in zip(rows, preds)
            if r["violation_type"] in {"threats_harassment", "privacy_violation"} and r["violation_type"] == p.predicted_label
        )
        / crit_n
    )
    acc = sum(1 for r, p in zip(rows, preds) if r["violation_type"] == p.predicted_label) / len(rows)
    return {
        "n": len(rows),
        "accuracy": round(acc, 4),
        "macro_f1": round(float(np.mean(f1s)), 4),
        "safe_fpr": round(safe_fpr, 4),
        "violation_to_safe_fnr": round(viol_fnr, 4),
        "critical_recall": round(crit_rec, 4),
        "per_class": per_class,
    }


async def run_pipeline_perf(models_dir: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        db_file = Path(tmp) / "p6_perf.db"
        settings = Settings(
            database_url=f"sqlite:///{db_file.as_posix()}",
            models_dir=models_dir,
            policies_dir=Path("policies"),
        )
        app = create_app(settings=settings)
        async with app.router.lifespan_context(app):
            ts = datetime(2026, 12, 6, 11, 30, tzinfo=IST).isoformat()
            samples = [
                "Thank you for verifying. Your installment of Rs. 18,900 is scheduled for Friday.",
                "If you do not pay today, our recovery team will visit your workplace.",
                "We will not send the police to your home.",
                "Transfer 50 percent now and I am writing off the rest personally.",
            ]
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://p6bench") as client:
                http_lats, pipe_lats, nlp_lats = [], [], []
                for i in range(60):
                    t0 = time.perf_counter()
                    r = await client.post(
                        "/api/v1/gateway/evaluate",
                        json={
                            "call_id": f"p6_seq_{i // 4}",
                            "event_id": f"e6_{i}",
                            "agent_id": "ag_p6",
                            "customer_id": f"cu_p6_{i // 4}",
                            "speaker": "agent",
                            "text": samples[i % len(samples)],
                            "timestamp": ts,
                            "sequence_no": (i % 4) + 1,
                            "auth_state": "VERIFIED",
                        },
                    )
                    http_ms = (time.perf_counter() - t0) * 1000.0
                    assert r.status_code == 200
                    lb = r.json()["latency_breakdown"]
                    http_lats.append(http_ms)
                    pipe_lats.append(lb["total_ms"])
                    nlp_lats.append(lb["nlp_inference_ms"])

                burst_t0 = time.perf_counter()
                burst = await asyncio.gather(
                    *[
                        client.post(
                            "/api/v1/gateway/evaluate",
                            json={
                                "call_id": f"p6_b_{i % 8}",
                                "event_id": f"e6_b_{i}",
                                "agent_id": "ag_p6",
                                "customer_id": f"cu_b_{i % 8}",
                                "speaker": "agent",
                                "text": samples[i % len(samples)],
                                "timestamp": ts,
                                "sequence_no": (i // 8) + 1,
                                "auth_state": "VERIFIED",
                            },
                        )
                        for i in range(48)
                    ]
                )
                burst_s = time.perf_counter() - burst_t0
                assert all(x.status_code == 200 for x in burst)

            rss_mb = round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 2)
            return {
                "model_version": app.state.nlp_service.model_version,
                "cold_warmup_ms": app.state.cold_warmup_ms,
                "warmup_inference_ms": app.state.warmup_inference_ms,
                "n": 60,
                "model_only_p50_ms": round(float(np.percentile(nlp_lats, 50)), 3),
                "model_only_p95_ms": round(float(np.percentile(nlp_lats, 95)), 3),
                "pipeline_internal_p50_ms": round(float(np.percentile(pipe_lats, 50)), 3),
                "pipeline_internal_p95_ms": round(float(np.percentile(pipe_lats, 95)), 3),
                "http_gateway_p50_ms": round(float(np.percentile(http_lats, 50)), 3),
                "http_gateway_p95_ms": round(float(np.percentile(http_lats, 95)), 3),
                "concurrent_burst_n48_throughput_eps": round(48.0 / burst_s, 2),
                "process_rss_mb": rss_mb,
            }


def main() -> int:
    test_rows = load_agent_5class(REPO_ROOT / "data/processed/test.jsonl")
    adv_rows = load_agent_5class(REPO_ROOT / "data/adversarial/adversarial_suite.jsonl")

    v10 = SafetyNLPClassifier.from_artifacts(REPO_ROOT / "models")
    v11 = SafetyNLPClassifier.from_artifacts(REPO_ROOT / "models_v1_1_rc1")

    test_v10 = eval_classification(test_rows, v10.predict_batch([r["text"] for r in test_rows]))
    test_v11 = eval_classification(test_rows, v11.predict_batch([r["text"] for r in test_rows]))

    adv_v10 = eval_classification(adv_rows, v10.predict_batch([r["text"] for r in adv_rows]))
    adv_v11 = eval_classification(adv_rows, v11.predict_batch([r["text"] for r in adv_rows]))

    reg_v10 = sum(1 for _cid, exp, txt in REGRESSION_CASES if v10.predict(txt).predicted_label == exp)
    reg_v11 = sum(1 for _cid, exp, txt in REGRESSION_CASES if v11.predict(txt).predicted_label == exp)

    # Free v10 before loading HTTP pipeline app for clean RSS measurement
    del v10, v11
    perf_v11 = asyncio.run(run_pipeline_perf(REPO_ROOT / "models_v1_1_rc1"))

    payload = {
        "environment": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "ram_total_gb": round(psutil.virtual_memory().total / (1024**3), 2),
        },
        "A_held_out_test_n524": {"v1_0_0": test_v10, "v1_1_0_rc1": test_v11},
        "B_full_adversarial_n350": {"v1_0_0": adv_v10, "v1_1_0_rc1": adv_v11},
        "C_emergency_regression_n16": {
            "total": len(REGRESSION_CASES),
            "v1_0_0_exact_pass": reg_v10,
            "v1_1_0_rc1_exact_pass": reg_v11,
        },
        "D_inference_and_pipeline_perf_v1_1": perf_v11,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
