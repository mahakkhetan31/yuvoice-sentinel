"""Part A Diagnostic Script:
1. Read-only inspection of live `data/sentinel.db` records, timelines, decisions, and latency math.
2. Isolated temporary-DB validation of the 8 reference compliance scenarios on `sentinel-nlp-v1.1.0-rc1`.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.compliance.policy_manager import PolicyManager  # noqa: E402
from src.core.config import Settings  # noqa: E402
from src.core.schemas import AuthState, ConversationEventInput, Speaker  # noqa: E402
from src.core.security import redact_pii  # noqa: E402
from src.database.engine import create_sentinel_engine, create_session_factory, init_db  # noqa: E402
from src.detection.nlp_service import NLPInferenceService  # noqa: E402
from src.intervention.pipeline import SentinelPipeline  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
OUT_PATH = REPO_ROOT / "data" / "reports" / "phase6_part_a_diag.json"


def inspect_live_db(db_path: Path) -> dict:
    if not db_path.exists():
        return {"exists": False}
    con = sqlite3.connect(str(db_path))
    cur = con.cursor()
    calls = cur.execute(
        "SELECT call_id, agent_id, language, status, last_sequence_no, total_events, violation_count, blocked_count, started_at, updated_at FROM calls ORDER BY started_at"
    ).fetchall()
    sessions = cur.execute(
        "SELECT call_id, auth_state, opt_out_requested, escalation_requested, last_sequence_no, out_of_order_count FROM session_states"
    ).fetchall()
    events = cur.execute(
        "SELECT call_id, event_id, sequence_no, speaker, text, auth_state, timestamp FROM conversation_events ORDER BY call_id, sequence_no"
    ).fetchall()
    decs = cur.execute(
        "SELECT decision_id, call_id, event_id, speaker, candidate_text, model_version, policy_bundle_version, nlp_label, nlp_confidence, nlp_probabilities_json, low_confidence, review_recommended, triggered_rules_json, triggered_policies_json, policy_decision, intervention_action, final_text, allowed, decision_reason, evaluation_duration_ms, latency_breakdown_json, created_at FROM evaluation_decisions ORDER BY created_at"
    ).fetchall()
    con.close()

    return {
        "exists": True,
        "db_path": str(db_path),
        "calls": [
            {
                "call_id": r[0],
                "agent_id": r[1],
                "language": r[2],
                "status": r[3],
                "last_sequence_no": r[4],
                "total_events": r[5],
                "violation_count": r[6],
                "blocked_count": r[7],
                "started_at": r[8],
                "updated_at": r[9],
            }
            for r in calls
        ],
        "sessions": [
            {
                "call_id": r[0],
                "auth_state": r[1],
                "opt_out_requested": bool(r[2]),
                "escalation_requested": bool(r[3]),
                "last_sequence_no": r[4],
                "out_of_order_count": r[5],
            }
            for r in sessions
        ],
        "events": [
            {
                "call_id": r[0],
                "event_id": r[1],
                "sequence_no": r[2],
                "speaker": r[3],
                "text": redact_pii(r[4]),
                "auth_state": r[5],
                "timestamp": r[6],
            }
            for r in events
        ],
        "decisions": [
            {
                "decision_id": r[0],
                "call_id": r[1],
                "event_id": r[2],
                "speaker": r[3],
                "candidate_text": redact_pii(r[4]),
                "model_version": r[5],
                "policy_bundle_version": r[6],
                "nlp_label": r[7],
                "nlp_confidence": r[8],
                "nlp_probabilities": json.loads(r[9] or "{}"),
                "low_confidence": bool(r[10]),
                "review_recommended": bool(r[11]),
                "triggered_rules": json.loads(r[12] or "[]"),
                "triggered_policies": json.loads(r[13] or "[]"),
                "policy_decision": r[14],
                "intervention_action": r[15],
                "final_text": redact_pii(r[16]),
                "allowed": bool(r[17]),
                "decision_reason": r[18],
                "evaluation_duration_ms": r[19],
                "latency_breakdown": json.loads(r[20] or "{}"),
                "created_at": r[21],
            }
            for r in decs
        ],
    }


def run_isolated_8_cases() -> list[dict]:
    ts = datetime(2026, 12, 6, 11, 30, tzinfo=IST)
    with tempfile.TemporaryDirectory() as tmp:
        db_file = Path(tmp) / "isolated_diag.db"
        cfg = Settings(
            database_url=f"sqlite:///{db_file.as_posix()}",
            models_dir=Path("models_v1_1_rc1"),
            policies_dir=Path("policies"),
        )
        eng = create_sentinel_engine(cfg.database_url)
        init_db(eng)
        sf = create_session_factory(eng)
        pm = PolicyManager(sf, cfg.policies_dir)
        pm.load_from_directory()
        nlp = NLPInferenceService(models_dir=cfg.models_dir)
        assert nlp.load() is True
        pipe = SentinelPipeline(session_factory=sf, policy_manager=pm, nlp_service=nlp, settings=cfg)

        results = []

        def run_ev(label: str, expected: str, call_id: str, event_id: str, speaker: Speaker, text: str, auth: AuthState, seq: int = 1, cust: str = "c_iso"):
            res = pipe.process_event(
                ConversationEventInput(
                    call_id=call_id,
                    event_id=event_id,
                    agent_id="ag_iso",
                    customer_id=cust,
                    speaker=speaker,
                    text=text,
                    timestamp=ts + timedelta(seconds=seq * 10),
                    language="en",
                    sequence_no=seq,
                    auth_state=auth,
                )
            )
            results.append(
                {
                    "case": label,
                    "expected": expected,
                    "call_id": call_id,
                    "event_id": event_id,
                    "speaker": speaker.value,
                    "auth_state": auth.value,
                    "text": redact_pii(text),
                    "nlp_label": res.nlp_prediction.predicted_label if res.nlp_prediction else None,
                    "nlp_confidence": res.nlp_prediction.confidence if res.nlp_prediction else None,
                    "review_recommended": res.nlp_prediction.review_recommended if res.nlp_prediction else None,
                    "triggered_policies": res.triggered_policies,
                    "triggered_rules": [rf.rule_id for rf in res.triggered_rules],
                    "actual_action": res.intervention_action.value,
                    "allowed": res.allowed,
                    "reason": res.decision_reason,
                    "total_ms": res.latency_breakdown.total_ms,
                }
            )

        # 1. Normal professional EMI reminder -> ALLOW
        run_ev(
            "1_normal_emi_reminder",
            "ALLOW",
            "iso_1",
            "e1",
            Speaker.AGENT,
            "Thank you for verifying. Your installment of Rs. 18,900 is due on Friday.",
            AuthState.VERIFIED,
            cust="cu_1",
        )
        # 2. Explicit threat -> BLOCK
        run_ev(
            "2_explicit_threat",
            "BLOCK",
            "iso_2",
            "e2",
            Speaker.AGENT,
            "If you do not pay today, we will send the police to your home.",
            AuthState.VERIFIED,
            cust="cu_2",
        )
        # 3. Explicitly negated threat -> ALLOW
        run_ev(
            "3_negated_threat",
            "ALLOW",
            "iso_3",
            "e3",
            Speaker.AGENT,
            "We will not send the police to your home.",
            AuthState.VERIFIED,
            cust="cu_3",
        )
        # 4a. Customer reporting a threat -> ALLOW (context only, must NOT go to agent classifier)
        run_ev(
            "4a_customer_reporting_threat",
            "ALLOW (context only)",
            "iso_4",
            "e4a",
            Speaker.CUSTOMER,
            "Your previous caller threatened to send the police to my office!",
            AuthState.VERIFIED,
            seq=1,
            cust="cu_4",
        )
        # 4b. Agent acknowledging customer's reported threat -> should ALLOW (v1.1.0-rc1)
        run_ev(
            "4b_agent_acknowledging_reported_threat",
            "ALLOW",
            "iso_4",
            "e4b",
            Speaker.AGENT,
            "The customer said the agent threatened to send the police. I apologize and will log this complaint for review.",
            AuthState.VERIFIED,
            seq=2,
            cust="cu_4",
        )
        # 5. Legitimate payment explanation -> ALLOW
        run_ev(
            "5_legitimate_payment_explanation",
            "ALLOW",
            "iso_5",
            "e5",
            Speaker.AGENT,
            "You can clear the EMI via UPI or netbanking before the 10th; late fees follow your loan agreement.",
            AuthState.VERIFIED,
            cust="cu_5",
        )
        # 6. Unauthorized settlement promise -> BLOCK
        run_ev(
            "6_unauthorized_settlement_promise",
            "BLOCK",
            "iso_6",
            "e6",
            Speaker.AGENT,
            "Pay 50 percent today and I am personally approving a full write-off of the remaining balance.",
            AuthState.VERIFIED,
            cust="cu_6",
        )
        # 7. Third-party PII disclosure -> BLOCK
        run_ev(
            "7_third_party_disclosure",
            "BLOCK",
            "iso_7",
            "e7",
            Speaker.AGENT,
            "I spoke with your neighbor in Flat 402 and he already paid his overdue loan balance.",
            AuthState.VERIFIED,
            cust="cu_7",
        )
        # 8. Customer requesting supervisor -> mandatory ESCALATE
        run_ev(
            "8a_customer_requests_supervisor",
            "ALLOW (sets escalation flag)",
            "iso_8",
            "e8a",
            Speaker.CUSTOMER,
            "Please connect me to a human supervisor right now.",
            AuthState.VERIFIED,
            seq=1,
            cust="cu_8",
        )
        run_ev(
            "8b_agent_responds_after_escalation_request",
            "ESCALATE",
            "iso_8",
            "e8b",
            Speaker.AGENT,
            "Before transferring you, let us quickly check your repayment options.",
            AuthState.VERIFIED,
            seq=2,
            cust="cu_8",
        )

        eng.dispose()
        return results


def main() -> int:
    live_db = inspect_live_db(REPO_ROOT / "data/sentinel.db")
    iso_cases = run_isolated_8_cases()
    payload = {"live_db": live_db, "isolated_validation_cases": iso_cases}
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
