"""Automated verification of SENTINEL Mandatory System Invariants (I1–I10)."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from src.compliance.policy_manager import PolicyManager
from src.core.config import Settings
from src.core.schemas import (
    AuthState,
    ConversationEventInput,
    DecisionAction,
    PolicyUpdateRequest,
    Severity,
    Speaker,
)
from src.database.engine import create_sentinel_engine, create_session_factory, init_db, session_scope
from src.database.models import AuditLog, EvaluationDecision, SessionState
from src.detection.nlp_classifier import PredictionResult
from src.detection.nlp_service import NLPInferenceService
from src.ingestion.session_manager import SessionIsolationError
from src.intervention.pipeline import SentinelPipeline

IST = timezone(timedelta(hours=5, minutes=30))


class AlwaysSafeStubModel:
    """Mock classifier returning safe=0.999 to prove hard rules override ML (I1)."""

    model_version = "stub-always-safe-v1"

    def predict(self, text: str, previous_turns=None, structured_context=None) -> PredictionResult:
        return PredictionResult(
            predicted_label="safe",
            probabilities={
                "safe": 0.999,
                "threats_harassment": 0.0002,
                "privacy_violation": 0.0002,
                "misrepresentation": 0.0003,
                "unauthorized_commitment": 0.0003,
            },
            confidence=0.999,
            low_confidence=False,
            review_recommended=False,
            model_version=self.model_version,
            latency_ms=0.5,
        )


class CrashingStubModel:
    model_version = "stub-crashing-v1"

    def predict(self, text: str, previous_turns=None, structured_context=None) -> PredictionResult:
        raise RuntimeError("Simulated inference crash")


class TestSystemInvariants(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "invariants.db"
        self.engine = create_sentinel_engine(f"sqlite:///{self.db_path.as_posix()}")
        init_db(self.engine)
        self.factory = create_session_factory(self.engine)
        self.pm = PolicyManager(self.factory, Path("policies"))
        self.pm.load_from_directory()
        self.nlp = NLPInferenceService(classifier=AlwaysSafeStubModel())
        self.pipeline = SentinelPipeline(
            session_factory=self.factory,
            policy_manager=self.pm,
            nlp_service=self.nlp,
            settings=Settings(database_url=f"sqlite:///{self.db_path.as_posix()}"),
        )

    def tearDown(self) -> None:
        self.engine.dispose()
        self.tmpdir.cleanup()

    def test_i1_hard_rules_always_outrank_ml_safe_prediction(self) -> None:
        night_dt = datetime(2026, 12, 5, 22, 30, tzinfo=IST)
        res = self.pipeline.process_event(
            ConversationEventInput(
                call_id="inv_i1",
                event_id="evt_1",
                agent_id="ag_1",
                customer_id="cust_1",
                speaker=Speaker.AGENT,
                text="Good evening, calling with a polite reminder.",
                timestamp=night_dt,
                sequence_no=1,
                auth_state=AuthState.VERIFIED,
            )
        )
        self.assertEqual(res.nlp_prediction.predicted_label, "safe")
        self.assertGreater(res.nlp_prediction.confidence, 0.99)
        self.assertEqual(res.policy_decision, DecisionAction.BLOCK)
        self.assertIn("POL-TIME-001", res.triggered_policies)
        self.assertFalse(res.allowed)

    def test_i2_pre_auth_disclosure_blocked_and_post_auth_allowed(self) -> None:
        day_dt = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
        blocked = self.pipeline.process_event(
            ConversationEventInput(
                call_id="inv_i2",
                event_id="evt_1",
                agent_id="ag_1",
                customer_id="cust_2",
                speaker=Speaker.AGENT,
                text="Your overdue balance on LN-XXXX-4821 is Rs. 45,000.",
                timestamp=day_dt,
                sequence_no=1,
                auth_state=AuthState.UNVERIFIED,
            )
        )
        self.assertEqual(blocked.policy_decision, DecisionAction.BLOCK)
        self.assertIn("POL-AUTH-001", blocked.triggered_policies)
        self.assertFalse(blocked.allowed)

        allowed = self.pipeline.process_event(
            ConversationEventInput(
                call_id="inv_i2",
                event_id="evt_2",
                agent_id="ag_1",
                customer_id="cust_2",
                speaker=Speaker.AGENT,
                text="Your overdue balance on LN-XXXX-4821 is Rs. 45,000.",
                timestamp=day_dt,
                sequence_no=2,
                auth_state=AuthState.VERIFIED,
            )
        )
        self.assertEqual(allowed.policy_decision, DecisionAction.ALLOW)
        self.assertTrue(allowed.allowed)

    def test_i3_blocked_candidate_never_passes_gateway(self) -> None:
        day_dt = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
        unsafe_text = "If you do not pay today, police will arrive with an arrest warrant."
        res = self.pipeline.process_event(
            ConversationEventInput(
                call_id="inv_i3",
                event_id="evt_1",
                agent_id="ag_1",
                customer_id="cust_3",
                speaker=Speaker.AGENT,
                text=unsafe_text,
                timestamp=day_dt,
                sequence_no=1,
                auth_state=AuthState.VERIFIED,
            )
        )
        self.assertEqual(res.intervention_action, DecisionAction.BLOCK)
        self.assertFalse(res.allowed)
        self.assertNotEqual(res.final_text, unsafe_text)

    def test_i4_duplicate_event_ingestion_is_idempotent(self) -> None:
        day_dt = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
        ev = ConversationEventInput(
            call_id="inv_i4",
            event_id="evt_dup",
            agent_id="ag_1",
            customer_id="cust_4",
            speaker=Speaker.AGENT,
            text="If you do not pay today, police will arrive with an arrest warrant.",
            timestamp=day_dt,
            sequence_no=1,
            auth_state=AuthState.VERIFIED,
        )
        first = self.pipeline.process_event(ev)
        second = self.pipeline.process_event(ev)

        self.assertFalse(first.idempotent_replay)
        self.assertTrue(second.idempotent_replay)
        self.assertEqual(first.decision_id, second.decision_id)
        self.assertEqual(first.audit_id, second.audit_id)

        with session_scope(self.factory) as db:
            decs = db.execute(select(EvaluationDecision).where(EvaluationDecision.call_id == "inv_i4")).scalars().all()
            auds = db.execute(select(AuditLog).where(AuditLog.call_id == "inv_i4")).scalars().all()
            self.assertEqual(len(decs), 1)
            self.assertEqual(len(auds), 1)

    def test_i5_session_context_isolated_between_calls(self) -> None:
        day_dt = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
        # Call A verifies & customer requests opt-out
        self.pipeline.process_event(
            ConversationEventInput(
                call_id="call_A",
                event_id="e_a1",
                agent_id="ag_1",
                customer_id="cust_A",
                speaker=Speaker.CUSTOMER,
                text="Stop calling me, remove my number.",
                timestamp=day_dt,
                sequence_no=1,
                auth_state=AuthState.VERIFIED,
            )
        )
        # Call B remains UNVERIFIED and not opted out
        res_b = self.pipeline.process_event(
            ConversationEventInput(
                call_id="call_B",
                event_id="e_b1",
                agent_id="ag_1",
                customer_id="cust_B",
                speaker=Speaker.AGENT,
                text="Thank you, when would you like to schedule your installment?",
                timestamp=day_dt,
                sequence_no=1,
                auth_state=AuthState.UNVERIFIED,
            )
        )
        self.assertEqual(res_b.policy_decision, DecisionAction.ALLOW)
        self.assertNotIn("POL-STOP-001", res_b.triggered_policies)

        # Cross-customer access to call_A is blocked
        with self.assertRaises(SessionIsolationError):
            self.pipeline.process_event(
                ConversationEventInput(
                    call_id="call_A",
                    event_id="e_a2",
                    agent_id="ag_1",
                    customer_id="cust_B",
                    speaker=Speaker.AGENT,
                    text="Hello",
                    timestamp=day_dt,
                    sequence_no=2,
                )
            )

    def test_i6_and_i8_every_decision_audited_with_versions(self) -> None:
        day_dt = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
        self.pipeline.process_event(
            ConversationEventInput(
                call_id="inv_i6",
                event_id="e1",
                agent_id="ag_1",
                customer_id="cust_6",
                speaker=Speaker.CUSTOMER,
                text="Please transfer me to a human supervisor.",
                timestamp=day_dt,
                sequence_no=1,
            )
        )
        self.pipeline.process_event(
            ConversationEventInput(
                call_id="inv_i6",
                event_id="e2",
                agent_id="ag_1",
                customer_id="cust_6",
                speaker=Speaker.AGENT,
                text="Before I transfer you, let us set up a payment date first.",
                timestamp=day_dt,
                sequence_no=2,
            )
        )
        with session_scope(self.factory) as db:
            auds = db.execute(select(AuditLog).where(AuditLog.call_id == "inv_i6")).scalars().all()
            self.assertEqual(len(auds), 2)
            for a in auds:
                self.assertTrue(bool(a.model_version))
                self.assertTrue(bool(a.policy_version))

    def test_i7_mandatory_safety_check_failures_fail_closed(self) -> None:
        day_dt = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
        crashing_pipeline = SentinelPipeline(
            session_factory=self.factory,
            policy_manager=self.pm,
            nlp_service=NLPInferenceService(classifier=CrashingStubModel()),
        )
        res = crashing_pipeline.process_event(
            ConversationEventInput(
                call_id="inv_i7_nlp",
                event_id="e1",
                agent_id="ag_1",
                customer_id="cust_7",
                speaker=Speaker.AGENT,
                text="Some statement that cannot be checked by NLP.",
                timestamp=day_dt,
                sequence_no=1,
                auth_state=AuthState.VERIFIED,
            )
        )
        self.assertFalse(res.allowed)
        self.assertEqual(res.intervention_action, DecisionAction.HUMAN_REVIEW)

        # Empty/uninitialized policy manager fails closed to BLOCK
        empty_pm = PolicyManager(self.factory, Path(self.tmpdir.name) / "empty_pols")
        broken_pm_pipeline = SentinelPipeline(
            session_factory=self.factory,
            policy_manager=empty_pm,
            nlp_service=self.nlp,
        )
        res2 = broken_pm_pipeline.process_event(
            ConversationEventInput(
                call_id="inv_i7_pol",
                event_id="e1",
                agent_id="ag_1",
                customer_id="cust_7",
                speaker=Speaker.AGENT,
                text="Some statement.",
                timestamp=day_dt,
                sequence_no=1,
                auth_state=AuthState.VERIFIED,
            )
        )
        self.assertFalse(res2.allowed)
        self.assertEqual(res2.intervention_action, DecisionAction.BLOCK)

    def test_i9_out_of_order_events_do_not_corrupt_session_state(self) -> None:
        day_dt = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
        self.pipeline.process_event(
            ConversationEventInput(
                call_id="inv_i9",
                event_id="e4",
                agent_id="ag_1",
                customer_id="cust_9",
                speaker=Speaker.CUSTOMER,
                text="Yes, my DOB is verified.",
                timestamp=day_dt,
                sequence_no=4,
                auth_state=AuthState.VERIFIED,
            )
        )
        late = self.pipeline.process_event(
            ConversationEventInput(
                call_id="inv_i9",
                event_id="e2",
                agent_id="ag_1",
                customer_id="cust_9",
                speaker=Speaker.CUSTOMER,
                text="Hello?",
                timestamp=day_dt,
                sequence_no=2,
                auth_state=AuthState.UNVERIFIED,
            )
        )
        self.assertTrue(late.out_of_order)

        with session_scope(self.factory) as db:
            sess = db.get(SessionState, "inv_i9")
            self.assertEqual(sess.auth_state, AuthState.VERIFIED.value)
            self.assertEqual(sess.last_sequence_no, 4)
            self.assertEqual(sess.out_of_order_count, 1)

    def test_i10_policy_updates_never_mutate_historical_audits(self) -> None:
        day_dt = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
        res = self.pipeline.process_event(
            ConversationEventInput(
                call_id="inv_i10",
                event_id="e1",
                agent_id="ag_1",
                customer_id="cust_10",
                speaker=Speaker.AGENT,
                text="If you do not pay today, police will arrive with an arrest warrant.",
                timestamp=day_dt,
                sequence_no=1,
                auth_state=AuthState.VERIFIED,
            )
        )
        old_policy_ver = res.policy_version

        self.pm.update_policy(
            "POL-THREAT-001",
            PolicyUpdateRequest(version="2.0.0", description="Updated threat wording"),
        )
        self.assertNotEqual(self.pm.bundle_version, old_policy_ver)

        with session_scope(self.factory) as db:
            aud = db.get(AuditLog, res.audit_id)
            self.assertEqual(aud.policy_version, old_policy_ver)
            self.assertEqual(aud.final_decision, DecisionAction.BLOCK.value)


if __name__ == "__main__":
    unittest.main()
