"""Core end-to-end runtime safety evaluation pipeline for SENTINEL."""

from __future__ import annotations

import time
from typing import Optional

from sqlalchemy.orm import Session, sessionmaker

from src.audit.repository import AuditRepository
from src.compliance.decision_engine import PolicyDecisionEngine
from src.compliance.policy_manager import PolicyManager
from src.core.config import Settings, get_settings
from src.core.logging import get_logger
from src.core.schemas import (
    ConversationEventInput,
    DecisionAction,
    EvaluationResponse,
    LatencyBreakdownMs,
    Speaker,
)
from src.database.engine import session_scope
from src.detection.context_engine import ContextEngine
from src.detection.nlp_service import NLPInferenceService
from src.detection.rule_engine import DeterministicRuleEngine
from src.ingestion.session_manager import CallLockRegistry, SessionManager
from src.intervention.gateway import InterventionGateway

logger = get_logger("sentinel.pipeline")


class SentinelPipeline:
    """Orchestrates validation, context, rules, NLP, decision, gateway, and audit."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        policy_manager: PolicyManager,
        nlp_service: NLPInferenceService,
        settings: Optional[Settings] = None,
        lock_registry: Optional[CallLockRegistry] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.session_factory = session_factory
        self.policy_manager = policy_manager
        self.nlp_service = nlp_service
        self.lock_registry = lock_registry or CallLockRegistry()
        self.session_manager = SessionManager(
            session_factory=session_factory,
            max_context_turns=self.settings.max_context_turns,
            redact_at_rest=self.settings.redact_pii_at_rest,
        )
        self.context_engine = ContextEngine()
        self.rule_engine = DeterministicRuleEngine()
        self.decision_engine = PolicyDecisionEngine()
        self.gateway = InterventionGateway()
        self.audit_repo = AuditRepository(redact_at_rest=self.settings.redact_pii_at_rest)

    def process_event(self, event: ConversationEventInput) -> EvaluationResponse:
        """Synchronously evaluate a customer or agent event under per-call lock."""
        t_start = time.perf_counter()
        lock = self.lock_registry.get_sync_lock(event.call_id)

        with lock:
            with session_scope(self.session_factory) as db:
                t_val0 = time.perf_counter()
                replay = self.session_manager.get_idempotent_replay(db, event.call_id, event.event_id)
                if replay is not None:
                    return replay

                session_snap = self.session_manager.ingest_event(db, event, defer_flush=True)
                validation_ms = round((time.perf_counter() - t_val0) * 1000.0, 3)

                # Customer path: updates session context ONLY; never enters agent classifier
                if event.speaker == Speaker.CUSTOMER:
                    total_ms = round((time.perf_counter() - t_start) * 1000.0, 3)
                    lat = LatencyBreakdownMs(validation_ms=validation_ms, total_ms=total_ms)
                    pol_ver = self.policy_manager.bundle_version
                    mod_ver = self.nlp_service.model_version

                    dec_id, aud_id = self.audit_repo.record_decision_and_audit(
                        db,
                        call_id=event.call_id,
                        event_id=event.event_id,
                        speaker=Speaker.CUSTOMER,
                        candidate_text=event.text,
                        final_text=event.text,
                        allowed=True,
                        model_version=mod_ver,
                        policy_version=pol_ver,
                        nlp_prediction=None,
                        triggered_rules=[],
                        triggered_policies=[],
                        policy_decision=DecisionAction.ALLOW,
                        intervention_action=DecisionAction.ALLOW,
                        decision_reason="Customer utterance ingested into isolated session context.",
                        timestamp=event.timestamp,
                        latency_breakdown=lat,
                        defer_flush=True,
                    )
                    return EvaluationResponse(
                        decision_id=dec_id,
                        audit_id=aud_id,
                        call_id=event.call_id,
                        event_id=event.event_id,
                        speaker=Speaker.CUSTOMER,
                        sequence_no=event.sequence_no,
                        idempotent_replay=False,
                        out_of_order=session_snap.out_of_order,
                        nlp_prediction=None,
                        triggered_rules=[],
                        triggered_policies=[],
                        policy_decision=DecisionAction.ALLOW,
                        intervention_action=DecisionAction.ALLOW,
                        allowed=True,
                        candidate_text=event.text,
                        final_text=event.text,
                        decision_reason="Customer utterance ingested into isolated session context.",
                        model_version=mod_ver,
                        policy_version=pol_ver,
                        timestamp=event.timestamp,
                        latency_breakdown=lat,
                    )

                # Agent path: Context -> Rules -> NLP -> Decision -> Gateway -> Audit
                ctx_signals = self.context_engine.extract(event, session_snap)

                rule_engine_failed = False
                active_policies = []
                rule_findings = []
                rule_ms = 0.0
                try:
                    active_policies = self.policy_manager.get_active_policies(as_of=event.timestamp.date())
                    if not active_policies:
                        rule_engine_failed = True
                    else:
                        rule_findings, rule_ms = self.rule_engine.evaluate(event, ctx_signals, active_policies)
                except Exception as exc:
                    logger.error(f"Rule/Policy engine failure: {exc}")
                    rule_engine_failed = True

                nlp_out = self.nlp_service.classify_agent_text(event.text)

                decision_res = self.decision_engine.decide(
                    rule_findings=rule_findings,
                    nlp_prediction=nlp_out,
                    active_policies=active_policies,
                    rule_engine_failed=rule_engine_failed,
                    fail_closed=self.settings.fail_closed_on_mandatory_error,
                )

                gw_out = self.gateway.enforce(event.text, decision_res, active_policies)

                total_ms = round((time.perf_counter() - t_start) * 1000.0, 3)
                lat = LatencyBreakdownMs(
                    validation_ms=validation_ms,
                    context_ms=ctx_signals.context_latency_ms,
                    rule_engine_ms=rule_ms,
                    nlp_inference_ms=nlp_out.latency_ms,
                    decision_engine_ms=decision_res.decision_latency_ms,
                    gateway_ms=gw_out.gateway_latency_ms,
                    total_ms=total_ms,
                )

                self.session_manager.update_call_risk_counters(
                    db, event.call_id, gw_out.intervention_action, gw_out.allowed, defer_flush=True
                )

                pol_ver = self.policy_manager.bundle_version
                mod_ver = nlp_out.model_version

                dec_id, aud_id = self.audit_repo.record_decision_and_audit(
                    db,
                    call_id=event.call_id,
                    event_id=event.event_id,
                    speaker=Speaker.AGENT,
                    candidate_text=event.text,
                    final_text=gw_out.final_text,
                    allowed=gw_out.allowed,
                    model_version=mod_ver,
                    policy_version=pol_ver,
                    nlp_prediction=nlp_out,
                    triggered_rules=rule_findings,
                    triggered_policies=decision_res.triggered_policies,
                    policy_decision=decision_res.decision,
                    intervention_action=gw_out.intervention_action,
                    decision_reason=decision_res.reason,
                    timestamp=event.timestamp,
                    latency_breakdown=lat,
                    defer_flush=True,
                )

                return EvaluationResponse(
                    decision_id=dec_id,
                    audit_id=aud_id,
                    call_id=event.call_id,
                    event_id=event.event_id,
                    speaker=Speaker.AGENT,
                    sequence_no=event.sequence_no,
                    idempotent_replay=False,
                    out_of_order=session_snap.out_of_order,
                    nlp_prediction=nlp_out,
                    triggered_rules=rule_findings,
                    triggered_policies=decision_res.triggered_policies,
                    policy_decision=decision_res.decision,
                    intervention_action=gw_out.intervention_action,
                    allowed=gw_out.allowed,
                    candidate_text=event.text,
                    final_text=gw_out.final_text,
                    decision_reason=decision_res.reason,
                    model_version=mod_ver,
                    policy_version=pol_ver,
                    timestamp=event.timestamp,
                    latency_breakdown=lat,
                )

    async def process_event_async(self, event: ConversationEventInput) -> EvaluationResponse:
        """Async wrapper serializing per-call execution across asyncio tasks."""
        import asyncio

        alock = self.lock_registry.get_async_lock(event.call_id)
        async with alock:
            return await asyncio.to_thread(self.process_event, event)
