"""Emergency Phase 3.5 Sprint — Validation-first threshold & clause-scope ablation."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.detection.nlp_classifier import SafetyNLPClassifier  # noqa: E402


def load_agent_5class(path: Path) -> list[dict]:
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [r for r in rows if r["speaker"] == "agent" and r["violation_type"] != "auth_violation"]


def eval_thresholds(rows: list[dict], preds: list, uc_th: float) -> dict:
    classes = [
        "safe",
        "threats_harassment",
        "privacy_violation",
        "misrepresentation",
        "unauthorized_commitment",
    ]
    ths = {
        "misrepresentation": 0.50,
        "privacy_violation": 0.50,
        "threats_harassment": 0.50,
        "unauthorized_commitment": uc_th,
    }
    pairs = []
    for r, p in zip(rows, preds):
        probs = p.probabilities
        vcands = [(c, probs[c]) for c in classes if c != "safe" and probs[c] >= ths[c]]
        if vcands:
            pred = max(vcands, key=lambda item: item[1] - ths[item[0]])[0]
        else:
            pred = max(probs.items(), key=lambda item: item[1])[0]
        pairs.append((r["violation_type"], pred))

    f1s = []
    uc_stats = {}
    for c in classes:
        tp = sum(1 for a, b in pairs if a == c and b == c)
        fp = sum(1 for a, b in pairs if a != c and b == c)
        fn = sum(1 for a, b in pairs if a == c and b != c)
        pr = tp / (tp + fp) if (tp + fp) else 0.0
        rc = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * pr * rc / (pr + rc) if (pr + rc) else 0.0
        f1s.append(f1)
        if c == "unauthorized_commitment":
            uc_stats = {
                "precision": round(pr, 4),
                "recall": round(rc, 4),
                "f1": round(f1, 4),
                "tp": tp,
                "fp": fp,
                "fn": fn,
            }
    safe_n = sum(1 for a, _ in pairs if a == "safe")
    safe_fpr = sum(1 for a, b in pairs if a == "safe" and b != "safe") / safe_n if safe_n else 0.0
    crit_n = sum(1 for a, _ in pairs if a in {"threats_harassment", "privacy_violation"})
    crit_rec = (
        sum(1 for a, b in pairs if a in {"threats_harassment", "privacy_violation"} and a == b) / crit_n
        if crit_n
        else 0.0
    )
    acc = sum(1 for a, b in pairs if a == b) / len(pairs)
    return {
        "uc_threshold": uc_th,
        "accuracy": round(acc, 4),
        "macro_f1": round(float(np.mean(f1s)), 4),
        "safe_fpr": round(safe_fpr, 4),
        "crit_recall": round(crit_rec, 4),
        "unauthorized_commitment": uc_stats,
    }


def main() -> int:
    nlp = SafetyNLPClassifier.from_artifacts(REPO_ROOT / "models")
    val_rows = load_agent_5class(REPO_ROOT / "data/processed/validation.jsonl")
    val_preds = nlp.predict_batch([r["text"] for r in val_rows])

    sweep = [eval_thresholds(val_rows, val_preds, th) for th in [0.28, 0.35, 0.40, 0.45, 0.50]]
    print(json.dumps({"val_n": len(val_rows), "threshold_sweep": sweep}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
