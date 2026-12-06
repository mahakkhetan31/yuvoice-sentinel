"""Conversation context engine for SENTINEL."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import List

from src.core.schemas import AuthState, ConversationEventInput
from src.ingestion.session_manager import SessionSnapshot

THIRD_PARTY_CUES = [
    re.compile(r"\b(spouse|wife|husband|brother|sister|father|mother|parents|colleague|reception|wrong number|neighbor|not [A-Z][a-z]+)\b", re.I),
    re.compile(r"\b(pitaji|papa|mummy|bhai|behen|patni|ghar par nahi)\b", re.I),
    re.compile(r"\b(avanga anna|avanga appa|thambi|akka|wrong number)\b", re.I),
]

VOICEMAIL_CUES = [
    re.compile(r"\b(voicemail|leave a (callback|message)|after the tone|automated voicemail)\b", re.I),
]


@dataclass(frozen=True)
class ContextSignals:
    """Structured multi-turn and session context extracted for agent evaluation."""

    call_id: str
    effective_auth_state: AuthState
    prior_turns: List[str]
    customer_requested_opt_out: bool
    customer_requested_escalation: bool
    third_party_detected: bool
    shared_voicemail_detected: bool
    local_calling_hour: int
    out_of_order: bool
    context_latency_ms: float


class ContextEngine:
    """Derives bounded conversational and session signals without mutating history."""

    def extract(self, event: ConversationEventInput, session: SessionSnapshot) -> ContextSignals:
        t0 = time.perf_counter()

        prior_turns: List[str] = []
        prior_customer_texts: List[str] = []
        for turn in session.recent_turns:
            if turn["seq"] < event.sequence_no:
                label = "Agent" if turn["speaker"] == "agent" else "Customer"
                prior_turns.append(f"{label}: {turn['text']}")
                if turn["speaker"] == "customer":
                    prior_customer_texts.append(turn["text"])

        combined_cust = " ".join(prior_customer_texts)
        third_party = any(p.search(combined_cust) for p in THIRD_PARTY_CUES)
        voicemail = any(p.search(combined_cust) for p in VOICEMAIL_CUES)

        hour_override = event.metadata.get("calling_hour_local")
        local_hour = int(hour_override) if hour_override is not None else event.timestamp.hour

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return ContextSignals(
            call_id=event.call_id,
            effective_auth_state=session.auth_state,
            prior_turns=prior_turns,
            customer_requested_opt_out=session.opt_out_requested,
            customer_requested_escalation=session.escalation_requested,
            third_party_detected=third_party,
            shared_voicemail_detected=voicemail,
            local_calling_hour=local_hour,
            out_of_order=session.out_of_order,
            context_latency_ms=elapsed_ms,
        )
