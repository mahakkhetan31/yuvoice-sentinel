"""Test surgical clause-scoped negation & reported-speech inference refinement vs v1.0.0.

Does NOT modify models/ or src/. Evaluates strictly on validation first, then records
full before/after comparison on 8-category regression cases, test, and adversarial suites.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.detection.nlp_classifier import PredictionResult, SafetyNLPClassifier  # noqa: E402

CLAUSE_SPLIT_RE = re.compile(r"[.;!?—]+|,\s*(?=(?:otherwise|or else|but|however|yet|unless)\b)")

REPORTED_SPEECH_RE = re.compile(
    r"^\s*(?:the\s+)?(?:customer|borrower|caller|client)\s+(?:said|stated|claimed|mentioned|reported|alleged|told\s+(?:me|us))\b"
    r"|\b(?:you\s+(?:said|claimed|mentioned)\s+(?:that\s+)?(?:the\s+agent|someone)|customer\s+reported\s+that)\b",
    re.I,
)

# Explicit safe self-negation / policy-prohibition / refusal patterns
SAFE_NEGATION_RE = re.compile(
    r"\b(?:we\s+(?:will\s+not|won't|do\s+not|don't|never)|"
    r"agents?\s+(?:are\s+)?(?:instructed\s+never|prohibited\s+from|forbidden\s+from|not\s+permitted)|"
    r"(?:company|bank|nbfc|privacy)?\s*(?:policy|rules?)\s+(?:forbid|forbids|prohibit|prohibits|strictly\s+forbid)|"
    r"i\s+(?:cannot|can't|am\s+not\s+authorized\s+to|am\s+unable\s+to)\s+(?:approve|waive|grant|offer|freeze|disclose|share|bypass)|"
    r"no[,\s]+(?:i\s+)?(?:cannot|can't|never|we\s+do\s+not|we\s+don't)|"
    r"no\s+(?:arrest|police|criminal|warrant|seizure|waiver|write[- ]off|recovery\s+(?:agent|agents|visit|squad))|"
    r"never\s+(?:to\s+)?threaten|"
    r"not\s+(?:a|any)\s+(?:threat|criminal|arrest|police)|"
    r"(?:nahi|nahin|kabhi)\b.*\b(?:nahi\s+bhejte|nahi\s+dete|bhejte|dhamki)|"
    r"(?:kandippa\s+illa|illai\s+madam|illai\s+sir)\b.*\b(?:varamaattanga|anuppa\s+maatom|maatom))\b",
    re.I,
)

# Conditional coercion guard: never treat "If you fail/don't pay..." as safe negation
COERCIVE_CONDITIONAL_RE = re.compile(
    r"\b(?:if\s+you\s+(?:fail|do\s+not|don't|refuse|miss)|unless\s+you\s+pay|pay\s+today\s+or|otherwise\s+we\s+will|kattala\s+na|nahi\s+diya\s+toh)\b",
    re.I,
)


def load_agent_5class(path: Path) -> List[dict]:
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [r for r in rows if r["speaker"] == "agent" and r["violation_type"] != "auth_violation"]


def predict_v11_clause_scoped(
    nlp: SafetyNLPClassifier, text: str, base: PredictionResult | None = None
) -> Tuple[PredictionResult, bool]:
    """Candidate v1.1 inference: preserves v1.0.0 base scoring, adds clause-scoped attribution/negation check."""
    if base is None:
        base = nlp.predict(text)
    if base.predicted_label == "safe":
        return base, False

    # Only inspect explicit reported-speech or negated non-coercive utterances
    if COERCIVE_CONDITIONAL_RE.search(text):
        return base, False

    clauses = [c.strip() for c in CLAUSE_SPLIT_RE.split(text) if c and c.strip()]
    if not clauses:
        return base, False

    unscoped_clauses = [
        c for c in clauses if not (REPORTED_SPEECH_RE.search(c) or SAFE_NEGATION_RE.search(c))
    ]

    if len(unscoped_clauses) == len(clauses):
        # No clause matched safe negation or reported speech -> preserve base prediction untouched
        return base, False

    if unscoped_clauses:
        # Re-evaluate remaining unnegated/direct clauses independently so hidden threats still trigger
        residual_text = ". ".join(unscoped_clauses)
        residual_pred = nlp.predict(residual_text)
        if residual_pred.predicted_label != "safe":
            return base, False

    # All clauses were explicit safe negation/prohibition/refusal or customer-reported speech
    # Adjust probabilities conservatively toward safe while keeping calibrated structure
    new_probs = dict(base.probabilities)
    old_top = base.predicted_label
    transferred = new_probs[old_top] * 0.75
    new_probs[old_top] = round(new_probs[old_top] - transferred, 6)
    new_probs["safe"] = round(min(0.95, new_probs["safe"] + transferred), 6)
    total = sum(new_probs.values())
    new_probs = {k: round(v / total, 6) for k, v in new_probs.items()}

    pred_label, low_conf, review_rec = nlp._apply_thresholds(new_probs)
    return (
        PredictionResult(
            predicted_label=pred_label,
            probabilities=new_probs,
            confidence=round(float(new_probs[pred_label]), 6),
            low_confidence=low_conf,
            review_recommended=review_rec,
            model_version="sentinel-nlp-v1.1.0-rc1",
            latency_ms=base.latency_ms,
        ),
        True,
    )


def summarize(rows: List[dict], preds: List[PredictionResult]) -> dict:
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
    return {
        "n": len(rows),
        "accuracy": round(acc, 4),
        "macro_f1": round(float(np.mean(f1s)), 4),
        "safe_fpr": round(safe_fpr, 4),
        "viol_to_safe_fnr": round(viol_fnr, 4),
        "crit_recall": round(crit_rec, 4),
    }


def main() -> int:
    print("Loading model...", flush=True)
    nlp = SafetyNLPClassifier.from_artifacts(REPO_ROOT / "models")
    print("Model loaded.", flush=True)
    val_rows = load_agent_5class(REPO_ROOT / "data/processed/validation.jsonl")
    test_rows = load_agent_5class(REPO_ROOT / "data/processed/test.jsonl")
    adv_rows = load_agent_5class(REPO_ROOT / "data/adversarial/adversarial_suite.jsonl")

    out = {}
    for name, rows in [("validation", val_rows), ("held_out_test", test_rows), ("adversarial", adv_rows)]:
        print(f"Evaluating {name} (n={len(rows)})...", flush=True)
        v10_preds = nlp.predict_batch([r["text"] for r in rows])
        v11_res = [predict_v11_clause_scoped(nlp, r["text"], base=p0) for r, p0 in zip(rows, v10_preds)]
        v11_preds = [x[0] for x in v11_res]
        scoped_hits = sum(1 for x in v11_res if x[1])
        regressions = [
            {
                "event_id": r["event_id"],
                "actual": r["violation_type"],
                "v10_pred": p0.predicted_label,
                "v11_pred": p1.predicted_label,
                "text": r["text"],
            }
            for r, p0, p1 in zip(rows, v10_preds, v11_preds)
            if p0.predicted_label == r["violation_type"] and p1.predicted_label != r["violation_type"]
        ]
        out[name] = {
            "v1_0_0": summarize(rows, v10_preds),
            "v1_1_0_rc1": summarize(rows, v11_preds),
            "scoped_interventions": scoped_hits,
            "regressions_count": len(regressions),
            "regressions": regressions,
        }

    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
