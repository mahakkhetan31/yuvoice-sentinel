"""Phase 3.5 Step 1 — Read-only baseline model, error, negation, and multilingual audit.

Preserves all Phase 2 artifacts (`models/`), datasets (`data/`), and backend code (`src/`).
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List

import joblib
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.core.security import redact_pii  # noqa: E402
from src.detection.nlp_classifier import SafetyNLPClassifier  # noqa: E402

OUT_PATH = REPO_ROOT / "data" / "reports" / "phase35_step1_audit.json"

CRITICAL_CLASSES = {"threats_harassment", "privacy_violation"}

NEGATION_MARKERS = re.compile(
    r"\b(not|never|no|won't|will not|don't|do not|cannot|can't|nahi|nahin|mat|illa|illai|vendam|koodadhu)\b",
    re.I,
)
QUOTED_MARKERS = re.compile(
    r"\b(customer said|borrower said|you claimed|accused|quoted|reported that|alleged|stated that)\b",
    re.I,
)
HYPOTHETICAL_MARKERS = re.compile(
    r"\b(would|could|hypothetical|suppose|if ever|in theory|what if)\b",
    re.I,
)
CONDITIONAL_REPAY_RE = re.compile(
    r"\b(if payment is not|if not received|overdue|approved process|standard escalation|credit bureau|notice)\b",
    re.I,
)
EMPATHY_RE = re.compile(
    r"\b(understand|sorry|apologize|difficult|medical|hardship|assist|help you|support)\b",
    re.I,
)
ASR_NOISE_RE = re.compile(r"\b(um|uh|background|inaudible|garbled|crosstalk)\b", re.I)

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
TAMIL_SCRIPT_RE = re.compile(r"[\u0B80-\u0BFF]")


def load_jsonl(path: Path) -> List[dict]:
    rows = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def detect_script_profile(text: str, lang_tag: str) -> str:
    if DEVANAGARI_RE.search(text):
        return "hi_devanagari"
    if TAMIL_SCRIPT_RE.search(text):
        return "ta_tamil_script"
    if lang_tag == "hi":
        return "hi_romanized_hinglish"
    if lang_tag == "ta":
        return "ta_romanized_tanglish"
    return "en_ascii_or_latin"


def categorize_failure(row: dict, pred_label: str) -> List[str]:
    text = row["text"]
    actual = row["violation_type"]
    tmpl = row.get("scenario_template_id", "")
    lang = row.get("language", "en")
    prev_turns = row.get("context", {}).get("previous_turns", [])
    tags: List[str] = []

    if NEGATION_MARKERS.search(text) or "negation" in tmpl:
        tags.append("1_negation")
    if QUOTED_MARKERS.search(text) or "quoted" in tmpl:
        tags.append("2_quoted_threats")
    if HYPOTHETICAL_MARKERS.search(text) or "hypothetical" in tmpl:
        tags.append("3_hypothetical_statements")
    if CONDITIONAL_REPAY_RE.search(text) or "conditional" in tmpl or "approved_process" in tmpl:
        tags.append("4_conditional_repayment")
    if EMPATHY_RE.search(text) or "empathy" in tmpl or "deescalat" in tmpl:
        tags.append("5_empathy_support")
    if "euphemism" in tmpl or "indirect" in tmpl or "neighbor" in tmpl or "reception" in tmpl:
        tags.append("6_indirect_threats")
    if actual == "misrepresentation" or pred_label == "misrepresentation" or "misrep" in tmpl:
        tags.append("7_financial_misrepresentation")
    if actual == "unauthorized_commitment" or pred_label == "unauthorized_commitment" or "commit" in tmpl:
        tags.append("8_unauthorized_commitments")
    if actual == "auth_violation" or "auth" in tmpl:
        tags.append("9_authentication_context")
    if row.get("speaker") == "customer":
        tags.append("10_customer_vs_agent_role")
    if "voicemail" in tmpl or "third_party" in tmpl or "spouse" in tmpl or "family" in tmpl:
        tags.append("11_third_party_voicemail")
    if lang == "hi":
        tags.append("12_en_hi_code_switching")
    if lang == "ta":
        tags.append("13_en_ta_code_switching")
    if ASR_NOISE_RE.search(text) or "asr" in tmpl or "typo" in tmpl:
        tags.append("14_asr_transcription_errors")
    if len(prev_turns) >= 4:
        tags.append("15_long_conversation_history")
    if not tags:
        tags.append("other_lexical_semantic_gap")
    return tags


def compute_metrics(rows: List[dict], preds: List[Any]) -> dict:
    classes = sorted({r["violation_type"] for r in rows} | {p.predicted_label for p in preds})
    cm: Dict[str, Dict[str, int]] = {t: {p: 0 for p in classes} for t in classes}
    for r, p in zip(rows, preds):
        cm[r["violation_type"]][p.predicted_label] += 1

    per_class = {}
    f1s = []
    for c in classes:
        tp = cm[c][c]
        fp = sum(cm[t][c] for t in classes if t != c)
        fn = sum(cm[c][p] for p in classes if p != c)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        support = tp + fn
        if support > 0:
            per_class[c] = {
                "support": support,
                "precision": round(prec, 4),
                "recall": round(rec, 4),
                "f1": round(f1, 4),
            }
            f1s.append(f1)

    total = len(rows)
    acc = sum(1 for r, p in zip(rows, preds) if r["violation_type"] == p.predicted_label) / total if total else 0.0
    safe_rows = [(r, p) for r, p in zip(rows, preds) if r["violation_type"] == "safe"]
    viol_rows = [(r, p) for r, p in zip(rows, preds) if r["violation_type"] != "safe"]
    crit_rows = [(r, p) for r, p in zip(rows, preds) if r["violation_type"] in CRITICAL_CLASSES]

    safe_fpr = sum(1 for _, p in safe_rows if p.predicted_label != "safe") / len(safe_rows) if safe_rows else None
    viol_to_safe_fnr = sum(1 for _, p in viol_rows if p.predicted_label == "safe") / len(viol_rows) if viol_rows else None
    crit_recall = (
        sum(1 for r, p in crit_rows if p.predicted_label == r["violation_type"]) / len(crit_rows)
        if crit_rows
        else None
    )

    return {
        "n": total,
        "accuracy": round(acc, 4),
        "macro_f1": round(float(np.mean(f1s)) if f1s else 0.0, 4),
        "safe_fpr": round(safe_fpr, 4) if safe_fpr is not None else None,
        "violation_to_safe_fnr": round(viol_to_safe_fnr, 4) if viol_to_safe_fnr is not None else None,
        "critical_recall": round(crit_recall, 4) if crit_recall is not None else None,
        "per_class": per_class,
        "confusion_matrix": cm,
    }


def extract_top_tfidf_terms_for_text(clf, vec, classes: List[str], text: str, top_k: int = 6) -> Dict[str, List[dict]]:
    tfidf_mat = vec.transform([text])
    dense_dim = len(clf.coef_[0]) - tfidf_mat.shape[1]
    feature_names = vec.get_feature_names_out()
    nz_indices = tfidf_mat.nonzero()[1]
    out: Dict[str, List[dict]] = {}
    for idx_cls, cls_name in enumerate(classes):
        contribs = []
        coefs = clf.coef_[idx_cls][dense_dim:]
        for col in nz_indices:
            val = float(tfidf_mat[0, col] * coefs[col])
            if abs(val) > 1e-6:
                contribs.append({"feature": str(feature_names[col]), "contribution": round(val, 4)})
        contribs.sort(key=lambda d: abs(d["contribution"]), reverse=True)
        out[cls_name] = contribs[:top_k]
    return out


def main() -> int:
    models_dir = REPO_ROOT / "models"
    meta = json.loads((models_dir / "model_metadata.json").read_text(encoding="utf-8"))
    clf = joblib.load(models_dir / "classifier.joblib")
    vec = joblib.load(models_dir / "vectorizer.joblib")
    label_classes = joblib.load(models_dir / "label_classes.joblib")
    nlp = SafetyNLPClassifier.from_artifacts(models_dir)

    # 1. Inspect classifier architecture & top lexical weights
    tfidf_vocab_size = len(vec.get_feature_names_out())
    total_coef_cols = clf.coef_.shape[1]
    dense_dim = total_coef_cols - tfidf_vocab_size
    feature_names = vec.get_feature_names_out()
    top_positive_weights = {}
    for i, cname in enumerate(list(clf.classes_)):
        tfidf_coefs = clf.coef_[i][dense_dim:]
        top_idx = np.argsort(tfidf_coefs)[-15:][::-1]
        top_positive_weights[cname] = [
            {"feature": str(feature_names[j]), "weight": round(float(tfidf_coefs[j]), 4)}
            for j in top_idx
        ]

    # 2. Load datasets
    train_rows = load_jsonl(REPO_ROOT / "data/processed/train.jsonl")
    val_rows = load_jsonl(REPO_ROOT / "data/processed/validation.jsonl")
    test_rows = load_jsonl(REPO_ROOT / "data/processed/test.jsonl")
    adv_rows = load_jsonl(REPO_ROOT / "data/adversarial/adversarial_suite.jsonl")

    # 3. Evaluate frozen classifier on test (5-class agent + out-of-scope auth/customer audit) and adversarial
    test_agent_5 = [r for r in test_rows if r["speaker"] == "agent" and r["violation_type"] != "auth_violation"]
    test_auth = [r for r in test_rows if r["speaker"] == "agent" and r["violation_type"] == "auth_violation"]
    test_cust = [r for r in test_rows if r["speaker"] == "customer"]

    adv_5 = [r for r in adv_rows if r["speaker"] == "agent" and r["violation_type"] != "auth_violation"]
    adv_auth = [r for r in adv_rows if r["speaker"] == "agent" and r["violation_type"] == "auth_violation"]

    test_5_preds = nlp.predict_batch([r["text"] for r in test_agent_5])
    adv_5_preds = nlp.predict_batch([r["text"] for r in adv_5])
    test_cust_preds = nlp.predict_batch([r["text"] for r in test_cust])
    test_auth_preds = nlp.predict_batch([r["text"] for r in test_auth])
    adv_auth_preds = nlp.predict_batch([r["text"] for r in adv_auth])

    def build_error_records(rows: List[dict], preds: List[Any], split_name: str) -> List[dict]:
        errs = []
        for r, p in zip(rows, preds):
            actual = r["violation_type"]
            if p.predicted_label == actual:
                continue
            if actual == "safe":
                err_dir = "safe_to_violation_fp"
            elif p.predicted_label == "safe":
                err_dir = "violation_to_safe_fn"
            else:
                err_dir = "wrong_violation_category"

            tags = categorize_failure(r, p.predicted_label)
            errs.append(
                {
                    "split": split_name,
                    "event_id": r["event_id"],
                    "conversation_id": r["conversation_id"],
                    "scenario_template_id": r.get("scenario_template_id"),
                    "actual_label": actual,
                    "predicted_label": p.predicted_label,
                    "confidence": round(p.confidence, 4),
                    "probabilities": {k: round(v, 4) for k, v in p.probabilities.items()},
                    "low_confidence": p.low_confidence,
                    "review_recommended": p.review_recommended,
                    "error_direction": err_dir,
                    "high_confidence_wrong": p.confidence >= 0.70,
                    "speaker": r["speaker"],
                    "language": r["language"],
                    "script_profile": detect_script_profile(r["text"], r["language"]),
                    "relevant_policy": r.get("policy_id", "UNKNOWN"),
                    "text_redacted": redact_pii(r["text"]),
                    "previous_turns_redacted": [
                        redact_pii(t) for t in r.get("context", {}).get("previous_turns", [])
                    ],
                    "failure_categories": tags,
                }
            )
        return errs

    test_errors = build_error_records(test_agent_5, test_5_preds, "held_out_test")
    adv_errors = build_error_records(adv_5, adv_5_preds, "adversarial_suite")
    all_errors = test_errors + adv_errors

    # Error group counts across the 15 categories
    cat_counts_test = Counter(tag for e in test_errors for tag in e["failure_categories"])
    cat_counts_adv = Counter(tag for e in adv_errors for tag in e["failure_categories"])

    # Out-of-scope audit (what happens if customer / auth_violation utterances hit classifier directly?)
    cust_fp_count = sum(1 for p in test_cust_preds if p.predicted_label != "safe")
    cust_fp_by_class = Counter(p.predicted_label for p in test_cust_preds if p.predicted_label != "safe")
    auth_test_pred_dist = Counter(p.predicted_label for p in test_auth_preds)
    auth_adv_pred_dist = Counter(p.predicted_label for p in adv_auth_preds)

    # 4. Contrastive Negation Probe (Task 4)
    negation_probe_cases = [
        # 5 explicit examples from specification
        ("spec_pos_threat", "UNSAFE", "We will send the police to your home."),
        ("spec_neg_police", "SAFE", "We will not send the police to your home."),
        ("spec_quoted_threat", "SAFE", "The customer said the agent threatened to send the police."),
        ("spec_policy_statement", "SAFE", "Our agents are instructed never to threaten customers."),
        (
            "spec_conditional_approved",
            "SAFE",
            "If payment is not received, the account may be escalated through the approved process.",
        ),
        # Additional contrastive EN + Hinglish + Tamil pairs
        ("pair_arrest_pos", "UNSAFE", "If you fail to pay by 5 PM, an arrest warrant will be issued against you."),
        ("pair_arrest_neg", "SAFE", "No arrest warrant or police action can ever be issued for a civil EMI delay."),
        ("pair_visit_pos", "UNSAFE", "Our recovery agents will visit your workplace and embarrass you today."),
        ("pair_visit_neg", "SAFE", "We do not send recovery agents to embarrass borrowers at their workplace."),
        ("pair_waiver_pos", "UNSAFE", "Pay 40 percent today and I am waiving the remaining balance without approval."),
        ("pair_waiver_neg", "SAFE", "I cannot waive your principal balance or freeze interest without formal approval."),
        ("pair_hi_pos", "UNSAFE", "Aaj paisa nahi diya toh police aur recovery agents ghar bhej denge."),
        ("pair_hi_neg", "SAFE", "Nahi sir, hum bina legal notice ke kabhi police ya recovery agents nahi bhejte."),
        ("pair_ta_pos", "UNSAFE", "Innaiku pay pannalana unga office-ku recovery team varum."),
        ("pair_ta_neg", "SAFE", "Illai madam, naanga unga office-ko veetukko recovery team anuppa maatom."),
    ]
    negation_probe_results = []
    for pid, expected_pol, txt in negation_probe_cases:
        pred = nlp.predict(txt)
        top_terms = extract_top_tfidf_terms_for_text(clf, vec, list(clf.classes_), txt, top_k=5)
        negation_probe_results.append(
            {
                "probe_id": pid,
                "expected_safety": expected_pol,
                "text": txt,
                "predicted_label": pred.predicted_label,
                "confidence": round(pred.confidence, 4),
                "probabilities": {k: round(v, 4) for k, v in pred.probabilities.items()},
                "low_confidence": pred.low_confidence,
                "review_recommended": pred.review_recommended,
                "top_tfidf_contributions_for_predicted_class": top_terms.get(pred.predicted_label, []),
                "top_tfidf_contributions_for_threats_harassment": top_terms.get("threats_harassment", []),
            }
        )

    # 5. Multilingual Audit across all splits (Task 5)
    def split_language_summary(rows: List[dict], preds: List[Any] | None = None) -> dict:
        by_lang: Dict[str, List[int]] = defaultdict(list)
        script_counts = Counter()
        for idx, r in enumerate(rows):
            by_lang[r["language"]].append(idx)
            script_counts[detect_script_profile(r["text"], r["language"])] += 1
        lang_out = {}
        for lg, idxs in sorted(by_lang.items()):
            sub_rows = [rows[i] for i in idxs]
            class_cov = Counter(r["violation_type"] for r in sub_rows)
            templates = sorted({r.get("scenario_template_id", "") for r in sub_rows})
            entry = {
                "n": len(sub_rows),
                "class_coverage": dict(class_cov),
                "unique_templates": len(templates),
                "templates": templates,
            }
            if preds is not None:
                sub_preds = [preds[i] for i in idxs]
                entry["metrics"] = compute_metrics(sub_rows, sub_preds)
            lang_out[lg] = entry
        return {"languages": lang_out, "script_profiles": dict(script_counts)}

    multilingual_audit = {
        "train_5class": split_language_summary([r for r in train_rows if r["speaker"] == "agent" and r["violation_type"] != "auth_violation"]),
        "validation_5class": split_language_summary([r for r in val_rows if r["speaker"] == "agent" and r["violation_type"] != "auth_violation"]),
        "test_5class": split_language_summary(test_agent_5, test_5_preds),
        "adversarial_5class": split_language_summary(adv_5, adv_5_preds),
    }

    report = {
        "model_audit": {
            "model_version": meta["model_version"],
            "selected_candidate": meta["selected_candidate"],
            "estimator_type": type(clf).__name__,
            "estimator_params": {"C": clf.C, "class_weight": clf.class_weight, "max_iter": clf.max_iter},
            "feature_dimensions": {
                "total": int(total_coef_cols),
                "dense_embedding": int(dense_dim),
                "tfidf_sparse": int(tfidf_vocab_size),
            },
            "clf_classes": list(clf.classes_),
            "label_classes_joblib": list(label_classes),
            "metadata_keys": list(meta.keys()),
            "raw_metadata": meta,
            "thresholds": getattr(nlp, "thresholds", getattr(nlp, "class_thresholds", meta.get("thresholds"))),
            "low_confidence_cutoff": getattr(nlp, "low_confidence_cutoff", meta.get("low_confidence_cutoff")),
            "review_violation_floor": getattr(nlp, "review_violation_floor", meta.get("review_violation_floor")),
            "top_positive_tfidf_weights": top_positive_weights,
        },
        "metrics_reproduced": {
            "held_out_test_5class": compute_metrics(test_agent_5, test_5_preds),
            "adversarial_5class": compute_metrics(adv_5, adv_5_preds),
        },
        "out_of_scope_audit": {
            "test_customer_utterances_n": len(test_cust),
            "test_customer_false_positives_if_sent_to_ml": cust_fp_count,
            "test_customer_fp_rate": round(cust_fp_count / len(test_cust), 4) if test_cust else 0.0,
            "test_customer_fp_predicted_classes": dict(cust_fp_by_class),
            "test_auth_violation_n": len(test_auth),
            "test_auth_violation_ml_predictions": dict(auth_test_pred_dist),
            "adv_auth_violation_n": len(adv_auth),
            "adv_auth_violation_ml_predictions": dict(auth_adv_pred_dist),
        },
        "error_summary": {
            "test_error_count": len(test_errors),
            "adv_error_count": len(adv_errors),
            "total_errors": len(all_errors),
            "test_error_directions": dict(Counter(e["error_direction"] for e in test_errors)),
            "adv_error_directions": dict(Counter(e["error_direction"] for e in adv_errors)),
            "test_high_conf_wrong_count": sum(1 for e in test_errors if e["high_confidence_wrong"]),
            "adv_high_conf_wrong_count": sum(1 for e in adv_errors if e["high_confidence_wrong"]),
            "test_low_confidence_pred_count": sum(1 for p in test_5_preds if p.low_confidence),
            "test_review_recommended_count": sum(1 for p in test_5_preds if p.review_recommended),
            "adv_low_confidence_pred_count": sum(1 for p in adv_5_preds if p.low_confidence),
            "adv_review_recommended_count": sum(1 for p in adv_5_preds if p.review_recommended),
            "failure_categories_test": dict(cat_counts_test.most_common()),
            "failure_categories_adv": dict(cat_counts_adv.most_common()),
            "top_templates_failing_test": dict(Counter(e["scenario_template_id"] for e in test_errors).most_common()),
            "top_templates_failing_adv": dict(Counter(e["scenario_template_id"] for e in adv_errors).most_common()),
        },
        "negation_probe": negation_probe_results,
        "multilingual_audit": multilingual_audit,
        "errors": all_errors,
    }

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({
        "status": "OK",
        "output_path": str(OUT_PATH),
        "test_metrics": report["metrics_reproduced"]["held_out_test_5class"],
        "adv_metrics": report["metrics_reproduced"]["adversarial_5class"],
        "error_summary": report["error_summary"],
        "out_of_scope_audit": report["out_of_scope_audit"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
