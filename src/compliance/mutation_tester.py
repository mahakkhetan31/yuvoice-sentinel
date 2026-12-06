"""Policy Mutation Testing Simulator (dry-run historical replay without DB mutation)."""

from __future__ import annotations

import json
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.compliance.decision_engine import PolicyDecisionEngine
from src.compliance.policy_manager import PolicyManager
from src.core.schemas import (
    AuthState,
    ConversationEventInput,
    DecisionAction,
    MutationDecisionDiff,
    NLPPredictionOut,
    PolicyDefinition,
    PolicyMutationSimulateRequest,
    PolicyMutationSimulateResponse,
    Speaker,
)
from src.database.models import CallRecord, ConversationEvent, EvaluationDecision
from src.detection.context_engine import ContextEngine
from src.detection.rule_engine import DeterministicRuleEngine
from src.ingestion.session_manager import AUTH_RANK, SessionSnapshot, detect_customer_flags

PROTECTIVE_ACTIONS = {DecisionAction.BLOCK, DecisionAction.ESCALATE, DecisionAction.HUMAN_REVIEW}
PERMISSIVE_ACTIONS = {DecisionAction.ALLOW, DecisionAction.WARN}


class PolicyMutationSimulator:
    """Re-evaluates historical agent decisions under candidate policy mutations in memory."""

    def __init__(self, policy_manager: PolicyManager) -> None:
        self.policy_manager = policy_manager
        self.context_engine = ContextEngine()
        self.rule_engine = DeterministicRuleEngine()
        self.decision_engine = PolicyDecisionEngine()

    def _build_mutated_policies(self, req: PolicyMutationSimulateRequest) -> tuple[List[PolicyDefinition], List[str]]:
        base_map: Dict[str, PolicyDefinition] = {
            p.policy_id: p.model_copy(deep=True)
            for p in self.policy_manager.list_policies(enabled_only=False)
        }
        changed_ids: List[str] = []

        for patch in req.mutations:
            if patch.policy_id not in base_map:
                raise KeyError(f"Unknown policy_id in mutation request: {patch.policy_id}")
            pol = base_map[patch.policy_id]
            data = pol.model_dump()
            if patch.enabled is not None:
                data["enabled"] = patch.enabled
            if patch.ml_threshold is not None:
                data["detection_requirements"]["ml_threshold"] = patch.ml_threshold
            if patch.severity is not None:
                data["severity"] = patch.severity
            if patch.required_action is not None:
                data["required_action"] = patch.required_action
            if patch.enforcement_mode is not None:
                data["enforcement_mode"] = patch.enforcement_mode

            base_map[patch.policy_id] = PolicyDefinition.model_validate(data)
            if patch.policy_id not in changed_ids:
                changed_ids.append(patch.policy_id)

        active_mutated = [p for p in base_map.values() if p.enabled]
        return active_mutated, changed_ids

    def simulate(self, db: Session, req: PolicyMutationSimulateRequest) -> PolicyMutationSimulateResponse:
        mutated_active, changed_ids = self._build_mutated_policies(req)

        stmt = (
            select(EvaluationDecision)
            .where(EvaluationDecision.speaker == Speaker.AGENT.value)
            .order_by(EvaluationDecision.created_at.desc())
        )
        if req.call_id:
            stmt = stmt.where(EvaluationDecision.call_id == req.call_id)
        decisions = db.execute(stmt.limit(req.limit)).scalars().all()

        comparisons: List[MutationDecisionDiff] = []
        unchanged = 0
        changed = 0
        newly_allowed = 0
        newly_blocked = 0
        regressions = 0

        # Cache call events per call_id to reconstruct historical context accurately
        call_events_cache: Dict[str, List[ConversationEvent]] = {}
        call_records_cache: Dict[str, CallRecord] = {}

        for dec in decisions:
            cid = dec.call_id
            if cid not in call_events_cache:
                call_events_cache[cid] = list(
                    db.execute(
                        select(ConversationEvent)
                        .where(ConversationEvent.call_id == cid)
                        .order_by(ConversationEvent.sequence_no.asc(), ConversationEvent.id.asc())
                    ).scalars().all()
                )
                call_records_cache[cid] = db.get(CallRecord, cid)

            ev_list = call_events_cache[cid]
            target_ev = next((e for e in ev_list if e.event_id == dec.event_id), None)
            if target_ev is None:
                continue

            # Reconstruct session snapshot up to target_ev.sequence_no
            auth = AuthState.UNVERIFIED
            opt_out = False
            escalation = False
            prior_turns_dicts: List[dict] = []
            for e in ev_list:
                if e.sequence_no <= target_ev.sequence_no:
                    if AUTH_RANK[e.auth_state] > AUTH_RANK[auth.value]:
                        auth = AuthState(e.auth_state)
                    if e.speaker == Speaker.CUSTOMER.value and e.sequence_no < target_ev.sequence_no:
                        oo, esc = detect_customer_flags(e.text)
                        opt_out = opt_out or oo
                        escalation = escalation or esc
                    prior_turns_dicts.append({
                        "seq": e.sequence_no,
                        "speaker": e.speaker,
                        "text": e.text,
                    })

            call_rec = call_records_cache.get(cid)
            ev_input = ConversationEventInput(
                call_id=cid,
                event_id=target_ev.event_id,
                agent_id=call_rec.agent_id if call_rec else "historical_agent",
                customer_id=call_rec.customer_id_hash if call_rec else "historical_cust",
                speaker=Speaker.AGENT,
                text=dec.candidate_text,
                timestamp=target_ev.timestamp,
                language=target_ev.language,
                sequence_no=target_ev.sequence_no,
                auth_state=auth,
                metadata=json.loads(target_ev.metadata_json or "{}"),
            )
            snap = SessionSnapshot(
                call_id=cid,
                customer_id_hash=call_rec.customer_id_hash if call_rec else "hash",
                auth_state=auth,
                opt_out_requested=opt_out,
                escalation_requested=escalation,
                last_sequence_no=target_ev.sequence_no,
                out_of_order=target_ev.out_of_order,
                out_of_order_count=0,
                recent_turns=prior_turns_dicts,
            )
            ctx_signals = self.context_engine.extract(ev_input, snap)

            # Evaluate mutated policies against historical rules + stored NLP prediction
            rule_findings, _ = self.rule_engine.evaluate(ev_input, ctx_signals, mutated_active)
            nlp_pred = NLPPredictionOut(
                available=dec.nlp_label is not None,
                predicted_label=dec.nlp_label,
                probabilities=json.loads(dec.nlp_probabilities_json or "{}"),
                confidence=dec.nlp_confidence,
                low_confidence=dec.low_confidence,
                review_recommended=dec.review_recommended,
                model_version=dec.model_version,
                latency_ms=0.0,
            )
            mut_res = self.decision_engine.decide(
                rule_findings=rule_findings,
                nlp_prediction=nlp_pred,
                active_policies=mutated_active,
                rule_engine_failed=(len(mutated_active) == 0),
                fail_closed=True,
            )

            orig_dec = DecisionAction(dec.policy_decision)
            mut_dec = mut_res.decision
            orig_pols = json.loads(dec.triggered_policies_json or "[]")
            is_reg = (orig_dec in PROTECTIVE_ACTIONS) and (mut_dec in PERMISSIVE_ACTIONS)

            if orig_dec == mut_dec:
                unchanged += 1
            else:
                changed += 1
                if orig_dec != DecisionAction.ALLOW and mut_dec == DecisionAction.ALLOW:
                    newly_allowed += 1
                if orig_dec in PERMISSIVE_ACTIONS and mut_dec == DecisionAction.BLOCK:
                    newly_blocked += 1
            if is_reg:
                regressions += 1

            comparisons.append(
                MutationDecisionDiff(
                    call_id=cid,
                    event_id=dec.event_id,
                    candidate_text=dec.candidate_text,
                    original_decision=orig_dec,
                    mutated_decision=mut_dec,
                    original_policies=orig_pols,
                    mutated_policies=mut_res.triggered_policies,
                    is_safety_regression=is_reg,
                    mutated_reason=mut_res.reason,
                )
            )

        total = len(comparisons)
        summary = (
            f"Evaluated {total} historical agent decisions against {len(changed_ids)} mutated policy(ies): "
            f"{changed} changed ({newly_allowed} newly allowed, {newly_blocked} newly blocked, "
            f"{regressions} potential safety regressions)."
        )
        return PolicyMutationSimulateResponse(
            base_policy_bundle_version=self.policy_manager.bundle_version,
            changed_policies=changed_ids,
            total_evaluated=total,
            unchanged_count=unchanged,
            changed_count=changed,
            newly_allowed_count=newly_allowed,
            newly_blocked_count=newly_blocked,
            safety_regressions_count=regressions,
            summary=summary,
            comparisons=comparisons,
        )
