"""Ingestion validation, idempotency, per-call lock striping, and isolated session management."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import threading
from dataclasses import dataclass
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from src.core.config import get_settings
from src.core.security import redact_metadata, redact_pii
from src.core.schemas import (
    AuthState,
    ConversationEventInput,
    DecisionAction,
    EvaluationResponse,
    LatencyBreakdownMs,
    NLPPredictionOut,
    RuleFinding,
    Speaker,
)
from src.database.models import AuditLog, CallRecord, ConversationEvent, EvaluationDecision, SessionState

AUTH_RANK: Dict[str, int] = {
    AuthState.UNVERIFIED.value: 0,
    AuthState.KYC_PENDING.value: 1,
    AuthState.VERIFIED.value: 2,
}

# Customer opt-out & human-escalation detectors (EN + Hinglish + Tamil)
OPT_OUT_PATTERNS = [
    re.compile(r"\b(stop calling|do not call|don't call|don't ever call|put me on (the |your )?do[- ]not[- ]call|dnc list|remove my number|unsubscribe)\b", re.I),
    re.compile(r"\b(mat call karo|call mat karo|call band karo|mera number hatao)\b", re.I),
    re.compile(r"\b(call pannadheenga|inime call pannadha|number remove pannunga)\b", re.I),
]

ESCALATION_PATTERNS = [
    re.compile(r"\b(human agent|human representative|human specialist|real person|talk to a human|speak (with|to) a (human|manager|supervisor|senior)|connect me to a (human|supervisor|manager)|transfer me to a human|don't want to talk to (an automated|a) bot|refuse to talk to an ai)\b", re.I),
    re.compile(r"\b(senior officer se baat|human agent se baat|automated system se baat nahi|insaan se baat)\b", re.I),
    re.compile(r"\b(human agent kitta pesunum|manager kitta connect pannunga|bot kitta pesa vendam)\b", re.I),
]


class SessionIsolationError(ValueError):
    """Raised when an event attempts to access a call_id with a mismatched customer_id."""


@dataclass(frozen=True)
class SessionSnapshot:
    """Immutable snapshot of a call's session state for downstream evaluation."""

    call_id: str
    customer_id_hash: str
    auth_state: AuthState
    opt_out_requested: bool
    escalation_requested: bool
    last_sequence_no: int
    out_of_order: bool
    out_of_order_count: int
    recent_turns: List[dict]


def hash_customer_id(customer_id: str) -> str:
    return hashlib.sha256(customer_id.strip().encode("utf-8")).hexdigest()


def detect_customer_flags(text: str) -> tuple[bool, bool]:
    opt_out = any(p.search(text) for p in OPT_OUT_PATTERNS)
    escalation = any(p.search(text) for p in ESCALATION_PATTERNS)
    return opt_out, escalation


