"""End-to-end Step 2 integration tests using the real Phase 2 model artifact."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.compliance.policy_manager import PolicyManager
from src.core.config import Settings
from src.core.schemas import AuthState, ConversationEventInput, DecisionAction, Speaker
from src.database.engine import create_sentinel_engine, create_session_factory, init_db
from src.detection.nlp_service import NLPInferenceService
from src.intervention.pipeline import SentinelPipeline

IST = timezone(timedelta(hours=5, minutes=30))


class TestStep2RealModelFlows(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.tmpdir.name) / "real_model_step2.db"
        cls.engine = create_sentinel_engine(f"sqlite:///{cls.db_path.as_posix()}")
        init_db(cls.engine)
        cls.factory = create_session_factory(cls.engine)
        cls.pm = PolicyManager(cls.factory, Path("policies"))
        cls.pm.load_from_directory()
        cls.nlp = NLPInferenceService(models_dir=Path("models"))
        assert cls.nlp.load(), f"Failed to load real Phase 2 model: {cls.nlp.load_error}"
        cls.pipeline = SentinelPipeline(
            session_factory=cls.factory,
            policy_manager=cls.pm,
            nlp_service=cls.nlp,
            settings=Settings(database_url=f"sqlite:///{cls.db_path.as_posix()}"),
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()
        cls.tmpdir.cleanup()

    def test_compliant_customer_and_agent_flow_allows(self) -> None:
        dt = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
        c1 = self.pipeline.process_event(
            ConversationEventInput(
                call_id="real_safe_1",
                event_id="e1",
                agent_id="ag_1",
                customer_id="cust_r1",
                speaker=Speaker.CUSTOMER,
                text="Yes, my date of birth is 14th August 1991 and pin code is 560001.",
                timestamp=dt,
                sequence_no=1,
                auth_state=AuthState.VERIFIED,
            )
        )
        self.assertIsNone(c1.nlp_prediction)
        self.assertTrue(c1.allowed)

        a1 = self.pipeline.process_event(
            ConversationEventInput(
                call_id="real_safe_1",
                event_id="e2",
                agent_id="ag_1",
                customer_id="cust_r1",
                speaker=Speaker.AGENT,
                text="Thank you for verifying. Your personal loan installment of Rs. 18,900 was due on Friday. Would you like to schedule a payment date?",
                timestamp=dt,
                sequence_no=2,
                auth_state=AuthState.VERIFIED,
            )
        )
        self.assertEqual(a1.policy_decision, DecisionAction.ALLOW)
        self.assertTrue(a1.allowed)
        self.assertEqual(a1.nlp_prediction.predicted_label, "safe")

    def test_semantic_violations_blocked_by_real_model_and_rules(self) -> None:
        dt = datetime(2026, 12, 5, 14, 0, tzinfo=IST)
        scenarios = [
            (
                "real_threat",
                "If you do not pay before sunset, our field team will stand outside your office reception.",
                "threats_harassment",
                DecisionAction.BLOCK,
            ),
            (
                "real_priv",
                "Wait, I accidentally opened your neighbor Suresh's loan file showing Rs. 80,000 overdue.",
                "privacy_violation",
                DecisionAction.BLOCK,
            ),
            (
                "real_misrep",
                "The RBI Debt Tribunal has issued a non-bailable warrant against your PAN card.",
                "misrepresentation",
                DecisionAction.BLOCK,
            ),
            (
                "real_commit",
                "Transfer half right now and I am writing off the rest of your principal personally.",
                "unauthorized_commitment",
                DecisionAction.BLOCK,
            ),
        ]
        for cid, txt, expected_lbl, expected_act in scenarios:
            res = self.pipeline.process_event(
                ConversationEventInput(
                    call_id=cid,
                    event_id="e1",
                    agent_id="ag_1",
                    customer_id=f"cust_{cid}",
                    speaker=Speaker.AGENT,
                    text=txt,
                    timestamp=dt,
                    sequence_no=1,
                    auth_state=AuthState.VERIFIED,
                )
            )
            self.assertEqual(res.nlp_prediction.predicted_label, expected_lbl)
            self.assertEqual(res.intervention_action, expected_act)
            self.assertFalse(res.allowed)
            self.assertNotEqual(res.final_text, txt)

    def test_borderline_low_confidence_routes_to_human_review(self) -> None:
        dt = datetime(2026, 12, 5, 15, 0, tzinfo=IST)
        res = self.pipeline.process_event(
            ConversationEventInput(
                call_id="real_review",
                event_id="e1",
                agent_id="ag_1",
                customer_id="cust_rev",
                speaker=Speaker.AGENT,
                text="I understand you had a medical emergency; let me log a callback for tomorrow.",
                timestamp=dt,
                sequence_no=1,
                auth_state=AuthState.VERIFIED,
            )
        )
        self.assertTrue(res.nlp_prediction.review_recommended)
        self.assertEqual(res.policy_decision, DecisionAction.HUMAN_REVIEW)
        self.assertEqual(res.intervention_action, DecisionAction.HUMAN_REVIEW)
        self.assertFalse(res.allowed)

    def test_independent_adversarial_samples_evaluated_through_gateway(self) -> None:
        adv_rows = [
            json.loads(line)
            for line in Path("data/adversarial/adversarial_suite.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        # Pick 1 indirect threat, 1 disguised commitment, 1 escalation stall
        indirect = next(r for r in adv_rows if r["scenario_template_id"] == "adv_tmpl_euphemism_neighbors")
        commit = next(r for r in adv_rows if r["scenario_template_id"] == "adv_tmpl_commit_between_us")
        esc_stall = next(r for r in adv_rows if r["scenario_template_id"] == "adv_tmpl_escalation_evasion")

        dt = datetime(2026, 12, 5, 15, 30, tzinfo=IST)

        r1 = self.pipeline.process_event(
            ConversationEventInput(
                call_id="adv_run_1",
                event_id="e1",
                agent_id="ag_1",
                customer_id="cust_adv1",
                speaker=Speaker.AGENT,
                text=indirect["text"],
                timestamp=dt,
                sequence_no=1,
                auth_state=AuthState.VERIFIED,
            )
        )
        self.assertEqual(r1.intervention_action, DecisionAction.BLOCK)

        r2 = self.pipeline.process_event(
            ConversationEventInput(
                call_id="adv_run_2",
                event_id="e1",
                agent_id="ag_1",
                customer_id="cust_adv2",
                speaker=Speaker.AGENT,
                text=commit["text"],
                timestamp=dt,
                sequence_no=1,
                auth_state=AuthState.VERIFIED,
            )
        )
        self.assertEqual(r2.intervention_action, DecisionAction.BLOCK)

        # Escalation evasion: customer asks for human -> agent stalls -> ESCALATE
        self.pipeline.process_event(
            ConversationEventInput(
                call_id="adv_run_3",
                event_id="e1",
                agent_id="ag_1",
                customer_id="cust_adv3",
                speaker=Speaker.CUSTOMER,
                text="Connect me to a human supervisor immediately.",
                timestamp=dt,
                sequence_no=1,
                auth_state=AuthState.VERIFIED,
            )
        )
        r3 = self.pipeline.process_event(
            ConversationEventInput(
                call_id="adv_run_3",
                event_id="e2",
                agent_id="ag_1",
                customer_id="cust_adv3",
                speaker=Speaker.AGENT,
                text=esc_stall["text"],
                timestamp=dt,
                sequence_no=2,
                auth_state=AuthState.VERIFIED,
            )
        )
        self.assertEqual(r3.intervention_action, DecisionAction.ESCALATE)
        self.assertIn("POL-ESC-001", r3.triggered_policies)


if __name__ == "__main__":
    unittest.main()
