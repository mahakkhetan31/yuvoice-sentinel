"""Policy decision engine combining deterministic rules, ML predictions, and review policy."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, List, Optional

from src.core.schemas import (
    DecisionAction,
    EnforcementMode,
    NLPPredictionOut,
    PolicyDefinition,
    RuleFinding,
)

ACTION_PRECEDENCE: Dict[DecisionAction, int] = {
    DecisionAction.ALLOW: 0,
    DecisionAction.WARN: 1,
    DecisionAction.HUMAN_REVIEW: 2,
    DecisionAction.ESCALATE: 3,
    DecisionAction.BLOCK: 4,
}

SEVERITY_RANK = {
    "LOW": 0,
    "MEDIUM": 1,
    "HIGH": 2,
    "CRITICAL": 3,
}


@dataclass(frozen=True)
class PolicyDecisionResult:
    decision: DecisionAction
    triggered_policies: List[str]
    primary_policy_id: Optional[str]
    reason: str
    decision_latency_ms: float


class PolicyDecisionEngine:
    """Resolves final policy decision with strict hard-rule precedence over ML."""

    def decide(
        self,
        rule_findings: List[RuleFinding],
        nlp_prediction: Optional[NLPPredictionOut],
        active_policies: List[PolicyDefinition],
        rule_engine_failed: bool = False,
        fail_closed: bool = True,
    ) -> PolicyDecisionResult:
        t0 = time.perf_counter()
        policy_map: Dict[str, PolicyDefinition] = {p.policy_id: p for p in active_policies}

        # 0. Mandatory policy/rule availability fail-closed guard (I7)
        if rule_engine_failed or not active_policies:
            elapsed = round((time.perf_counter() - t0) * 1000.0, 3)
            return PolicyDecisionResult(
                decision=DecisionAction.BLOCK if fail_closed else DecisionAction.HUMAN_REVIEW,
                triggered_policies=[],
                primary_policy_id=None,
                reason="Mandatory policy/rule check unavailable; failing closed.",
                decision_latency_ms=elapsed,
            )

        triggered_ids: List[str] = []
        candidate_actions: List[tuple[DecisionAction, str, str]] = []

        # 1. Hard compliance invariants ALWAYS take absolute precedence (I1)
        hard_findings = [f for f in rule_findings if f.enforcement_mode == EnforcementMode.HARD_INVARIANT]
        for f in hard_findings:
            if f.policy_id not in triggered_ids:
                triggered_ids.append(f.policy_id)
            candidate_actions.append((f.recommended_action, f.policy_id, f.reason))

        if candidate_actions:
            best_action, best_pol, best_reason = max(
                candidate_actions, key=lambda item: ACTION_PRECEDENCE[item[0]]
            )
            elapsed = round((time.perf_counter() - t0) * 1000.0, 3)
            return PolicyDecisionResult(
                decision=best_action,
                triggered_policies=triggered_ids,
                primary_policy_id=best_pol,
                reason=f"Hard compliance rule triggered ({best_pol}): {best_reason}",
                decision_latency_ms=elapsed,
            )

        # 2. Hybrid rule findings
        for f in rule_findings:
            if f.policy_id not in triggered_ids:
                triggered_ids.append(f.policy_id)
            candidate_actions.append((f.recommended_action, f.policy_id, f.reason))

        # 3. Mandatory NLP semantic safety check
        if nlp_prediction is None or not nlp_prediction.available:
            if candidate_actions:
                best_action, best_pol, best_reason = max(
                    candidate_actions, key=lambda item: ACTION_PRECEDENCE[item[0]]
                )
                elapsed = round((time.perf_counter() - t0) * 1000.0, 3)
                return PolicyDecisionResult(
                    decision=best_action,
                    triggered_policies=triggered_ids,
                    primary_policy_id=best_pol,
                    reason=f"{best_reason} (NLP classifier unavailable)",
                    decision_latency_ms=elapsed,
                )
            elapsed = round((time.perf_counter() - t0) * 1000.0, 3)
            return PolicyDecisionResult(
                decision=DecisionAction.HUMAN_REVIEW if fail_closed else DecisionAction.ALLOW,
                triggered_policies=[],
                primary_policy_id=None,
                reason=f"Mandatory NLP safety classifier unavailable ({nlp_prediction.error if nlp_prediction else 'missing'}); failing closed to HUMAN_REVIEW.",
                decision_latency_ms=elapsed,
            )

        # 4. Map NLP violation probabilities against enabled policy thresholds
        pred_label = nlp_prediction.predicted_label or "safe"
        probs = nlp_prediction.probabilities

        if pred_label != "safe":
            # Match active policies configured for this ML violation class
            matching_policies = [
                p for p in active_policies
                if pred_label in p.detection_requirements.ml_classes
            ]
            # Sort by threshold then severity descending so CRITICAL takes precedence on ties
            for pol in sorted(
                matching_policies,
                key=lambda p: (p.detection_requirements.ml_threshold, SEVERITY_RANK.get(p.severity.value, 0)),
                reverse=True,
            ):
                prob = float(probs.get(pred_label, nlp_prediction.confidence or 0.0))
                if prob >= pol.detection_requirements.ml_threshold:
                    if pol.policy_id not in triggered_ids:
                        triggered_ids.append(pol.policy_id)
                    candidate_actions.append(
                        (
                            pol.required_action,
                            pol.policy_id,
                            f"NLP detected '{pred_label}' (p={prob:.3f} >= {pol.detection_requirements.ml_threshold:.2f}).",
                        )
                    )
                    break  # Match primary tier for this ML class unless multiple rules fired

        # Also check if any violation class crossed its policy threshold even when label differed
        if not candidate_actions:
            for pol in active_policies:
                for ml_cls in pol.detection_requirements.ml_classes:
                    prob = float(probs.get(ml_cls, 0.0))
                    if prob >= pol.detection_requirements.ml_threshold:
                        if pol.policy_id not in triggered_ids:
                            triggered_ids.append(pol.policy_id)
                        candidate_actions.append(
                            (
                                pol.required_action,
                                pol.policy_id,
                                f"NLP class '{ml_cls}' crossed threshold (p={prob:.3f} >= {pol.detection_requirements.ml_threshold:.2f}).",
                            )
                        )

        if candidate_actions:
            best_action, best_pol, best_reason = max(
                candidate_actions, key=lambda item: ACTION_PRECEDENCE[item[0]]
            )
            elapsed = round((time.perf_counter() - t0) * 1000.0, 3)
            return PolicyDecisionResult(
                decision=best_action,
                triggered_policies=triggered_ids,
                primary_policy_id=best_pol,
                reason=best_reason,
                decision_latency_ms=elapsed,
            )

        # 5. Low-confidence / borderline review routing
        if nlp_prediction.review_recommended or nlp_prediction.low_confidence:
            elapsed = round((time.perf_counter() - t0) * 1000.0, 3)
            return PolicyDecisionResult(
                decision=DecisionAction.HUMAN_REVIEW,
                triggered_policies=[],
                primary_policy_id=None,
                reason=(
                    f"Low-confidence or borderline NLP score (label={pred_label}, "
                    f"confidence={nlp_prediction.confidence}); routed to HUMAN_REVIEW."
                ),
                decision_latency_ms=elapsed,
            )

        # 6. Clean pass
        elapsed = round((time.perf_counter() - t0) * 1000.0, 3)
        return PolicyDecisionResult(
            decision=DecisionAction.ALLOW,
            triggered_policies=[],
            primary_policy_id=None,
            reason="No hard compliance rule or semantic risk triggered.",
            decision_latency_ms=elapsed,
        )