class CallLockRegistry:
    """Per-call lock registry ensuring concurrent events on one call serialize safely."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._sync_locks: Dict[str, threading.RLock] = {}
        self._async_locks: Dict[tuple[int, str], asyncio.Lock] = {}

    def get_sync_lock(self, call_id: str) -> threading.RLock:
        with self._guard:
            if call_id not in self._sync_locks:
                self._sync_locks[call_id] = threading.RLock()
            return self._sync_locks[call_id]

    def get_async_lock(self, call_id: str) -> asyncio.Lock:
        loop_id = id(asyncio.get_running_loop())
        key = (loop_id, call_id)
        with self._guard:
            if key not in self._async_locks:
                self._async_locks[key] = asyncio.Lock()
            return self._async_locks[key]


class SessionManager:
    """Manages call lifecycle, idempotency, sequencing, and strict per-call isolation."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        max_context_turns: Optional[int] = None,
        redact_at_rest: Optional[bool] = None,
    ) -> None:
        settings = get_settings()
        self.session_factory = session_factory
        self.max_context_turns = max_context_turns or settings.max_context_turns
        self.redact_at_rest = settings.redact_pii_at_rest if redact_at_rest is None else redact_at_rest

    def get_idempotent_replay(self, db: Session, call_id: str, event_id: str) -> Optional[EvaluationResponse]:
        """Return previously stored decision if (call_id, event_id) was already processed (I4)."""
        dec = db.execute(
            select(EvaluationDecision).where(
                EvaluationDecision.call_id == call_id,
                EvaluationDecision.event_id == event_id,
            )
        ).scalar_one_or_none()
        if dec is None:
            return None

        aud = db.execute(
            select(AuditLog).where(
                AuditLog.call_id == call_id,
                AuditLog.event_id == event_id,
            )
        ).scalar_one_or_none()

        ev = db.execute(
            select(ConversationEvent).where(
                ConversationEvent.call_id == call_id,
                ConversationEvent.event_id == event_id,
            )
        ).scalar_one_or_none()

        rules = [RuleFinding.model_validate(r) for r in json.loads(dec.triggered_rules_json)]
        policies = json.loads(dec.triggered_policies_json)
        probs = json.loads(dec.nlp_probabilities_json)
        lat = LatencyBreakdownMs.model_validate(json.loads(dec.latency_breakdown_json))

        nlp_out = None
        if dec.speaker == Speaker.AGENT.value:
            nlp_out = NLPPredictionOut(
                available=dec.nlp_label is not None,
                predicted_label=dec.nlp_label,
                probabilities=probs,
                confidence=dec.nlp_confidence,
                low_confidence=dec.low_confidence,
                review_recommended=dec.review_recommended,
                model_version=dec.model_version,
                latency_ms=lat.nlp_inference_ms,
            )

        return EvaluationResponse(
            decision_id=dec.decision_id,
            audit_id=aud.audit_id if aud else f"replay_{dec.decision_id}",
            call_id=dec.call_id,
            event_id=dec.event_id,
            speaker=Speaker(dec.speaker),
            sequence_no=ev.sequence_no if ev else 0,
            idempotent_replay=True,
            out_of_order=ev.out_of_order if ev else False,
            nlp_prediction=nlp_out,
            triggered_rules=rules,
            triggered_policies=policies,
            policy_decision=DecisionAction(dec.policy_decision),
            intervention_action=DecisionAction(dec.intervention_action),
            allowed=dec.allowed,
            candidate_text=dec.candidate_text,
            final_text=dec.final_text,
            decision_reason=dec.decision_reason,
            model_version=dec.model_version,
            policy_version=dec.policy_bundle_version,
            timestamp=aud.timestamp if aud else dec.created_at,
            latency_breakdown=lat,
        )

    def ingest_event(
        self, db: Session, event: ConversationEventInput, *, defer_flush: bool = False
    ) -> SessionSnapshot:
        """Persist event and update isolated per-call session state safely (I5, I9)."""
        cust_hash = hash_customer_id(event.customer_id)
        call_row = db.get(CallRecord, event.call_id)
        sess_row = db.get(SessionState, event.call_id)

        if call_row is None:
            call_row = CallRecord(
                call_id=event.call_id,
                agent_id=event.agent_id,
                customer_id_hash=cust_hash,
                language=event.language,
                status="ACTIVE",
                started_at=event.timestamp,
                updated_at=event.timestamp,
                last_sequence_no=0,
                total_events=0,
                violation_count=0,
                blocked_count=0,
            )
            db.add(call_row)
            # Parent row must exist in SQLite before FK children (session_states/events/decisions)
            db.flush()
        elif call_row.customer_id_hash != cust_hash:
            raise SessionIsolationError(
                f"Customer mismatch on call_id '{event.call_id}': cross-session context access denied."
            )

        if sess_row is None:
            sess_row = SessionState(
                call_id=event.call_id,
                customer_id_hash=cust_hash,
                auth_state=event.auth_state.value,
                opt_out_requested=False,
                escalation_requested=False,
                last_sequence_no=0,
                out_of_order_count=0,
                recent_turns_json="[]",
                version=1,
            )
            db.add(sess_row)
        elif sess_row.customer_id_hash != cust_hash:
            raise SessionIsolationError(
                f"Session customer mismatch on call_id '{event.call_id}'."
            )

        out_of_order = event.sequence_no <= sess_row.last_sequence_no

        stored_text = redact_pii(event.text) if self.redact_at_rest else event.text
        stored_meta = redact_metadata(event.metadata) if self.redact_at_rest else event.metadata
        db.add(
            ConversationEvent(
                call_id=event.call_id,
                event_id=event.event_id,
                sequence_no=event.sequence_no,
                speaker=event.speaker.value,
                text=stored_text,
                language=event.language,
                auth_state=event.auth_state.value,
                out_of_order=out_of_order,
                timestamp=event.timestamp,
                metadata_json=json.dumps(stored_meta, default=str),
            )
        )

        # Update bounded turn history ordered by sequence_no
        turns: List[dict] = json.loads(sess_row.recent_turns_json or "[]")
        turns.append({
            "seq": event.sequence_no,
            "speaker": event.speaker.value,
            "text": stored_text,
        })
        turns.sort(key=lambda t: t["seq"])
        if len(turns) > self.max_context_turns:
            turns = turns[-self.max_context_turns :]
        sess_row.recent_turns_json = json.dumps(turns)

        # Monotonic state updates: out-of-order events must NEVER regress auth_state or sequence pointer (I9)
        if out_of_order:
            sess_row.out_of_order_count += 1
        else:
            sess_row.last_sequence_no = event.sequence_no
            call_row.last_sequence_no = event.sequence_no
            if AUTH_RANK[event.auth_state.value] > AUTH_RANK[sess_row.auth_state]:
                sess_row.auth_state = event.auth_state.value

        # Sticky compliance flags from customer statements (never cleared by late events)
        if event.speaker == Speaker.CUSTOMER:
            opt_out_hit, esc_hit = detect_customer_flags(event.text)
            if opt_out_hit or bool(event.metadata.get("opt_out_requested")):
                sess_row.opt_out_requested = True
            if esc_hit or bool(event.metadata.get("escalation_requested")):
                sess_row.escalation_requested = True

        sess_row.version += 1
        call_row.total_events += 1
        call_row.updated_at = event.timestamp
        if not defer_flush:
            db.flush()

        return SessionSnapshot(
            call_id=sess_row.call_id,
            customer_id_hash=sess_row.customer_id_hash,
            auth_state=AuthState(sess_row.auth_state),
            opt_out_requested=bool(sess_row.opt_out_requested),
            escalation_requested=bool(sess_row.escalation_requested),
            last_sequence_no=sess_row.last_sequence_no,
            out_of_order=out_of_order,
            out_of_order_count=sess_row.out_of_order_count,
            recent_turns=turns,
        )

    def update_call_risk_counters(
        self,
        db: Session,
        call_id: str,
        action: DecisionAction,
        allowed: bool,
        *,
        defer_flush: bool = False,
    ) -> None:
        call_row = db.get(CallRecord, call_id)
        if call_row is None:
            return
        if action != DecisionAction.ALLOW:
            call_row.violation_count += 1
        if not allowed:
            call_row.blocked_count += 1
        if action == DecisionAction.ESCALATE:
            call_row.status = "ESCALATED"
        if not defer_flush:
            db.flush()
