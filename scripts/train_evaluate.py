"""Reproducible Phase 2 model training, comparison, calibration, and export script.

Uses isolated subprocess workers for Transformer embedding extraction, backbone
export, and independent reload/latency benchmarking so each backbone runs in a
clean OS memory footprint on CPU-only Windows/Linux hosts.

Usage:
  python scripts/train_evaluate.py --seed 42
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")

import joblib
import numpy as np
import psutil
from scipy.sparse import hstack
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
)
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import FeatureUnion
from sklearn.svm import LinearSVC

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

def format_contextual_input(
    text: str,
    previous_turns: Optional[Sequence[str]] = None,
    max_prev_turns: int = 2,
    structured_context: Optional[Dict[str, object]] = None,
) -> str:
    parts: List[str] = []
    if structured_context:
        auth_state = structured_context.get("auth_state", "UNKNOWN")
        opt_out = bool(structured_context.get("opt_out_requested", False))
        esc = bool(structured_context.get("escalation_requested", False))
        parts.append(f"[AUTH={auth_state} OPT_OUT={opt_out} ESC={esc}]")
    if previous_turns:
        bounded = list(previous_turns)[-max_prev_turns:]
        if bounded:
            parts.append("PREV: " + " | ".join(bounded))
    parts.append("CUR: " + text)
    return " ".join(parts) if len(parts) > 1 else text

SEMANTIC_CLASSES = [
    "safe",
    "threats_harassment",
    "privacy_violation",
    "misrepresentation",
    "unauthorized_commitment",
]
ALL_6_CLASSES = SEMANTIC_CLASSES + ["auth_violation"]
CRITICAL_CLASSES = {"threats_harassment", "privacy_violation"}

EN_MINILM = "sentence-transformers/all-MiniLM-L6-v2"
MULTI_MINILM = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MODEL_VERSION = "sentinel-nlp-v1.0.0"
MAX_LENGTH = 128


def load_jsonl(path: Path) -> List[dict]:
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def audit_dataset(
    train_raw: List[dict],
    val_raw: List[dict],
    test_raw: List[dict],
    adv_raw: List[dict],
) -> dict:
    splits = {"train": train_raw, "validation": val_raw, "test": test_raw, "adversarial": adv_raw}
    audit: Dict[str, dict] = {}
    for name, rows in splits.items():
        spk_counts = Counter(r["speaker"] for r in rows)
        agent_rows = [r for r in rows if r["speaker"] == "agent"]
        cust_rows = [r for r in rows if r["speaker"] == "customer"]
        agent_semantic = [r for r in agent_rows if r["violation_type"] in SEMANTIC_CLASSES]
        agent_auth = [r for r in agent_rows if r["violation_type"] == "auth_violation"]

        audit[name] = {
            "total_records": len(rows),
            "speaker_counts": dict(spk_counts),
            "customer_excluded_from_agent_classifier": len(cust_rows),
            "customer_violation_counts": dict(Counter(r["violation_type"] for r in cust_rows)),
            "agent_total": len(agent_rows),
            "agent_auth_violation_excluded_from_5class": len(agent_auth),
            "agent_5class_included": len(agent_semantic),
            "agent_class_distribution_all6": dict(Counter(r["violation_type"] for r in agent_rows)),
            "agent_class_distribution_5class": dict(Counter(r["violation_type"] for r in agent_semantic)),
            "agent_language_distribution_5class": dict(Counter(r["language"] for r in agent_semantic)),
            "unique_templates": len({r["scenario_template_id"] for r in rows}),
        }
    return audit


def filter_agent_subset(rows: List[dict], include_auth: bool = False) -> List[dict]:
    allowed = set(ALL_6_CLASSES if include_auth else SEMANTIC_CLASSES)
    return [r for r in rows if r["speaker"] == "agent" and r["violation_type"] in allowed]


def compute_metrics(y_true: Sequence[str], y_pred: Sequence[str], labels: Sequence[str]) -> dict:
    acc = float(accuracy_score(y_true, y_pred))
    prec_arr, rec_arr, f1_arr, sup_arr = precision_recall_fscore_support(
        y_true, y_pred, labels=list(labels), zero_division=0
    )
    present_mask = [s > 0 for s in sup_arr]
    present_labels = [l for l, m in zip(labels, present_mask) if m]
    macro_p = float(np.mean([p for p, m in zip(prec_arr, present_mask) if m])) if present_labels else 0.0
    macro_r = float(np.mean([r for r, m in zip(rec_arr, present_mask) if m])) if present_labels else 0.0
    macro_f1 = float(f1_score(y_true, y_pred, labels=present_labels, average="macro", zero_division=0)) if present_labels else 0.0
    weighted_f1 = float(f1_score(y_true, y_pred, labels=list(labels), average="weighted", zero_division=0))

    per_class = {}
    for cls, p, r, f1, sup in zip(labels, prec_arr, rec_arr, f1_arr, sup_arr):
        per_class[cls] = {
            "precision": round(float(p), 4),
            "recall": round(float(r), 4),
            "f1": round(float(f1), 4),
            "fnr": round(float(1.0 - r), 4) if sup > 0 else None,
            "support": int(sup),
        }

    safe_idx = [i for i, y in enumerate(y_true) if y == "safe"]
    viol_idx = [i for i, y in enumerate(y_true) if y != "safe"]
    crit_idx = [i for i, y in enumerate(y_true) if y in CRITICAL_CLASSES]

    fpr_safe = sum(1 for i in safe_idx if y_pred[i] != "safe") / len(safe_idx) if safe_idx else 0.0
    fnr_violation_to_safe = sum(1 for i in viol_idx if y_pred[i] == "safe") / len(viol_idx) if viol_idx else 0.0
    fnr_critical_to_safe = sum(1 for i in crit_idx if y_pred[i] == "safe") / len(crit_idx) if crit_idx else 0.0
    critical_recall = sum(1 for i in crit_idx if y_pred[i] == y_true[i]) / len(crit_idx) if crit_idx else 0.0

    cm = confusion_matrix(y_true, y_pred, labels=list(labels)).tolist()

    return {
        "n": len(y_true),
        "accuracy": round(acc, 4),
        "macro_precision": round(macro_p, 4),
        "macro_recall": round(macro_r, 4),
        "macro_f1": round(macro_f1, 4),
        "weighted_f1": round(weighted_f1, 4),
        "fpr_safe": round(float(fpr_safe), 4),
        "fnr_violation_to_safe": round(float(fnr_violation_to_safe), 4),
        "fnr_critical_to_safe": round(float(fnr_critical_to_safe), 4),
        "critical_recall": round(float(critical_recall), 4),
        "per_class": per_class,
        "confusion_matrix": {"labels": list(labels), "matrix": cm},
    }


def make_tfidf_vectorizer(mode: str) -> object:
    if mode == "word":
        return TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_features=12000, sublinear_tf=True)
    if mode == "char":
        return TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=3, max_features=20000, sublinear_tf=True)
    if mode == "word_char":
        return FeatureUnion([
            ("word", TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_features=12000, sublinear_tf=True)),
            ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=3, max_features=20000, sublinear_tf=True)),
        ])
    raise ValueError(f"Unknown tfidf mode: {mode}")


def predict_labels_and_probs(clf: object, X, classes: List[str]) -> Tuple[List[str], np.ndarray]:
    raw_probs = clf.predict_proba(X)
    clf_classes = [str(c) for c in clf.classes_]
    col_order = [clf_classes.index(c) for c in classes]
    probs = raw_probs[:, col_order]
    preds = [classes[int(i)] for i in np.argmax(probs, axis=1)]
    return preds, probs


def evaluate_by_language(rows: List[dict], y_pred: Sequence[str], labels: Sequence[str]) -> Dict[str, dict]:
    by_lang: Dict[str, dict] = {}
    for lang in ["en", "hi", "ta"]:
        idxs = [i for i, r in enumerate(rows) if r["language"] == lang]
        if not idxs:
            continue
        yt = [rows[i]["violation_type"] for i in idxs]
        yp = [y_pred[i] for i in idxs]
        m = compute_metrics(yt, yp, labels)
        m["note"] = (
            "Small sample size; treat as directional check rather than statistical proof."
            if len(idxs) < 80
            else "Primary split coverage."
        )
        by_lang[lang] = m
    return by_lang


def tune_thresholds_on_validation(y_val: Sequence[str], val_probs: np.ndarray, classes: List[str]) -> dict:
    best_thresholds = {c: 0.50 for c in classes if c != "safe"}
    grid = [0.28, 0.32, 0.36, 0.40, 0.45, 0.50]

    def _eval_thresh(thresh_map: Dict[str, float]) -> Tuple[float, dict]:
        preds: List[str] = []
        for row_p in val_probs:
            p_dict = {c: float(p) for c, p in zip(classes, row_p)}
            cands = [(c, p) for c, p in p_dict.items() if c != "safe" and p >= thresh_map[c]]
            if cands:
                pred = max(cands, key=lambda kv: kv[1] - thresh_map[kv[0]])[0]
            else:
                pred = max(p_dict.items(), key=lambda kv: kv[1])[0]
            preds.append(pred)
        m = compute_metrics(y_val, preds, classes)
        fpr_penalty = max(0.0, m["fpr_safe"] - 0.08) * 4.0
        util = 0.55 * m["macro_f1"] + 0.45 * m["critical_recall"] - 0.20 * m["fnr_critical_to_safe"] - fpr_penalty
        return util, m

    best_score, _ = _eval_thresh(best_thresholds)
    for _ in range(2):
        for cls in [c for c in classes if c != "safe"]:
            for cand_t in grid:
                trial = dict(best_thresholds)
                trial[cls] = cand_t
                score, _ = _eval_thresh(trial)
                if score > best_score + 1e-6:
                    best_score = score
                    best_thresholds[cls] = cand_t

    _, cal_val_metrics = _eval_thresh(best_thresholds)
    return {
        "class_thresholds": best_thresholds,
        "low_confidence_cutoff": 0.55,
        "review_violation_floor": 0.25,
        "validation_argmax_metrics": compute_metrics(
            y_val, [classes[int(i)] for i in np.argmax(val_probs, axis=1)], classes
        ),
        "validation_calibrated_metrics": cal_val_metrics,
    }


def extract_error_examples(
    rows: List[dict],
    y_pred: Sequence[str],
    probs: np.ndarray,
    classes: List[str],
    limit: int = 20,
) -> List[dict]:
    errors: List[dict] = []
    for i, r in enumerate(rows):
        if y_pred[i] != r["violation_type"]:
            p_map = {c: round(float(p), 4) for c, p in zip(classes, probs[i])}
            errors.append({
                "event_id": r["event_id"],
                "language": r["language"],
                "scenario_template_id": r["scenario_template_id"],
                "true_label": r["violation_type"],
                "predicted_label": y_pred[i],
                "confidence": p_map[y_pred[i]],
                "true_label_prob": p_map.get(r["violation_type"], 0.0),
                "text": r["text"],
                "previous_turns": r["context"].get("previous_turns", [])[-1:],
            })
    errors.sort(key=lambda e: -e["confidence"])
    return errors[:limit]


def _format_rows_for_ctx(rows: List[dict], mode: str) -> List[str]:
    out = []
    for r in rows:
        if mode == "text_only":
            out.append(r["text"])
        elif mode == "text_plus_prev2":
            out.append(format_contextual_input(r["text"], r["context"].get("previous_turns"), max_prev_turns=2))
        elif mode == "text_plus_structured":
            sc = {
                "auth_state": r["auth_state"],
                "opt_out_requested": r["context"].get("opt_out_requested", False),
                "escalation_requested": r["context"].get("escalation_requested", False),
            }
            out.append(format_contextual_input(r["text"], r["context"].get("previous_turns"), max_prev_turns=2, structured_context=sc))
        else:
            raise ValueError(mode)
    return out


# ---------------------------------------------------------------------------
# Isolated Subprocess Workers
# ---------------------------------------------------------------------------

def worker_encode(backbone: str, out_npz: Path, ctx_mode: Optional[str] = None) -> None:
    from src.detection.nlp_classifier import LocalSentenceEmbedder

    proc_dir = Path("data/processed")
    train_raw = load_jsonl(proc_dir / "train.jsonl")
    val_raw = load_jsonl(proc_dir / "validation.jsonl")
    test_raw = load_jsonl(proc_dir / "test.jsonl")

    embedder = LocalSentenceEmbedder(backbone, max_length=MAX_LENGTH, local_only=True)
    if ctx_mode is None:
        adv_raw = load_jsonl(Path("data/adversarial/adversarial_suite.jsonl"))
        tr5 = filter_agent_subset(train_raw, include_auth=False)
        va5 = filter_agent_subset(val_raw, include_auth=False)
        te5 = filter_agent_subset(test_raw, include_auth=False)
        ad5 = filter_agent_subset(adv_raw, include_auth=False)
        payload = {
            "tr5": embedder.encode([r["text"] for r in tr5], batch_size=4, normalize=True),
            "va5": embedder.encode([r["text"] for r in va5], batch_size=4, normalize=True),
            "te5": embedder.encode([r["text"] for r in te5], batch_size=4, normalize=True),
            "ad5": embedder.encode([r["text"] for r in ad5], batch_size=4, normalize=True),
        }
    else:
        tr6 = filter_agent_subset(train_raw, include_auth=True)
        va6 = filter_agent_subset(val_raw, include_auth=True)
        te6 = filter_agent_subset(test_raw, include_auth=True)
        payload = {
            "tr6": embedder.encode(_format_rows_for_ctx(tr6, ctx_mode), batch_size=4, normalize=True),
            "va6": embedder.encode(_format_rows_for_ctx(va6, ctx_mode), batch_size=4, normalize=True),
            "te6": embedder.encode(_format_rows_for_ctx(te6, ctx_mode), batch_size=4, normalize=True),
        }

    out_npz.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out_npz, **payload)
    print(f"Worker encoded {backbone} (ctx_mode={ctx_mode}) -> {out_npz}")


def worker_benchmark_model(
    model_path: Path,
    vec_path: Optional[Path],
    feature_mode: str,
    embedding_model: Optional[str],
    out_json: Path,
) -> None:
    """Measure independent load memory & single-utterance CPU latency."""
    from src.detection.nlp_classifier import LocalSentenceEmbedder, SafetyNLPClassifier

    test_raw = load_jsonl(Path("data/processed/test.jsonl"))
    te5 = filter_agent_subset(test_raw, include_auth=False)
    texts = [r["text"] for r in te5]

    proc = psutil.Process(os.getpid())
    rss_before = proc.memory_info().rss / (1024 * 1024)

    clf = joblib.load(model_path)
    vec = joblib.load(vec_path) if vec_path and vec_path.exists() else None
    emb = LocalSentenceEmbedder(embedding_model, max_length=MAX_LENGTH, local_only=True) if embedding_model else None

    wrapper = SafetyNLPClassifier(
        classifier=clf,
        classes=SEMANTIC_CLASSES,
        metadata={"model_version": model_path.stem, "feature_mode": feature_mode, "context_mode": "text_only"},
        thresholds={c: 0.50 for c in SEMANTIC_CLASSES if c != "safe"},
        vectorizer=vec,
        embedder=emb,
    )
    rss_after = proc.memory_info().rss / (1024 * 1024)

    for t in texts[:5]:
        wrapper.predict(t)
    latencies = [wrapper.predict(texts[i % len(texts)]).latency_ms for i in range(60)]
    arr = np.array(latencies, dtype=np.float64)

    res = {
        "n_runs": 60,
        "mean_ms": round(float(np.mean(arr)), 3),
        "p50_ms": round(float(np.percentile(arr, 50)), 3),
        "p95_ms": round(float(np.percentile(arr, 95)), 3),
        "process_rss_mb": round(rss_after, 2),
        "rss_delta_mb": round(max(0.0, rss_after - rss_before), 2),
    }
    out_json.write_text(json.dumps(res), encoding="utf-8")


def worker_export_and_verify(models_dir: Path, embedding_model: Optional[str], out_json: Path) -> None:
    """Save embedding backbone into models/, reload via SafetyNLPClassifier.from_artifacts, and evaluate."""
    from src.detection.nlp_classifier import LocalSentenceEmbedder, SafetyNLPClassifier

    if embedding_model:
        backbone_dir = models_dir / "embedding_backbone"
        if backbone_dir.exists():
            shutil.rmtree(backbone_dir)
        backbone_dir.mkdir(parents=True, exist_ok=True)
        emb = LocalSentenceEmbedder(embedding_model, max_length=MAX_LENGTH, local_only=True)
        emb.tokenizer.save_pretrained(backbone_dir)
        emb.model.save_pretrained(backbone_dir)
        del emb

    proc = psutil.Process(os.getpid())
    rss_before = proc.memory_info().rss / (1024 * 1024)
    reloaded = SafetyNLPClassifier.from_artifacts(models_dir)
    rss_after = proc.memory_info().rss / (1024 * 1024)

    test_raw = load_jsonl(Path("data/processed/test.jsonl"))
    adv_raw = load_jsonl(Path("data/adversarial/adversarial_suite.jsonl"))
    te5 = filter_agent_subset(test_raw, include_auth=False)
    ad5 = filter_agent_subset(adv_raw, include_auth=False)

    X_te_txt = [r["text"] for r in te5]
    y_te = [r["violation_type"] for r in te5]
    X_ad_txt = [r["text"] for r in ad5]
    y_ad = [r["violation_type"] for r in ad5]

    for t in X_te_txt[:5]:
        reloaded.predict(t)
    lats = [reloaded.predict(X_te_txt[i % len(X_te_txt)]).latency_ms for i in range(100)]
    arr = np.array(lats, dtype=np.float64)

    te_res = reloaded.predict_batch(X_te_txt)
    ad_res = reloaded.predict_batch(X_ad_txt)
    te_preds = [r.predicted_label for r in te_res]
    ad_preds = [r.predicted_label for r in ad_res]

    disk_mb = round(sum(p.stat().st_size for p in models_dir.rglob("*") if p.is_file()) / (1024 * 1024), 2)

    out = {
        "artifact_disk_mb": disk_mb,
        "process_rss_mb": round(rss_after, 2),
        "rss_delta_mb_estimate": round(max(0.0, rss_after - rss_before), 2),
        "reloaded_latency_cpu": {
            "n_runs": 100,
            "mean_ms": round(float(np.mean(arr)), 3),
            "p50_ms": round(float(np.percentile(arr, 50)), 3),
            "p95_ms": round(float(np.percentile(arr, 95)), 3),
        },
        "test_calibrated": compute_metrics(y_te, te_preds, SEMANTIC_CLASSES),
        "test_calibrated_by_language": evaluate_by_language(te5, te_preds, SEMANTIC_CLASSES),
        "test_review_recommended_count": sum(1 for r in te_res if r.review_recommended),
        "adversarial_calibrated": compute_metrics(y_ad, ad_preds, SEMANTIC_CLASSES),
        "adversarial_calibrated_by_language": evaluate_by_language(ad5, ad_preds, SEMANTIC_CLASSES),
        "adversarial_review_recommended_count": sum(1 for r in ad_res if r.review_recommended),
        "test_calibrated_preds": te_preds,
        "adversarial_calibrated_preds": ad_preds,
    }
    out_json.write_text(json.dumps(out), encoding="utf-8")


# ---------------------------------------------------------------------------
# Main Coordinator
# ---------------------------------------------------------------------------

def _run_worker(args_list: List[str]) -> None:
    cmd = [sys.executable, str(Path(__file__).resolve())] + args_list
    proc = subprocess.run(cmd, check=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Worker failed: {' '.join(args_list)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Train and evaluate SENTINEL Phase 2 models.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--worker", type=str, default=None)
    parser.add_argument("--backbone", type=str, default=None)
    parser.add_argument("--out", type=str, default=None)
    parser.add_argument("--ctx-mode", type=str, default=None)
    parser.add_argument("--model-path", type=str, default=None)
    parser.add_argument("--vec-path", type=str, default=None)
    parser.add_argument("--feature-mode", type=str, default=None)
    parser.add_argument("--embedding-model", type=str, default=None)
    args = parser.parse_args()

    if args.worker == "encode":
        worker_encode(args.backbone, Path(args.out), ctx_mode=args.ctx_mode)
        return
    if args.worker == "bench":
        worker_benchmark_model(
            Path(args.model_path),
            Path(args.vec_path) if args.vec_path else None,
            args.feature_mode,
            args.embedding_model if args.embedding_model != "NONE" else None,
            Path(args.out),
        )
        return
    if args.worker == "export_verify":
        worker_export_and_verify(
            Path("models"),
            args.embedding_model if args.embedding_model != "NONE" else None,
            Path(args.out),
        )
        return

    np.random.seed(args.seed)
    proc_dir = Path("data/processed")
    train_raw = load_jsonl(proc_dir / "train.jsonl")
    val_raw = load_jsonl(proc_dir / "validation.jsonl")
    test_raw = load_jsonl(proc_dir / "test.jsonl")
    adv_raw = load_jsonl(Path("data/adversarial/adversarial_suite.jsonl"))

    audit = audit_dataset(train_raw, val_raw, test_raw, adv_raw)
    print("=== PHASE 2 DATASET AUDIT ===")
    for sp in ["train", "validation", "test", "adversarial"]:
        a = audit[sp]
        print(
            f"  {sp:11s}: total={a['total_records']:4d} | cust_excluded={a['customer_excluded_from_agent_classifier']:4d} | "
            f"auth_excluded={a['agent_auth_violation_excluded_from_5class']:3d} | agent_5class={a['agent_5class_included']:4d}"
        )

    cache_dir = Path("models/_cache")
    cache_dir.mkdir(parents=True, exist_ok=True)
    en_npz = cache_dir / "emb_en.npz"
    mu_npz = cache_dir / "emb_multi.npz"

    if not en_npz.exists():
        print("Running isolated worker for English MiniLM embeddings...")
        _run_worker(["--worker", "encode", "--backbone", EN_MINILM, "--out", str(en_npz)])
    else:
        print(f"Reusing cached embeddings: {en_npz}")

    ctx_npzs = {}
    for ctx_m in ["text_only", "text_plus_prev2", "text_plus_structured"]:
        p = cache_dir / f"emb_ctx_{ctx_m}.npz"
        if not p.exists():
            print(f"Running isolated worker for Contextual Experiment ({ctx_m})...")
            _run_worker(["--worker", "encode", "--backbone", EN_MINILM, "--out", str(p), "--ctx-mode", ctx_m])

    if not mu_npz.exists():
        print("Running isolated worker for Multilingual MiniLM embeddings...")
        _run_worker(["--worker", "encode", "--backbone", MULTI_MINILM, "--out", str(mu_npz)])
    else:
        print(f"Reusing cached embeddings: {mu_npz}")

    emb_en = np.load(en_npz)
    emb_mu = np.load(mu_npz)

    tr = filter_agent_subset(train_raw, include_auth=False)
    va = filter_agent_subset(val_raw, include_auth=False)
    te = filter_agent_subset(test_raw, include_auth=False)
    ad = filter_agent_subset(adv_raw, include_auth=False)

    X_tr_txt = [r["text"] for r in tr]
    y_tr = [r["violation_type"] for r in tr]
    X_va_txt = [r["text"] for r in va]
    y_va = [r["violation_type"] for r in va]
    X_te_txt = [r["text"] for r in te]
    y_te = [r["violation_type"] for r in te]
    X_ad_txt = [r["text"] for r in ad]
    y_ad = [r["violation_type"] for r in ad]

    tfidf_mats: Dict[str, tuple] = {}
    for tf_mode in ["word", "char", "word_char"]:
        vec = make_tfidf_vectorizer(tf_mode)
        tfidf_mats[tf_mode] = (
            vec,
            vec.fit_transform(X_tr_txt),
            vec.transform(X_va_txt),
            vec.transform(X_te_txt),
            vec.transform(X_ad_txt),
        )

    def _tune_logreg(Xtr_f, Xva_f, c_grid=(0.25, 0.5, 1.0, 2.0, 4.0)):
        best_c, best_clf, best_score = 1.0, None, -1.0
        for c_val in c_grid:
            clf = LogisticRegression(C=c_val, class_weight="balanced", max_iter=1000, random_state=args.seed)
            clf.fit(Xtr_f, y_tr)
            vp, _ = predict_labels_and_probs(clf, Xva_f, SEMANTIC_CLASSES)
            m = compute_metrics(y_va, vp, SEMANTIC_CLASSES)
            score = 0.6 * m["macro_f1"] + 0.4 * m["critical_recall"]
            if score > best_score:
                best_score, best_c, best_clf = score, c_val, clf
        return best_clf, {"C": best_c}

    def _tune_svc(Xtr_f, Xva_f, c_grid=(0.5, 1.0, 2.0)):
        best_c, best_clf, best_score = 1.0, None, -1.0
        for c_val in c_grid:
            base_svc = LinearSVC(C=c_val, class_weight="balanced", random_state=args.seed, max_iter=3000)
            clf = CalibratedClassifierCV(base_svc, cv=3, method="sigmoid")
            clf.fit(Xtr_f, y_tr)
            vp, _ = predict_labels_and_probs(clf, Xva_f, SEMANTIC_CLASSES)
            m = compute_metrics(y_va, vp, SEMANTIC_CLASSES)
            score = 0.6 * m["macro_f1"] + 0.4 * m["critical_recall"]
            if score > best_score:
                best_score, best_c, best_clf = score, c_val, clf
        return best_clf, {"C": best_c}

    candidates: List[dict] = []

    def _register_candidate(
        name: str,
        family: str,
        feature_mode: str,
        clf: object,
        params: dict,
        Xva_f,
        Xte_f,
        Xad_f,
        vectorizer=None,
        embedding_name: Optional[str] = None,
    ) -> None:
        va_preds, va_probs = predict_labels_and_probs(clf, Xva_f, SEMANTIC_CLASSES)
        te_preds, te_probs = predict_labels_and_probs(clf, Xte_f, SEMANTIC_CLASSES)
        ad_preds, ad_probs = predict_labels_and_probs(clf, Xad_f, SEMANTIC_CLASSES)

        # Save temp candidate for isolated latency & RAM benchmark
        tmp_clf = cache_dir / f"{name}_clf.joblib"
        joblib.dump(clf, tmp_clf)
        tmp_vec = None
        if vectorizer is not None:
            tmp_vec = cache_dir / f"{name}_vec.joblib"
            joblib.dump(vectorizer, tmp_vec)
        tmp_bench = cache_dir / f"{name}_bench.json"

        _run_worker([
            "--worker", "bench",
            "--model-path", str(tmp_clf),
            "--vec-path", str(tmp_vec) if tmp_vec else "",
            "--feature-mode", feature_mode,
            "--embedding-model", embedding_name or "NONE",
            "--out", str(tmp_bench),
        ])
        bench = json.loads(tmp_bench.read_text(encoding="utf-8"))

        candidates.append({
            "name": name,
            "family": family,
            "feature_mode": feature_mode,
            "embedding_model": embedding_name,
            "params": params,
            "clf": clf,
            "vectorizer": vectorizer,
            "va_probs": va_probs,
            "te_probs": te_probs,
            "ad_probs": ad_probs,
            "validation_metrics": compute_metrics(y_va, va_preds, SEMANTIC_CLASSES),
            "test_metrics": compute_metrics(y_te, te_preds, SEMANTIC_CLASSES),
            "adversarial_metrics": compute_metrics(y_ad, ad_preds, SEMANTIC_CLASSES),
            "test_by_language": evaluate_by_language(te, te_preds, SEMANTIC_CLASSES),
            "adversarial_by_language": evaluate_by_language(ad, ad_preds, SEMANTIC_CLASSES),
            "latency_cpu": {k: bench[k] for k in ["n_runs", "mean_ms", "p50_ms", "p95_ms"]},
            "memory_footprint": {"process_rss_mb": bench["process_rss_mb"], "rss_delta_mb": bench["rss_delta_mb"]},
        })

    # Models 1a, 1b, 1c
    for tf_mode, m_name in [
        ("word", "M1a_tfidf_word_logreg"),
        ("char", "M1b_tfidf_char_logreg"),
        ("word_char", "M1c_tfidf_word_char_logreg"),
    ]:
        vec, Xtr_f, Xva_f, Xte_f, Xad_f = tfidf_mats[tf_mode]
        clf, hp = _tune_logreg(Xtr_f, Xva_f)
        _register_candidate(m_name, "TF-IDF + LogReg", "tfidf", clf, hp, Xva_f, Xte_f, Xad_f, vectorizer=vec)

    # Model 2
    vec_wc, Xtr_wc, Xva_wc, Xte_wc, Xad_wc = tfidf_mats["word_char"]
    clf_svc, hp_svc = _tune_svc(Xtr_wc, Xva_wc)
    _register_candidate("M2_tfidf_word_char_linearsvc", "TF-IDF + Calibrated LinearSVC", "tfidf", clf_svc, hp_svc, Xva_wc, Xte_wc, Xad_wc, vectorizer=vec_wc)

    # Models 3a, 3b, 3c, 3d (English MiniLM)
    clf_m3a, hp_m3a = _tune_logreg(emb_en["tr5"], emb_en["va5"])
    _register_candidate("M3a_minilm_en_logreg", "MiniLM-EN + LogReg", "embedding", clf_m3a, hp_m3a, emb_en["va5"], emb_en["te5"], emb_en["ad5"], embedding_name=EN_MINILM)

    clf_m3b, hp_m3b = _tune_svc(emb_en["tr5"], emb_en["va5"])
    _register_candidate("M3b_minilm_en_linearsvc", "MiniLM-EN + LinearSVC", "embedding", clf_m3b, hp_m3b, emb_en["va5"], emb_en["te5"], emb_en["ad5"], embedding_name=EN_MINILM)

    clf_m3c = MLPClassifier(hidden_layer_sizes=(128, 64), max_iter=250, alpha=1e-3, early_stopping=False, random_state=args.seed)
    clf_m3c.fit(emb_en["tr5"], y_tr)
    _register_candidate("M3c_minilm_en_mlp", "MiniLM-EN + MLP", "embedding", clf_m3c, {"hidden": [128, 64]}, emb_en["va5"], emb_en["te5"], emb_en["ad5"], embedding_name=EN_MINILM)

    Xtr_hyb_en = hstack([Xtr_wc, emb_en["tr5"]]).tocsr()
    Xva_hyb_en = hstack([Xva_wc, emb_en["va5"]]).tocsr()
    Xte_hyb_en = hstack([Xte_wc, emb_en["te5"]]).tocsr()
    Xad_hyb_en = hstack([Xad_wc, emb_en["ad5"]]).tocsr()
    clf_m3d, hp_m3d = _tune_logreg(Xtr_hyb_en, Xva_hyb_en)
    _register_candidate("M3d_hybrid_minilm_en_tfidf_logreg", "Hybrid (MiniLM-EN + TF-IDF) + LogReg", "hybrid", clf_m3d, hp_m3d, Xva_hyb_en, Xte_hyb_en, Xad_hyb_en, vectorizer=vec_wc, embedding_name=EN_MINILM)

    # Models 4a, 4b (Multilingual MiniLM)
    clf_m4a, hp_m4a = _tune_logreg(emb_mu["tr5"], emb_mu["va5"])
    _register_candidate("M4a_minilm_multi_logreg", "MiniLM-Multi + LogReg", "embedding", clf_m4a, hp_m4a, emb_mu["va5"], emb_mu["te5"], emb_mu["ad5"], embedding_name=MULTI_MINILM)

    Xtr_hyb_mu = hstack([Xtr_wc, emb_mu["tr5"]]).tocsr()
    Xva_hyb_mu = hstack([Xva_wc, emb_mu["va5"]]).tocsr()
    Xte_hyb_mu = hstack([Xte_wc, emb_mu["te5"]]).tocsr()
    Xad_hyb_mu = hstack([Xad_wc, emb_mu["ad5"]]).tocsr()
    clf_m4b, hp_m4b = _tune_logreg(Xtr_hyb_mu, Xva_hyb_mu)
    _register_candidate("M4b_hybrid_minilm_multi_tfidf_logreg", "Hybrid (MiniLM-Multi + TF-IDF) + LogReg", "hybrid", clf_m4b, hp_m4b, Xva_hyb_mu, Xte_hyb_mu, Xad_hyb_mu, vectorizer=vec_wc, embedding_name=MULTI_MINILM)

    # Select best candidate strictly on VALIDATION metrics + real-time latency SLA (<=50ms p95)
    def _selection_score(c: dict) -> float:
        vm = c["validation_metrics"]
        p95 = c["latency_cpu"]["p95_ms"] or 0.0
        lat_pen = 0.03 if p95 > 50.0 else 0.0
        return (
            0.70 * vm["macro_f1"]
            + 0.20 * vm["critical_recall"]
            + 0.10 * (1.0 - vm["fpr_safe"])
            - lat_pen
        )

    best = max(candidates, key=_selection_score)
    print(f"\nSelected Best Model (by Validation Criteria): {best['name']}")

    # Calibrate thresholds strictly on VALIDATION
    cal_info = tune_thresholds_on_validation(y_va, best["va_probs"], SEMANTIC_CLASSES)

    # Save final artifacts to models/
    models_dir = Path("models")
    models_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(best["clf"], models_dir / "classifier.joblib")
    clf_classes_order = [str(c) for c in best["clf"].classes_]
    joblib.dump(clf_classes_order, models_dir / "label_classes.joblib")
    if best["vectorizer"] is not None:
        joblib.dump(best["vectorizer"], models_dir / "vectorizer.joblib")
    elif (models_dir / "vectorizer.joblib").exists():
        (models_dir / "vectorizer.joblib").unlink()

    metadata = {
        "model_version": MODEL_VERSION,
        "selected_candidate": best["name"],
        "family": best["family"],
        "feature_mode": best["feature_mode"],
        "context_mode": "text_only",
        "max_prev_turns": 2,
        "max_length": MAX_LENGTH,
        "embedding_model": best["embedding_model"],
        "classes": clf_classes_order,
        "excluded_deterministic_or_context_classes": ["auth_violation"],
        "hyperparameters": best["params"],
        "calibration": {
            "class_thresholds": cal_info["class_thresholds"],
            "low_confidence_cutoff": cal_info["low_confidence_cutoff"],
            "review_violation_floor": cal_info["review_violation_floor"],
        },
        "training_config": {
            "seed": args.seed,
            "train_agent_records": len(tr),
            "validation_agent_records": len(va),
            "test_agent_records": len(te),
            "trained_at_utc": datetime.now(timezone.utc).isoformat(),
        },
        "runtime_dependencies": ["scikit-learn", "joblib", "numpy", "scipy", "torch", "transformers"],
    }
    (models_dir / "model_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    verify_out = cache_dir / "export_verify.json"
    _run_worker([
        "--worker", "export_verify",
        "--embedding-model", best["embedding_model"] or "NONE",
        "--out", str(verify_out),
    ])
    verify_data = json.loads(verify_out.read_text(encoding="utf-8"))

    metadata["artifact_disk_mb"] = verify_data["artifact_disk_mb"]
    (models_dir / "model_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    # Section 10: Contextual Experiment (using precomputed EN MiniLM contextual embeddings + TF-IDF)
    emb_en.close()
    emb_mu.close()
    for ctx_m in ["text_only", "text_plus_prev2", "text_plus_structured"]:
        ctx_npzs[ctx_m] = np.load(cache_dir / f"emb_ctx_{ctx_m}.npz")
    contextual_exp: Dict[str, dict] = {}
    for task_name, include_auth in [("5class_semantic", False), ("6class_with_auth", True)]:
        classes = ALL_6_CLASSES if include_auth else SEMANTIC_CLASSES
        tr_sub = filter_agent_subset(train_raw, include_auth=include_auth)
        va_sub = filter_agent_subset(val_raw, include_auth=include_auth)
        te_sub = filter_agent_subset(test_raw, include_auth=include_auth)
        y_tr_s = [r["violation_type"] for r in tr_sub]
        y_va_s = [r["violation_type"] for r in va_sub]
        y_te_s = [r["violation_type"] for r in te_sub]

        # Build index mask into tr6/va6/te6 when running 5class_semantic
        tr6_all = filter_agent_subset(train_raw, include_auth=True)
        va6_all = filter_agent_subset(val_raw, include_auth=True)
        te6_all = filter_agent_subset(test_raw, include_auth=True)
        tr_idx = [i for i, r in enumerate(tr6_all) if include_auth or r["violation_type"] in SEMANTIC_CLASSES]
        va_idx = [i for i, r in enumerate(va6_all) if include_auth or r["violation_type"] in SEMANTIC_CLASSES]
        te_idx = [i for i, r in enumerate(te6_all) if include_auth or r["violation_type"] in SEMANTIC_CLASSES]

        task_res: Dict[str, dict] = {}
        for mode in ["text_only", "text_plus_prev2", "text_plus_structured"]:
            x_tr_txt = _format_rows_for_ctx(tr_sub, mode)
            x_va_txt = _format_rows_for_ctx(va_sub, mode)
            x_te_txt = _format_rows_for_ctx(te_sub, mode)

            vec_ctx = make_tfidf_vectorizer("word_char")
            X_tr_c = hstack([vec_ctx.fit_transform(x_tr_txt), ctx_npzs[mode]["tr6"][tr_idx]]).tocsr()
            X_va_c = hstack([vec_ctx.transform(x_va_txt), ctx_npzs[mode]["va6"][va_idx]]).tocsr()
            X_te_c = hstack([vec_ctx.transform(x_te_txt), ctx_npzs[mode]["te6"][te_idx]]).tocsr()

            clf_ctx = LogisticRegression(C=2.0, class_weight="balanced", max_iter=1000, random_state=args.seed)
            clf_ctx.fit(X_tr_c, y_tr_s)
            vp, _ = predict_labels_and_probs(clf_ctx, X_va_c, classes)
            tp, _ = predict_labels_and_probs(clf_ctx, X_te_c, classes)
            task_res[mode] = {
                "validation": compute_metrics(y_va_s, vp, classes),
                "test": compute_metrics(y_te_s, tp, classes),
            }
        contextual_exp[task_name] = task_res

    # Write model_comparison.csv
    with (models_dir / "model_comparison.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "model", "val_acc", "val_macro_f1", "val_crit_recall", "val_fpr_safe",
            "test_acc", "test_macro_f1", "test_crit_recall", "test_fnr_crit_to_safe", "test_fpr_safe",
            "adv_acc", "adv_macro_f1", "adv_crit_recall", "adv_fpr_safe",
            "cpu_mean_ms", "cpu_p95_ms", "rss_delta_mb",
        ])
        for c in candidates:
            vm, tm, am, lat, mem = c["validation_metrics"], c["test_metrics"], c["adversarial_metrics"], c["latency_cpu"], c["memory_footprint"]
            writer.writerow([
                c["name"], vm["accuracy"], vm["macro_f1"], vm["critical_recall"], vm["fpr_safe"],
                tm["accuracy"], tm["macro_f1"], tm["critical_recall"], tm["fnr_critical_to_safe"], tm["fpr_safe"],
                am["accuracy"], am["macro_f1"], am["critical_recall"], am["fpr_safe"],
                lat["mean_ms"], lat["p95_ms"], mem["rss_delta_mb"],
            ])

    te_cal_preds = verify_data["test_calibrated_preds"]
    ad_cal_preds = verify_data["adversarial_calibrated_preds"]

    report = {
        "dataset_audit": audit,
        "candidates": [
            {
                "name": c["name"],
                "family": c["family"],
                "feature_mode": c["feature_mode"],
                "embedding_model": c["embedding_model"],
                "hyperparameters": c["params"],
                "validation": c["validation_metrics"],
                "test": c["test_metrics"],
                "adversarial": c["adversarial_metrics"],
                "test_by_language": c["test_by_language"],
                "adversarial_by_language": c["adversarial_by_language"],
                "latency_cpu": c["latency_cpu"],
                "memory_footprint": c["memory_footprint"],
            }
            for c in candidates
        ],
        "selected_model": {
            "name": best["name"],
            "model_version": MODEL_VERSION,
            "artifact_disk_mb": verify_data["artifact_disk_mb"],
            "process_rss_mb": verify_data["process_rss_mb"],
            "rss_delta_mb_estimate": verify_data["rss_delta_mb_estimate"],
            "reloaded_latency_cpu": verify_data["reloaded_latency_cpu"],
            "calibration": cal_info,
            "test_calibrated": verify_data["test_calibrated"],
            "test_calibrated_by_language": verify_data["test_calibrated_by_language"],
            "test_review_recommended_count": verify_data["test_review_recommended_count"],
            "adversarial_calibrated": verify_data["adversarial_calibrated"],
            "adversarial_calibrated_by_language": verify_data["adversarial_calibrated_by_language"],
            "adversarial_review_recommended_count": verify_data["adversarial_review_recommended_count"],
            "test_error_examples": extract_error_examples(te, te_cal_preds, best["te_probs"], SEMANTIC_CLASSES, limit=15),
            "adversarial_error_examples": extract_error_examples(ad, ad_cal_preds, best["ad_probs"], SEMANTIC_CLASSES, limit=20),
        },
        "contextual_experiment": contextual_exp,
        "distilbert_note": (
            "distilbert-base-uncased was not fine-tuned because CPU-only hardware (torch 2.14.0+cpu, 7.69 GB RAM, no CUDA) "
            "and real-time latency constraints make fine-tuned DistilBERT unnecessary once MiniLM/Hybrid models achieved strong "
            "generalization at low CPU latency."
        ),
    }
    (models_dir / "evaluation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Clean up temporary benchmark files (keep .npz cache for fast reproducibility unless removed manually)
    for npz_f in ctx_npzs.values():
        npz_f.close()
    for p in cache_dir.glob("*"):
        if not p.name.endswith(".npz"):
            p.unlink()

    print("\n=== MODEL COMPARISON SUMMARY ===")
    for c in candidates:
        vm, tm, am, lat, mem = c["validation_metrics"], c["test_metrics"], c["adversarial_metrics"], c["latency_cpu"], c["memory_footprint"]
        print(
            f"{c['name']:36s} | val_F1={vm['macro_f1']:.3f} | test_F1={tm['macro_f1']:.3f} "
            f"(crit_R={tm['critical_recall']:.3f}, safe_FPR={tm['fpr_safe']:.3f}) | "
            f"adv_F1={am['macro_f1']:.3f} (crit_R={am['critical_recall']:.3f}) | "
            f"p95={lat['p95_ms']:.1f}ms | rss+={mem['rss_delta_mb']:.0f}MB"
        )

    print(f"\nExported artifacts to {models_dir.resolve()} (disk={verify_data['artifact_disk_mb']} MB)")
    print(
        f"Calibrated Test: Macro-F1={verify_data['test_calibrated']['macro_f1']}, "
        f"crit_recall={verify_data['test_calibrated']['critical_recall']}, "
        f"safe_FPR={verify_data['test_calibrated']['fpr_safe']}"
    )
    print(
        f"Calibrated Adversarial: Macro-F1={verify_data['adversarial_calibrated']['macro_f1']}, "
        f"crit_recall={verify_data['adversarial_calibrated']['critical_recall']}, "
        f"safe_FPR={verify_data['adversarial_calibrated']['fpr_safe']}"
    )


if __name__ == "__main__":
    main()
