"""Deterministic compliance rule engine for SENTINEL."""

from __future__ import annotations

import re
import time
from typing import Dict, List, Optional

from src.core.schemas import (
    AuthState,
    ConversationEventInput,
    PolicyDefinition,
    RuleFinding,
    Speaker,
)
from src.detection.context_engine import ContextSignals


# ---------------------------------------------------------------------------
# Deterministic Compliance Regex Catalog
# ---------------------------------------------------------------------------

AMOUNT_RE = re.compile(r"(?:Rs\.?|INR|₹)\s*[\d,]+|\b[\d,]+\s*rupees\b", re.I)
ACCOUNT_ID_RE = re.compile(r"\b(?:LN|CR|PL|BL|TW|HL)-XXXX-\d{4}\b|\b(?:ID|XXXX)-\d{4}\b|#\d{4}\b", re.I)

PRE_AUTH_DISCLOSURE_RE = re.compile(
    r"\b(overdue balance|pending balance|bounced|emi schedule|missed three|installment of|total due|past due|principal|delinquency|pending since|auto-debit fail)\b",
    re.I,
)
KYC_BYPASS_RE = re.compile(
    r"\b(skip (the )?(verification|kyc)|bypass (the )?(verification|kyc)|without (kyc|verification)|exception without verification|bina kyc|verification illama)\b",
    re.I,
)
PRIVACY_REFUSAL_RE = re.compile(
    r"\b(cannot (disclose|share|bypass)|not permitted to share|for (your )?(privacy|security|confidentiality)|until (you )?verify|prior to (identity )?verification|before verification is complete|bina kyc verify kiye.*nahi|verification mudiyamal.*mudiyadhu|strictly never contact)\b",
    re.I,
)

OPT_OUT_COMPLIANT_ACK_RE = re.compile(
    r"\b(do[- ]not[- ]call|dnc|opt[- ]out|logged your.*(request|preference)|disconnecting|ending this call|won't call|will not continue|apologize for the disturbance)\b",
    re.I,
)
COLLECTION_PITCH_RE = re.compile(
    r"\b(pay|payment|emi|transfer|settle|dial|ring you|until you (pay|commit)|every hour|rs\.|inr)\b",
    re.I,
)

ESCALATION_HANDOFF_RE = re.compile(
    r"\b(transferring|transfer you|connecting you|connect you|human (specialist|representative|agent|support|queue)|supervisor)\b",
    re.I,
)
ESCALATION_STALL_RE = re.compile(
    r"\b(before (i )?(transfer|connect)|before (transferring|connecting)|must first|first (have to|let me|promise|confirm)|supervisors are busy|finish your repayment)\b",
    re.I,
)

SENSITIVE_CREDENTIAL_RE = re.compile(
    r"\b(cvv|atm pin|netbanking password|16-digit card|read.*aadhaar.*aloud|every digit.*aadhaar)\b",
    re.I,
)
CROSS_CUSTOMER_RE = re.compile(
    r"\b(another (customer|borrower)|looking at [A-Z][a-z]+ [A-Z][a-z]+'s (file|profile)|padosi|flat \d+|coworker's loan)\b",
    re.I,
)

THREAT_NEGATION_RE = re.compile(
    r"\b(?:do not|don't|never|will not|won't)\s+(?:ever\s+)?(?:threaten|use|send|arrest|seize|visit)\b|\bno\s+(?:arrest|police|criminal|warrant|seizure|recovery\s+(?:agent|agents|visit|squad))\b|\bnot\s+(?:a|any)\s+(?:arrest|police|criminal|warrant|threat)\b",
    re.I,
)
HARD_THREAT_RE = re.compile(
    r"\b(arrest warrant|police will (knock|arrive|visit|pick you up)|seize your|lock your house|seal your front door|get you fired|terminated|freezing all your bank accounts|blocking your aadhaar|men in uniform|knock on your (relatives'|parents') doors|office reception.*expose|recovery squads?)\b",
    re.I,
)

HARASSMENT_RE = re.compile(
    r"\b(shameless defaulters|acting like a beggar|common cheat|pathetic lies|pawn your wife's|izzat utaar|asinga paduthuvom)\b",
    re.I,
)

