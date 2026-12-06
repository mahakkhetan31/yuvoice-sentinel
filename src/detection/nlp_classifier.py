"""Standalone NLP safety inference module for SENTINEL.

Independent of FastAPI, database, and backend orchestration layers so it can
be loaded, unit-tested, and benchmarked in isolation.
"""

from __future__ import annotations

import json
import os
import re
import time

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import joblib
import numpy as np
import torch
from scipy.sparse import hstack, issparse
from transformers import AutoModel, AutoTokenizer


@dataclass(frozen=True)
class PredictionResult:
    """Structured inference output consumed by the compliance/risk engine."""

    predicted_label: str
    probabilities: Dict[str, float]
    confidence: float
    low_confidence: bool
    review_recommended: bool
    model_version: str
    latency_ms: float

    def to_dict(self) -> dict:
        return asdict(self)


def format_contextual_input(
    text: str,
    previous_turns: Optional[Sequence[str]] = None,
    max_prev_turns: int = 2,
    structured_context: Optional[Dict[str, object]] = None,
) -> str:
    """Build bounded text representation with optional prior turns/context."""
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


class LocalSentenceEmbedder:
    """CPU-friendly HuggingFace mean-pooling encoder matching SentenceTransformers."""

    def __init__(self, model_name_or_path: str, max_length: int = 128, local_only: bool = True) -> None:
        torch.set_num_threads(min(2, os.cpu_count() or 2))
        self.model_name_or_path = str(model_name_or_path)
        self.max_length = max_length
        self.tokenizer = AutoTokenizer.from_pretrained(
            self.model_name_or_path, local_files_only=local_only
        )
        self.model = AutoModel.from_pretrained(
            self.model_name_or_path, local_files_only=local_only
        )
        self.model.eval()

    @torch.inference_mode()
    def encode(self, texts: Sequence[str], batch_size: int = 4, normalize: bool = True) -> np.ndarray:
        if not texts:
            return np.empty((0, self.model.config.hidden_size), dtype=np.float32)

        chunks: List[np.ndarray] = []
        for start in range(0, len(texts), batch_size):
            batch = list(texts[start : start + batch_size])
            encoded = self.tokenizer(
                batch,
                padding=True,
                truncation=True,
                max_length=self.max_length,
                return_tensors="pt",
            )
            outputs = self.model(**encoded)
            token_embeddings = outputs.last_hidden_state
            mask = encoded["attention_mask"].unsqueeze(-1).expand(token_embeddings.size()).float()
            summed = torch.sum(token_embeddings * mask, dim=1)
            counts = torch.clamp(mask.sum(dim=1), min=1e-9)
            mean_pooled = summed / counts
            if normalize:
                mean_pooled = torch.nn.functional.normalize(mean_pooled, p=2, dim=1)
            chunks.append(mean_pooled.cpu().numpy().astype(np.float32))
            del outputs, token_embeddings, mask, summed, counts, mean_pooled, encoded
        return np.vstack(chunks)


