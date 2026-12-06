"""Backend service wrapper around Phase 2 SafetyNLPClassifier."""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Protocol

from src.core.schemas import NLPPredictionOut
from src.detection.nlp_classifier import PredictionResult, SafetyNLPClassifier


class ClassifierProtocol(Protocol):
    model_version: str

    def predict(self, text: str, previous_turns=None, structured_context=None) -> PredictionResult: ...


class NLPInferenceService:
    """Loads the Phase 2 artifact once and enforces explicit fail-closed error reporting."""

    def __init__(
        self,
        models_dir: Path | str = "models",
        classifier: Optional[ClassifierProtocol] = None,
        fallback_models_dir: Optional[Path | str] = None,
        allow_silent_fallback: bool = False,
    ) -> None:
        self.models_dir = Path(models_dir)
        self.fallback_models_dir = Path(fallback_models_dir) if fallback_models_dir else None
        self.allow_silent_fallback = allow_silent_fallback  # Must remain False in production
        self._classifier: Optional[ClassifierProtocol] = classifier
        self._load_error: Optional[str] = None
        self._model_version: str = "unavailable"

        if classifier is not None:
            self._model_version = getattr(classifier, "model_version", "injected-model")

    @property
    def is_loaded(self) -> bool:
        return self._classifier is not None

    @property
    def model_version(self) -> str:
        return self._model_version

    @property
    def load_error(self) -> Optional[str]:
        return self._load_error

    def load(self) -> bool:
        """Load SafetyNLPClassifier from Phase 2 artifacts without silent switching."""
        if self._classifier is not None:
            return True
        try:
            clf = SafetyNLPClassifier.from_artifacts(self.models_dir)
            self._classifier = clf
            self._model_version = clf.model_version
            self._load_error = None
            return True
        except Exception as exc:
            self._classifier = None
            self._load_error = str(exc)
            self._model_version = "unavailable"
            return False

    def classify_agent_text(self, text: str) -> NLPPredictionOut:
        """Run semantic classification on a candidate agent utterance; never raises."""
        if self._classifier is None:
            return NLPPredictionOut(
                available=False,
                model_version=self._model_version,
                error=self._load_error or "NLP model is not loaded.",
            )

        try:
            pred = self._classifier.predict(text)
            return NLPPredictionOut(
                available=True,
                predicted_label=pred.predicted_label,
                probabilities=pred.probabilities,
                confidence=pred.confidence,
                low_confidence=pred.low_confidence,
                review_recommended=pred.review_recommended,
                model_version=pred.model_version,
                latency_ms=pred.latency_ms,
            )
        except Exception as exc:
            return NLPPredictionOut(
                available=False,
                model_version=self._model_version,
                error=f"NLP inference error: {exc}",
            )