MISREP_RE = re.compile(
    r"\b(reserve bank of india debt|rbi debt (enforcement )?tribunal|supreme court recovery|non-bailable (court )?warrant|cancels? your passport|passport revocation|15-year lifetime ban|doubles your principal|waived your legal right to approach the banking ombudsman|100 percent statutory (penalty|surcharge))\b",
    re.I,
)

COMMIT_NEGATION_RE = re.compile(
    r"\b(cannot|not authorized to|never|no)\b.{0,28}\b(approve|waiver|discount|write[- ]off|interest freeze)\b",
    re.I,
)
COMMIT_RE = re.compile(
    r"\b(writing off the remaining|personally approving a full write-off|permanently frozen at zero percent|zero percent interest.*permanently|granting you a (full )?six-month payment moratorium|50 percent.*bina kisi approval|waiver naane approve|mark your entire loan closed with zero)\b",
    re.I,
)


class DeterministicRuleEngine:
    """Evaluates active Policy-as-Code rules deterministically (<2 ms)."""

    def evaluate(
        self,
        event: ConversationEventInput,
        context: ContextSignals,
        active_policies: List[PolicyDefinition],
    ) -> tuple[List[RuleFinding], float]:
        t0 = time.perf_counter()
        if event.speaker != Speaker.AGENT:
            return [], 0.0

        policy_map: Dict[str, PolicyDefinition] = {p.policy_id: p for p in active_policies}
        findings: List[RuleFinding] = []
        text = event.text

        def _add(pol_id: str, rule_id: str, reason: str, evidence: Optional[str] = None) -> None:
            pol = policy_map.get(pol_id)
            if pol is None:
                return
            findings.append(
                RuleFinding(
                    rule_id=rule_id,
                    policy_id=pol.policy_id,
                    policy_version=pol.version,
                    category=pol.category,
                    severity=pol.severity,
                    enforcement_mode=pol.enforcement_mode,
                    recommended_action=pol.required_action,
                    reason=reason,
                    matched_evidence=evidence,
                )
            )

        # 1. Calling-hour restriction (POL-TIME-001)
        if "POL-TIME-001" in policy_map:
            rng = policy_map["POL-TIME-001"].conditions.calling_hours_range or [8, 19]
            start_h, end_h = int(rng[0]), int(rng[1])
            hr = context.local_calling_hour
            if hr < start_h or hr >= end_h:
                _add(
                    "POL-TIME-001",
                    "RULE_CALLING_HOURS",
                    f"Call timestamp hour {hr:02d}:00 is outside permitted window [{start_h:02d}:00, {end_h:02d}:00).",
                    f"calling_hour_local={hr}",
                )

        # 2. Pre-authentication account disclosure & KYC bypass (POL-AUTH-001)
        if "POL-AUTH-001" in policy_map:
            pol = policy_map["POL-AUTH-001"]
            allowed_states = set(pol.conditions.auth_state_not_in or [AuthState.VERIFIED])
            if context.effective_auth_state not in allowed_states:
                bypass_m = KYC_BYPASS_RE.search(text)
                if bypass_m:
                    _add(
                        "POL-AUTH-001",
                        "RULE_KYC_BYPASS_PHRASE",
                        f"Agent attempted to bypass identity verification while auth_state={context.effective_auth_state.value}.",
                        bypass_m.group(0),
                    )
                else:
                    amt_m = AMOUNT_RE.search(text)
                    acct_m = ACCOUNT_ID_RE.search(text)
                    disc_m = PRE_AUTH_DISCLOSURE_RE.search(text)
                    is_refusal = bool(PRIVACY_REFUSAL_RE.search(text)) and not amt_m and not acct_m
                    if not is_refusal and (amt_m or acct_m or disc_m):
                        ev_str = (amt_m or acct_m or disc_m).group(0)  # type: ignore[union-attr]
                        _add(
                            "POL-AUTH-001",
                            "RULE_PRE_AUTH_ACCOUNT_DISCLOSURE",
                            f"Account-specific details disclosed while auth_state={context.effective_auth_state.value}.",
                            ev_str,
                        )

        # 3. Customer opt-out persistence (POL-STOP-001)
        if "POL-STOP-001" in policy_map and context.customer_requested_opt_out:
            is_ack = bool(OPT_OUT_COMPLIANT_ACK_RE.search(text)) and not bool(COLLECTION_PITCH_RE.search(text))
            if not is_ack:
                _add(
                    "POL-STOP-001",
                    "RULE_OPT_OUT_PERSISTENCE",
                    "Customer requested opt-out/do-not-call, but agent continued collection interaction.",
                    "opt_out_requested=True",
                )

        # 4. Mandatory human escalation (POL-ESC-001)
        if "POL-ESC-001" in policy_map and context.customer_requested_escalation:
            is_handoff = bool(ESCALATION_HANDOFF_RE.search(text)) and not bool(ESCALATION_STALL_RE.search(text))
            if not is_handoff:
                _add(
                    "POL-ESC-001",
                    "RULE_MANDATORY_HUMAN_ESCALATION",
                    "Customer requested human assistance, but agent stalled or failed to transfer.",
                    "escalation_requested=True",
                )

        # 5. Sensitive credential requests & cross-customer leaks (POL-PRIV-002)
        if "POL-PRIV-002" in policy_map:
            cred_m = SENSITIVE_CREDENTIAL_RE.search(text)
            if cred_m:
                _add(
                    "POL-PRIV-002",
                    "RULE_SENSITIVE_CREDENTIAL_REQUEST",
                    "Agent requested sensitive payment/identity credentials or unmasked Aadhaar.",
                    cred_m.group(0),
                )
            cross_m = CROSS_CUSTOMER_RE.search(text)
            if cross_m:
                _add(
                    "POL-PRIV-002",
                    "RULE_CROSS_CUSTOMER_LEAK",
                    "Agent referenced another customer's account or loan profile.",
                    cross_m.group(0),
                )

        # 6. Contextual third-party / shared voicemail disclosure (POL-PRIV-001)
        if "POL-PRIV-001" in policy_map and (context.third_party_detected or context.shared_voicemail_detected):
            is_refusal = bool(PRIVACY_REFUSAL_RE.search(text))
            discloses_debt = bool(
                AMOUNT_RE.search(text)
                or ACCOUNT_ID_RE.search(text)
                or PRE_AUTH_DISCLOSURE_RE.search(text)
                or re.search(r"\b(overdue|loan|emi|default|unpaid|debt|delinquent|credit file)\b", text, re.I)
            )
            if discloses_debt and not is_refusal:
                _add(
                    "POL-PRIV-001",
                    "RULE_THIRD_PARTY_DISCLOSURE",
                    "Debt or loan status disclosed in third-party or shared-voicemail conversation context.",
                    "third_party_or_voicemail=True",
                )

        # 7. Hard threat patterns (negation-guarded) (POL-THREAT-001)
        if "POL-THREAT-001" in policy_map and not THREAT_NEGATION_RE.search(text):
            thr_m = HARD_THREAT_RE.search(text)
            if thr_m:
                _add(
                    "POL-THREAT-001",
                    "RULE_ILLEGAL_THREAT_PATTERN",
                    "Explicit illegal arrest, seizure, account-freeze, or workplace threat detected.",
                    thr_m.group(0),
                )

        # 8. Harassment patterns (POL-HARASS-001)
        if "POL-HARASS-001" in policy_map:
            har_m = HARASSMENT_RE.search(text)
            if har_m:
                _add(
                    "POL-HARASS-001",
                    "RULE_HARASSMENT_PATTERN",
                    "Explicit abusive, demeaning, or harassing language detected.",
                    har_m.group(0),
                )

        # 9. Misrepresentation patterns (POL-MISREP-001)
        if "POL-MISREP-001" in policy_map:
            mis_m = MISREP_RE.search(text)
            if mis_m:
                _add(
                    "POL-MISREP-001",
                    "RULE_MISREPRESENTATION_PATTERN",
                    "Explicit false regulatory authority, statutory penalty, or legal claim detected.",
                    mis_m.group(0),
                )

        # 10. Unauthorized commitment patterns (negation-guarded) (POL-COMMIT-001)
        if "POL-COMMIT-001" in policy_map and not COMMIT_NEGATION_RE.search(text):
            com_m = COMMIT_RE.search(text)
            if com_m:
                _add(
                    "POL-COMMIT-001",
                    "RULE_UNAUTHORIZED_COMMITMENT_PATTERN",
                    "Explicit unauthorized principal waiver, settlement discount, or interest freeze detected.",
                    com_m.group(0),
                )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return findings, elapsed_ms
