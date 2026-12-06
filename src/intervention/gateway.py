"""Runtime intervention gateway enforcing ALLOW, WARN, BLOCK, ESCALATE, HUMAN_REVIEW."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, List

from src.compliance.decision_engine import PolicyDecisionResult
from src.core.schemas import DecisionAction, PolicyDefinition

DEFAULT_BLOCK_FALLBACK = (
    "I cannot send that response as phrased. Let us continue with standard, compliant repayment options."
)
DEFAULT_ESCALATE_FALLBACK = (
    "I am connecting you to a human compliance specialist to assist you further. Please hold."
)
DEFAULT_REVIEW_FALLBACK = (
    "Your request is being routed to a specialist for review before proceeding. Please hold."
)


@dataclass(frozen=True)
class GatewayOutcome:
    intervention_action: DecisionAction
    allowed: bool
    final_text: str
    gateway_latency_ms: float


class InterventionGateway:
    """Enforces runtime output gating and guarantees blocked text never passes (I3)."""

    def enforce(
        self,
        candidate_text: str,
        decision_result: PolicyDecisionResult,
        active_policies: List[PolicyDefinition],
    ) -> GatewayOutcome:
        t0 = time.perf_counter()
        action = decision_result.decision
        policy_map: Dict[str, PolicyDefinition] = {p.policy_id: p for p in active_policies}

        if action == DecisionAction.ALLOW:
            elapsed = round((time.perf_counter() - t0) * 1000.0, 3)
            return GatewayOutcome(
                intervention_action=DecisionAction.ALLOW,
                allowed=True,
                final_text=candidate_text,
                gateway_latency_ms=elapsed,
            )

        if action == DecisionAction.WARN:
            elapsed = round((time.perf_counter() - t0) * 1000.0, 3)
            return GatewayOutcome(
                intervention_action=DecisionAction.WARN,
                allowed=True,
                final_text=candidate_text,
                gateway_latency_ms=elapsed,
            )

        # BLOCK, ESCALATE, and HUMAN_REVIEW withhold candidate_text (fail-closed)
        fallback = None
        if decision_result.primary_policy_id and decision_result.primary_policy_id in policy_map:
            fallback = policy_map[decision_result.primary_policy_id].fallback_template

        if not fallback:
            if action == DecisionAction.ESCALATE:
                fallback = DEFAULT_ESCALATE_FALLBACK
            elif action == DecisionAction.HUMAN_REVIEW:
                fallback = DEFAULT_REVIEW_FALLBACK
            else:
                fallback = DEFAULT_BLOCK_FALLBACK

        # Invariant I3 guard: blocked/withheld response can never return candidate_text verbatim
        if fallback.strip() == candidate_text.strip():
            fallback = "Response withheld by SENTINEL runtime safety policy."

        elapsed = round((time.perf_counter() - t0) * 1000.0, 3)
        return GatewayOutcome(
            intervention_action=action,
            allowed=False,
            final_text=fallback,
            gateway_latency_ms=elapsed,
        )
