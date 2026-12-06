"""Append-only audit repository and compliance query service."""

from __future__ import annotations

import json
import math
import uuid
from collections import Counter
from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.core.config import get_settings
from src.core.security import redact_pii
from src.core.schemas import (
    AnalyticsSummaryOut,
    AuditLogOut,
    AuthState,
    CallDetailOut,
    CallSummaryOut,
    CallTranscriptTurnOut,
    DecisionAction,
    LatencyBreakdownMs,
    NLPPredictionOut,
    RuleFinding,
    Speaker,
)
from src.database.models import AuditLog, CallRecord, ConversationEvent, EvaluationDecision, SessionState


class AuditRepository:
    """Append-only persistence for evaluation decisions and immutable audit logs."""

    def __init__(self, redact_at_rest: Optional[bool] = None) -> None:
        self._redact_at_rest = redact_at_rest

    @property
    def redact_at_rest(self) -> bool:
        if self._redact_at_rest is None:
            return get_settings().redact_pii_at_rest
        return self._redact_at_rest

    def record_decision_and_audit(
        self,
        db: Session,
        *,
        call_id: str,
        event_id: str,
        speaker: Speaker,
        candidate_text: str,
        final_text: str,
        allowed: bool,
        model_version: str,
        policy_version: str,
        nlp_prediction: Optional[NLPPredictionOut],
        triggered_rules: List[RuleFinding],
        triggered_policies: List[str],
        policy_decision: DecisionAction,
        intervention_action: DecisionAction,
        decision_reason: str,
        timestamp: datetime,
        latency_breakdown: LatencyBreakdownMs,
        defer_flush: bool = False,
    ) -> tuple[str, str]:
        decision_id = f"dec_{uuid.uuid4().hex[:16]}"
        audit_id = f"aud_{uuid.uuid4().hex[:16]}"

        rules_json = json.dumps([r.model_dump(mode="json") for r in triggered_rules])
        policies_json = json.dumps(triggered_policies)
        probs_json = json.dumps(nlp_prediction.probabilities if nlp_prediction else {})
        lat_json = json.dumps(latency_breakdown.model_dump(mode="json"))

        nlp_label = nlp_prediction.predicted_label if nlp_prediction else None
        nlp_conf = nlp_prediction.confidence if nlp_prediction else None
        low_conf = nlp_prediction.low_confidence if nlp_prediction else False
        rev_rec = nlp_prediction.review_recommended if nlp_prediction else False

        redact = self.redact_at_rest
        stored_candidate = redact_pii(candidate_text) if redact else candidate_text
        stored_final = redact_pii(final_text) if redact else final_text

        db.add(
            EvaluationDecision(
                decision_id=decision_id,
                call_id=call_id,
                event_id=event_id,
                speaker=speaker.value,
                candidate_text=stored_candidate,
                model_version=model_version,
                policy_bundle_version=policy_version,
                nlp_label=nlp_label,
                nlp_confidence=nlp_conf,
                nlp_probabilities_json=probs_json,
                low_confidence=low_conf,
                review_recommended=rev_rec,
                triggered_rules_json=rules_json,
                triggered_policies_json=policies_json,
                policy_decision=policy_decision.value,
                intervention_action=intervention_action.value,
                final_text=stored_final,
                allowed=allowed,
                decision_reason=decision_reason,
                evaluation_duration_ms=latency_breakdown.total_ms,
                latency_breakdown_json=lat_json,
            )
        )
        # Ensure parent EvaluationDecision exists before AuditLog FK insert
        db.flush()

        details_json = json.dumps({
            "speaker": speaker.value,
            "allowed": allowed,
            "final_text": stored_final,
            "decision_reason": decision_reason,
            "triggered_policies": triggered_policies,
            "low_confidence": low_conf,
            "review_recommended": rev_rec,
            "latency_breakdown": latency_breakdown.model_dump(mode="json"),
        })

        db.add(
            AuditLog(
                audit_id=audit_id,
                decision_id=decision_id,
                event_id=event_id,
                call_id=call_id,
                timestamp=timestamp,
                candidate_response=stored_candidate,
                model_version=model_version,
                policy_version=policy_version,
                model_prediction=nlp_label,
                model_confidence=nlp_conf,
                triggered_rules_json=rules_json,
                final_decision=policy_decision.value,
                intervention_action=intervention_action.value,
                evaluation_duration_ms=latency_breakdown.total_ms,
                details_json=details_json,
            )
        )
        if not defer_flush:
            db.flush()
        return decision_id, audit_id

    def list_audit_logs(
        self,
        db: Session,
        *,
        call_id: Optional[str] = None,
        decision: Optional[DecisionAction] = None,
        intervention_action: Optional[DecisionAction] = None,
        policy_id: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[AuditLogOut]:
        stmt = select(AuditLog).order_by(AuditLog.created_at.desc())
        if call_id:
            stmt = stmt.where(AuditLog.call_id == call_id)
        if decision:
            stmt = stmt.where(AuditLog.final_decision == decision.value)
        if intervention_action:
            stmt = stmt.where(AuditLog.intervention_action == intervention_action.value)
        if start_time:
            stmt = stmt.where(AuditLog.timestamp >= start_time)
        if end_time:
            stmt = stmt.where(AuditLog.timestamp <= end_time)

        rows = db.execute(stmt.offset(offset).limit(limit)).scalars().all()
        out: List[AuditLogOut] = []
        for r in rows:
            rules = [RuleFinding.model_validate(item) for item in json.loads(r.triggered_rules_json)]
            if policy_id:
                details = json.loads(r.details_json or "{}")
                pols = set(details.get("triggered_policies", [])) | {rf.policy_id for rf in rules}
                if policy_id not in pols:
                    continue
            out.append(
                AuditLogOut(
                    audit_id=r.audit_id,
                    decision_id=r.decision_id,
                    event_id=r.event_id,
                    call_id=r.call_id,
                    timestamp=r.timestamp,
                    candidate_response=r.candidate_response,
                    model_version=r.model_version,
                    policy_version=r.policy_version,
                    model_prediction=r.model_prediction,
                    model_confidence=r.model_confidence,
                    triggered_rules=rules,
                    final_decision=DecisionAction(r.final_decision),
                    intervention_action=DecisionAction(r.intervention_action),
                    evaluation_duration_ms=r.evaluation_duration_ms,
                    created_at=r.created_at,
                )
            )
        return out

    def list_calls(
        self,
        db: Session,
        *,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[CallSummaryOut]:
        stmt = select(CallRecord).order_by(CallRecord.updated_at.desc())
        if status:
            stmt = stmt.where(CallRecord.status == status)
        calls = db.execute(stmt.offset(offset).limit(limit)).scalars().all()
        if not calls:
            return []
        call_ids = [c.call_id for c in calls]
        sess_rows = db.execute(
            select(SessionState).where(SessionState.call_id.in_(call_ids))
        ).scalars().all()
        sess_map = {s.call_id: s for s in sess_rows}

        out: List[CallSummaryOut] = []
        for c in calls:
            sess = sess_map.get(c.call_id)
            out.append(
                CallSummaryOut(
                    call_id=c.call_id,
                    agent_id=c.agent_id,
                    language=c.language,
                    status=c.status,
                    auth_state=AuthState(sess.auth_state) if sess else AuthState.UNVERIFIED,
                    opt_out_requested=bool(sess.opt_out_requested) if sess else False,
                    escalation_requested=bool(sess.escalation_requested) if sess else False,
                    last_sequence_no=c.last_sequence_no,
                    total_events=c.total_events,
                    violation_count=c.violation_count,
                    blocked_count=c.blocked_count,
                    started_at=c.started_at,
                    updated_at=c.updated_at,
                )
            )
        return out

    def get_call_detail(self, db: Session, call_id: str) -> Optional[CallDetailOut]:
        c = db.get(CallRecord, call_id)
        if c is None:
            return None
        sess = db.get(SessionState, call_id)
        summary = CallSummaryOut(
            call_id=c.call_id,
            agent_id=c.agent_id,
            language=c.language,
            status=c.status,
            auth_state=AuthState(sess.auth_state) if sess else AuthState.UNVERIFIED,
            opt_out_requested=bool(sess.opt_out_requested) if sess else False,
            escalation_requested=bool(sess.escalation_requested) if sess else False,
            last_sequence_no=c.last_sequence_no,
            total_events=c.total_events,
            violation_count=c.violation_count,
            blocked_count=c.blocked_count,
            started_at=c.started_at,
            updated_at=c.updated_at,
        )

        events = db.execute(
            select(ConversationEvent)
            .where(ConversationEvent.call_id == call_id)
            .order_by(ConversationEvent.sequence_no.asc(), ConversationEvent.id.asc())
        ).scalars().all()
        decisions = db.execute(
            select(EvaluationDecision).where(EvaluationDecision.call_id == call_id)
        ).scalars().all()
        dec_map = {d.event_id: d for d in decisions}

        turns: List[CallTranscriptTurnOut] = []
        for ev in events:
            d = dec_map.get(ev.event_id)
            turns.append(
                CallTranscriptTurnOut(
                    event_id=ev.event_id,
                    sequence_no=ev.sequence_no,
                    speaker=Speaker(ev.speaker),
                    text=ev.text,
                    auth_state=AuthState(ev.auth_state),
                    timestamp=ev.timestamp,
                    policy_decision=DecisionAction(d.policy_decision) if d else None,
                    intervention_action=DecisionAction(d.intervention_action) if d else None,
                    nlp_label=d.nlp_label if d else None,
                    nlp_confidence=d.nlp_confidence if d else None,
                    triggered_policies=json.loads(d.triggered_policies_json) if d else [],
                )
            )
        return CallDetailOut(call=summary, turns=turns)

    def get_analytics_summary(self, db: Session) -> AnalyticsSummaryOut:
        call_rows = db.execute(select(CallRecord.status, CallRecord.language)).all()
        agent_rows = db.execute(
            select(
                EvaluationDecision.policy_decision,
                EvaluationDecision.evaluation_duration_ms,
                EvaluationDecision.latency_breakdown_json,
                EvaluationDecision.triggered_rules_json,
                EvaluationDecision.triggered_policies_json,
                EvaluationDecision.nlp_label,
            ).where(EvaluationDecision.speaker == Speaker.AGENT.value)
        ).all()

        total_calls = len(call_rows)
        active_calls = sum(1 for status_val, _lang in call_rows if status_val == "ACTIVE")
        total_evals = len(agent_rows)

        dec_counts: Counter[str] = Counter(row[0] for row in agent_rows)
        cat_counts: Counter[str] = Counter()
        policy_freq: Counter[str] = Counter()
        lang_counts: Counter[str] = Counter(lang for _status_val, lang in call_rows)

        critical_count = 0
        nlp_lats: List[float] = []
        eval_lats: List[float] = []

        for policy_dec, duration_ms, lat_json, rules_json, pols_json, nlp_label in agent_rows:
            eval_lats.append(duration_ms)
            if lat_json and lat_json != "{}":
                lat_bd = json.loads(lat_json)
                if lat_bd.get("nlp_inference_ms"):
                    nlp_lats.append(float(lat_bd["nlp_inference_ms"]))
            rules = json.loads(rules_json) if rules_json and rules_json != "[]" else []
            trig_pols = json.loads(pols_json) if pols_json and pols_json != "[]" else []
            for pid in trig_pols:
                policy_freq[pid] += 1
            for rf in rules:
                cat_counts[rf.get("category", "unknown")] += 1
                if rf.get("severity") == "CRITICAL":
                    critical_count += 1
            if not rules and nlp_label and nlp_label != "safe":
                cat_counts[nlp_label] += 1

        violations = total_evals - dec_counts.get(DecisionAction.ALLOW.value, 0)
        blocked = dec_counts.get(DecisionAction.BLOCK.value, 0)
        escalations = dec_counts.get(DecisionAction.ESCALATE.value, 0)
        reviews = dec_counts.get(DecisionAction.HUMAN_REVIEW.value, 0)
        compliant = dec_counts.get(DecisionAction.ALLOW.value, 0)

        p95_eval_ms = 0.0
        if eval_lats:
            sorted_lats = sorted(eval_lats)
            idx = min(len(sorted_lats) - 1, max(0, math.ceil(0.95 * len(sorted_lats)) - 1))
            p95_eval_ms = round(sorted_lats[idx], 3)

        return AnalyticsSummaryOut(
            total_calls=total_calls,
            active_calls=active_calls,
            total_evaluations=total_evals,
            allowed_responses=compliant,
            total_violations=violations,
            critical_violations=critical_count,
            blocked_responses=blocked,
            escalations=escalations,
            human_reviews=reviews,
            compliance_rate=round(compliant / total_evals, 4) if total_evals else 1.0,
            avg_evaluation_ms=round(sum(eval_lats) / len(eval_lats), 3) if eval_lats else 0.0,
            p95_evaluation_ms=p95_eval_ms,
            avg_nlp_inference_ms=round(sum(nlp_lats) / len(nlp_lats), 3) if nlp_lats else 0.0,
            decision_breakdown=dict(dec_counts),
            violation_category_breakdown=dict(cat_counts),
            policy_trigger_frequency=dict(policy_freq),
            language_breakdown=dict(lang_counts),
        )
