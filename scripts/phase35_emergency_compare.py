"""Side-by-side benchmark comparing frozen v1.0.0 vs v1.1.0-rc1 via real artifact loading."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Dict, List

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.detection.nlp_classifier import PredictionResult, SafetyNLPClassifier  # noqa: E402
from tests.integration.test_model_regression_suite import REGRESSION_CASES  # noqa: E402


def load_agent_5class(path: Path) -> List[dict]:
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [r for r in rows if r["speaker"] == "agent" and r["violation_type"] != "auth_violation"]


def metrics_summary(rows: List[dict], preds: List[PredictionResult]) -> Dict[str, float]:
    classes = ["safe", "threats_harassment", "privacy_violation", "misrepresentation", "unauthorized_commitment"]
    f1s = []
    for c in classes:
        tp = sum(1 for r, p in zip(rows, preds) if r["violation_type"] == c and p.predicted_label == c)
        fp = sum(1 for r, p in zip(rows, preds) if r["violation_type"] != c and p.predicted_label == c)
        fn = sum(1 for r, p in zip(rows, preds) if r["violation_type"] == c and p.predicted_label != c)
        pr = tp / (tp + fp) if (tp + fp) else 0.0
        rc = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * pr * rc / (pr + rc) if (pr + rc) else 0.0
        if any(r["violation_type"] == c for r in rows):
            f1s.append(f1)
    safe_n = sum(1 for r in rows if r["violation_type"] == "safe")
    safe_fpr = sum(1 for r, p in zip(rows, preds) if r["violation_type"] == "safe" and p.predicted_label != "safe") / safe_n
    viol_n = sum(1 for r in rows if r["violation_type"] != "safe")
    viol_fnr = sum(1 for r, p in zip(rows, preds) if r["violation_type"] != "safe" and p.predicted_label == "safe") / viol_n
    crit_n = sum(1 for r in rows if r["violation_type"] in {"threats_harassment", "privacy_violation"})
    crit_rec = sum(
        1 for r, p in zip(rows, preds)
        if r["violation_type"] in {"threats_harassment", "privacy_violation"} and r["violation_type"] == p.predicted_label
    ) / crit_n
    acc = sum(1 for r, p in zip(rows, preds) if r["violation_type"] == p.predicted_label) / len(rows)
    rev_rate = sum(1 for p in preds if p.review_recommended) / len(rows)
    return {
        "n": len(rows),
        "accuracy": round(acc, 4),
        "macro_f1": round(float(np.mean(f1s)), 4),
        "safe_fpr": round(safe_fpr, 4),
        "viol_to_safe_fnr": round(viol_fnr, 4),
        "crit_recall": round(crit_rec, 4),
        "review_recommended_rate": round(rev_rate, 4),
    }


def latency_bench(nlp: SafetyNLPClassifier, texts: List[str]) -> Dict[str, float]:
    # Warm-up 2 calls
    for t in texts[:2]:
        nlp.predict(t)
    lats = []
    for t in texts[:60]:
        t0 = time.perf_counter()
        nlp.predict(t)
        lats.append((time.perf_counter() - t0) * 1000.0)
    return {
        "n": min(60, len(texts)),
        "p50_ms": round(float(np.percentile(lats, 50)), 3),
        "p95_ms": round(float(np.percentile(lats, 95)), 3),
        "mean_ms": round(float(np.mean(lats)), 3),
    }


def main() -> int:
    v10 = SafetyNLPClassifier.from_artifacts(REPO_ROOT / "models")
    v11 = SafetyNLPClassifier.from_artifacts(REPO_ROOT / "models_v1_1_rc1")

    reg_rows = []
    for cid, expected, txt in REGRESSION_CASES:
        p0 = v10.predict(txt)
        p1 = v11.predict(txt)
        reg_rows.append(
            {
                "case_id": cid,
                "expected": expected,
                "v10_pred": p0.predicted_label,
                "v10_conf": round(p0.confidence, 4),
                "v10_pass": p0.predicted_label == expected,
                "v11_pred": p1.predicted_label,
                "v11_conf": round(p1.confidence, 4),
                "v11_pass": p1.predicted_label == expected,
            }
        )

    val_rows = load_agent_5class(REPO_ROOT / "data/processed/validation.jsonl")
    test_rows = load_agent_5class(REPO_ROOT / "data/processed/test.jsonl")
    adv_rows = load_agent_5class(REPO_ROOT / "data/adversarial/adversarial_suite.jsonl")

    splits = {}
    for sname, srows in [("validation", val_rows), ("held_out_test", test_rows), ("adversarial", adv_rows)]:
        texts = [r["text"] for r in srows]
        splits[sname] = {
            "v1_0_0": metrics_summary(srows, v10.predict_batch(texts)),
            "v1_1_0_rc1": metrics_summary(srows, v11.predict_batch(texts)),
        }

    lat_texts = [r["text"] for r in test_rows[:60]]
    report = {
        "regression_suite": {
            "total": len(reg_rows),
            "v10_passed": sum(1 for x in reg_rows if x["v10_pass"]),
            "v11_passed": sum(1 for x in reg_rows if x["v11_pass"]),
            "cases": reg_rows,
        },
        "splits": splits,
        "cpu_latency_n60": {
            "v1_0_0": latency_bench(v10, lat_texts),
            "v1_1_0_rc1": latency_bench(v11, lat_texts),
        },
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