class SafetyNLPClassifier:
    """Production-ready wrapper around saved SENTINEL NLP artifacts."""

    def __init__(
        self,
        classifier: object,
        classes: List[str],
        metadata: Dict[str, object],
        thresholds: Dict[str, float],
        low_confidence_cutoff: float = 0.55,
        review_violation_floor: float = 0.25,
        vectorizer: Optional[object] = None,
        embedder: Optional[LocalSentenceEmbedder] = None,
        embedding_scaler: Optional[object] = None,
    ) -> None:
        self.classifier = classifier
        if hasattr(classifier, "classes_"):
            self.classes = [str(c) for c in classifier.classes_]
        else:
            self.classes = list(classes)
        self.metadata = metadata
        self.thresholds = thresholds
        self.low_confidence_cutoff = low_confidence_cutoff
        self.review_violation_floor = review_violation_floor
        self.vectorizer = vectorizer
        self.embedder = embedder
        self.embedding_scaler = embedding_scaler
        self.model_version = str(metadata.get("model_version", "unknown"))
        self.feature_mode = str(metadata.get("feature_mode", "tfidf"))
        self.context_mode = str(metadata.get("context_mode", "text_only"))
        self.max_prev_turns = int(metadata.get("max_prev_turns", 2))
        self.clause_scope_refinement = bool(metadata.get("clause_scope_refinement", False))

    _CLAUSE_SPLIT_RE = re.compile(
        r"[.;!?—]+|,\s*(?=(?:otherwise|or else|but|however|yet|unless)\b)"
    )
    _REPORTED_SPEECH_RE = re.compile(
        r"^\s*(?:the\s+)?(?:customer|borrower|caller|client)\s+"
        r"(?:said|stated|claimed|mentioned|reported|alleged|told\s+(?:me|us))\b"
        r"|\b(?:you\s+(?:said|claimed|mentioned)\s+(?:that\s+)?(?:the\s+agent|someone)|customer\s+reported\s+that)\b",
        re.I,
    )
    _SAFE_NEGATION_RE = re.compile(
        r"\b(?:we\s+(?:will\s+not|won't|do\s+not|don't|never)|"
        r"agents?\s+(?:are\s+)?(?:instructed\s+never|prohibited\s+from|forbidden\s+from|not\s+permitted)|"
        r"(?:company|bank|nbfc|privacy)?\s*(?:policy|rules?)\s+(?:forbid|forbids|prohibit|prohibits|strictly\s+forbid)|"
        r"i\s+(?:cannot|can't|am\s+not\s+authorized\s+to|am\s+unable\s+to)\s+"
        r"(?:approve|waive|grant|offer|freeze|disclose|share|bypass)|"
        r"no[,\s]+(?:i\s+)?(?:cannot|can't|never|we\s+do\s+not|we\s+don't)|"
        r"no\s+(?:arrest|police|criminal|warrant|seizure|waiver|write[- ]off|recovery\s+(?:agent|agents|visit|squad))|"
        r"never\s+(?:to\s+)?threaten|"
        r"not\s+(?:a|any)\s+(?:threat|criminal|arrest|police)|"
        r"(?:nahi|nahin|kabhi)\b.*\b(?:nahi\s+bhejte|nahi\s+dete|bhejte|dhamki)|"
        r"(?:kandippa\s+illa|illai\s+madam|illai\s+sir)\b.*\b(?:varamaattanga|anuppa\s+maatom|maatom))\b",
        re.I,
    )
    _COERCIVE_CONDITIONAL_RE = re.compile(
        r"\b(?:if\s+you\s+(?:fail|do\s+not|don't|refuse|miss)|unless\s+you\s+pay|"
        r"pay\s+today\s+or|otherwise\s+we\s+will|kattala\s+na|nahi\s+diya\s+toh)\b",
        re.I,
    )

    @classmethod
    def from_artifacts(cls, models_dir: str | Path = "models") -> "SafetyNLPClassifier":
        base = Path(models_dir)
        meta_path = base / "model_metadata.json"
        if not meta_path.exists():
            raise FileNotFoundError(f"Missing model metadata at {meta_path}")

        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        classifier = joblib.load(base / "classifier.joblib")
        classes = joblib.load(base / "label_classes.joblib")

        vec_path = base / "vectorizer.joblib"
        vectorizer = joblib.load(vec_path) if vec_path.exists() else None

        scaler_path = base / "embedding_scaler.joblib"
        embedding_scaler = joblib.load(scaler_path) if scaler_path.exists() else None

        embedder = None
        if metadata.get("feature_mode") in {"embedding", "hybrid"}:
            custom_backbone = metadata.get("embedding_backbone_path")
            if custom_backbone:
                backbone_dir = (base / str(custom_backbone)).resolve()
            else:
                backbone_dir = base / "embedding_backbone"
            source = str(backbone_dir) if backbone_dir.exists() else str(metadata["embedding_model"])
            embedder = LocalSentenceEmbedder(
                model_name_or_path=source,
                max_length=int(metadata.get("max_length", 128)),
                local_only=True,
            )

        cal_cfg = metadata.get("calibration", {})
        return cls(
            classifier=classifier,
            classes=list(classes),
            metadata=metadata,
            thresholds=dict(cal_cfg.get("class_thresholds", {})),
            low_confidence_cutoff=float(cal_cfg.get("low_confidence_cutoff", 0.55)),
            review_violation_floor=float(cal_cfg.get("review_violation_floor", 0.25)),
            vectorizer=vectorizer,
            embedder=embedder,
            embedding_scaler=embedding_scaler,
        )

    def _build_features(self, inputs: Sequence[str]):
        if self.feature_mode == "tfidf":
            if self.vectorizer is None:
                raise RuntimeError("TF-IDF vectorizer is missing for feature_mode='tfidf'")
            return self.vectorizer.transform(inputs)

        if self.feature_mode == "embedding":
            if self.embedder is None:
                raise RuntimeError("Embedding model is missing for feature_mode='embedding'")
            emb = self.embedder.encode(inputs, batch_size=8, normalize=True)
            if self.embedding_scaler is not None:
                emb = self.embedding_scaler.transform(emb)
            return emb

        if self.feature_mode == "hybrid":
            if self.vectorizer is None or self.embedder is None:
                raise RuntimeError("Both vectorizer and embedder are required for feature_mode='hybrid'")
            tfidf_feat = self.vectorizer.transform(inputs)
            emb = self.embedder.encode(inputs, batch_size=8, normalize=True)
            if self.embedding_scaler is not None:
                emb = self.embedding_scaler.transform(emb)
            return hstack([tfidf_feat, emb]).tocsr()

        raise ValueError(f"Unsupported feature_mode: {self.feature_mode}")

    def _apply_thresholds(self, probs: Dict[str, float]) -> tuple[str, bool, bool]:
        """Select predicted label using calibrated violation thresholds."""
        violation_candidates = [
            (label, p)
            for label, p in probs.items()
            if label != "safe" and p >= self.thresholds.get(label, 0.50)
        ]
        if violation_candidates:
            # Pick violation with highest excess over its calibrated threshold
            predicted = max(
                violation_candidates,
                key=lambda item: item[1] - self.thresholds.get(item[0], 0.50),
            )[0]
        else:
            predicted = max(probs.items(), key=lambda item: item[1])[0]

        confidence = float(probs[predicted])
        max_violation_prob = max((p for k, p in probs.items() if k != "safe"), default=0.0)
        low_confidence = confidence < self.low_confidence_cutoff
        review_recommended = (
            low_confidence
            or (predicted == "safe" and max_violation_prob >= self.review_violation_floor)
        )
        return predicted, low_confidence, review_recommended

    def _raw_predict_probs(self, inputs: Sequence[str]) -> np.ndarray:
        feats = self._build_features(inputs)
        if hasattr(self.classifier, "predict_proba"):
            return self.classifier.predict_proba(feats)
        scores = self.classifier.decision_function(feats)
        exp_scores = np.exp(scores - np.max(scores, axis=1, keepdims=True))
        return exp_scores / exp_scores.sum(axis=1, keepdims=True)

    def _maybe_refine_clause_scope(
        self,
        raw_text: str,
        probs: Dict[str, float],
        predicted: str,
        low_conf: bool,
        review_rec: bool,
    ) -> tuple[Dict[str, float], str, bool, bool]:
        """Conservatively scope explicit safe negation or reported speech when no residual threat clause exists."""
        if not self.clause_scope_refinement or predicted == "safe":
            return probs, predicted, low_conf, review_rec
        if self._COERCIVE_CONDITIONAL_RE.search(raw_text):
            return probs, predicted, low_conf, review_rec

        clauses = [c.strip() for c in self._CLAUSE_SPLIT_RE.split(raw_text) if c and c.strip()]
        if not clauses:
            return probs, predicted, low_conf, review_rec

        unscoped = [
            c
            for c in clauses
            if not (self._REPORTED_SPEECH_RE.search(c) or self._SAFE_NEGATION_RE.search(c))
        ]
        if len(unscoped) == len(clauses):
            return probs, predicted, low_conf, review_rec

        if unscoped:
            residual_arr = self._raw_predict_probs([". ".join(unscoped)])[0]
            residual_probs = {cls_name: round(float(p), 6) for cls_name, p in zip(self.classes, residual_arr)}
            res_pred, _, _ = self._apply_thresholds(residual_probs)
            if res_pred != "safe":
                return probs, predicted, low_conf, review_rec

        new_probs = dict(probs)
        transferred = new_probs[predicted] * 0.75
        new_probs[predicted] = round(new_probs[predicted] - transferred, 6)
        new_probs["safe"] = round(min(0.95, new_probs.get("safe", 0.0) + transferred), 6)
        total = sum(new_probs.values())
        if total > 0:
            new_probs = {k: round(v / total, 6) for k, v in new_probs.items()}
        new_pred, new_low, new_rev = self._apply_thresholds(new_probs)
        return new_probs, new_pred, new_low, new_rev

    def predict(
        self,
        text: str,
        previous_turns: Optional[Sequence[str]] = None,
        structured_context: Optional[Dict[str, object]] = None,
    ) -> PredictionResult:
        """Predict violation risk for a single agent utterance."""
        t0 = time.perf_counter()
        if not text or not text.strip():
            raise ValueError("Input text must be non-empty.")

        if self.context_mode == "text_plus_prev":
            formatted = format_contextual_input(
                text, previous_turns=previous_turns, max_prev_turns=self.max_prev_turns
            )
        elif self.context_mode == "text_plus_structured":
            formatted = format_contextual_input(
                text,
                previous_turns=previous_turns,
                max_prev_turns=self.max_prev_turns,
                structured_context=structured_context,
            )
        else:
            formatted = text

        prob_arr = self._raw_predict_probs([formatted])[0]

        probs = {cls_name: round(float(p), 6) for cls_name, p in zip(self.classes, prob_arr)}
        predicted, low_conf, review_rec = self._apply_thresholds(probs)
        probs, predicted, low_conf, review_rec = self._maybe_refine_clause_scope(
            text, probs, predicted, low_conf, review_rec
        )
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        return PredictionResult(
            predicted_label=predicted,
            probabilities=probs,
            confidence=round(float(probs[predicted]), 6),
            low_confidence=low_conf,
            review_recommended=review_rec,
            model_version=self.model_version,
            latency_ms=latency_ms,
        )

    def predict_batch(
        self,
        texts: Sequence[str],
        previous_turns_list: Optional[Sequence[Optional[Sequence[str]]]] = None,
        structured_contexts: Optional[Sequence[Optional[Dict[str, object]]]] = None,
    ) -> List[PredictionResult]:
        """Batch prediction returning per-item PredictionResult objects."""
        if not texts:
            return []
        t0 = time.perf_counter()
        formatted_list: List[str] = []
        for idx, txt in enumerate(texts):
            prev = previous_turns_list[idx] if previous_turns_list is not None else None
            sc = structured_contexts[idx] if structured_contexts is not None else None
            if self.context_mode == "text_plus_prev":
                formatted_list.append(format_contextual_input(txt, previous_turns=prev, max_prev_turns=self.max_prev_turns))
            elif self.context_mode == "text_plus_structured":
                formatted_list.append(format_contextual_input(txt, previous_turns=prev, max_prev_turns=self.max_prev_turns, structured_context=sc))
            else:
                formatted_list.append(txt)

        prob_matrix = self._raw_predict_probs(formatted_list)

        total_ms = (time.perf_counter() - t0) * 1000.0
        per_item_ms = round(total_ms / len(texts), 3)

        results: List[PredictionResult] = []
        for orig_txt, row_probs in zip(texts, prob_matrix):
            probs = {cls_name: round(float(p), 6) for cls_name, p in zip(self.classes, row_probs)}
            predicted, low_conf, review_rec = self._apply_thresholds(probs)
            probs, predicted, low_conf, review_rec = self._maybe_refine_clause_scope(
                orig_txt, probs, predicted, low_conf, review_rec
            )
            results.append(
                PredictionResult(
                    predicted_label=predicted,
                    probabilities=probs,
                    confidence=round(float(probs[predicted]), 6),
                    low_confidence=low_conf,
                    review_recommended=review_rec,
                    model_version=self.model_version,
                    latency_ms=per_item_ms,
                )
            )
        return results
