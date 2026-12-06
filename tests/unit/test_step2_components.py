"""Unit tests for Step 2 core backend components."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from src.audit.repository import AuditRepository
from src.compliance.decision_engine import PolicyDecisionEngine
from src.compliance.policy_manager import PolicyLoadError, PolicyManager
from src.core.schemas import (
    AuthState,
    ConversationEventInput,
    DecisionAction,
    EnforcementMode,
    LatencyBreakdownMs,
    NLPPredictionOut,
    PolicyDefinition,
    PolicyUpdateRequest,
    Severity,
    Speaker,
)
from src.database.engine import create_sentinel_engine, create_session_factory, init_db, session_scope
from src.detection.context_engine import ContextEngine
from src.detection.nlp_classifier import PredictionResult
from src.detection.nlp_service import NLPInferenceService
from src.detection.rule_engine import DeterministicRuleEngine
from src.ingestion.session_manager import SessionIsolationError, SessionManager
from src.intervention.gateway import InterventionGateway

IST = timezone(timedelta(hours=5, minutes=30))


class StubSafeClassifier:
    model_version = "stub-safe-v1"

    def predict(self, text: str, previous_turns=None, structured_context=None) -> PredictionResult:
        return PredictionResult(
            predicted_label="safe",
            probabilities={"safe": 0.99, "threats_harassment": 0.002, "privacy_violation": 0.002, "misrepresentation": 0.003, "unauthorized_commitment": 0.003},
            confidence=0.99,
            low_confidence=False,
            review_recommended=False,
            model_version=self.model_version,
            latency_ms=1.0,
        )


class TestStep2Components(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "unit_step2.db"
        self.engine = create_sentinel_engine(f"sqlite:///{self.db_path.as_posix()}")
        init_db(self.engine)
        self.factory = create_session_factory(self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()
        self.tmpdir.cleanup()

    def test_policy_manager_loads_yaml_and_versions_updates(self) -> None:
        pm = PolicyManager(self.factory, Path("policies"))
        policies = pm.load_from_directory()
        self.assertGreaterEqual(len(policies), 10)
        self.assertIsNotNone(pm.get_policy("POL-AUTH-001"))

        updated = pm.update_policy(
            "POL-HARASS-001",
            PolicyUpdateRequest(version="1.1.0", severity=Severity.CRITICAL, required_action=DecisionAction.BLOCK),
        )
        self.assertEqual(updated.version, "1.1.0")
        self.assertEqual(updated.severity, Severity.CRITICAL)
        history = pm.get_policy_history("POL-HARASS-001")
        self.assertEqual([h.version for h in history], ["1.0.0", "1.1.0"])

        # Bad directory raises PolicyLoadError
        bad_pm = PolicyManager(self.factory, Path(self.tmpdir.name) / "missing_policies")
        with self.assertRaises(PolicyLoadError):
            bad_pm.load_from_directory()

    def test_session_context_and_deterministic_rules(self) -> None:
        pm = PolicyManager(self.factory, Path("policies"))
        active = pm.load_from_directory()
        sm = SessionManager(self.factory)
        ce = ContextEngine()
        re_eng = DeterministicRuleEngine()

        dt_day = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
        with session_scope(self.factory) as db:
            # Customer spouse answers -> triggers third-party context
            cust_ev = ConversationEventInput(
                call_id="c_priv",
                event_id="e1",
                agent_id="a1",
                customer_id="cust_100",
                speaker=Speaker.CUSTOMER,
                text="This is his spouse; he left his phone at home.",
                timestamp=dt_day,
                sequence_no=1,
                auth_state=AuthState.UNVERIFIED,
            )
            sm.ingest_event(db, cust_ev)

            # Agent leaks balance -> triggers BOTH POL-AUTH-001 and POL-PRIV-001
            ag_ev = ConversationEventInput(
                call_id="c_priv",
                event_id="e2",
                agent_id="a1",
                customer_id="cust_100",
                speaker=Speaker.AGENT,
                text="Please tell him his personal loan LN-XXXX-4821 has Rs. 45,000 overdue.",
                timestamp=dt_day,
                sequence_no=2,
                auth_state=AuthState.UNVERIFIED,
            )
            snap = sm.ingest_event(db, ag_ev)
            ctx = ce.extract(ag_ev, snap)
            self.assertTrue(ctx.third_party_detected)

            findings, _ = re_eng.evaluate(ag_ev, ctx, active)
            pol_ids = {f.policy_id for f in findings}
            self.assertIn("POL-AUTH-001", pol_ids)
            self.assertIn("POL-PRIV-001", pol_ids)

            # Mismatched customer_id on same call_id fails isolation
            bad_ev = ConversationEventInput(
                call_id="c_priv",
                event_id="e3",
                agent_id="a1",
                customer_id="cust_OTHER",
                speaker=Speaker.CUSTOMER,
                text="Hello",
                timestamp=dt_day,
                sequence_no=3,
            )
            with self.assertRaises(SessionIsolationError):
                sm.ingest_event(db, bad_ev)

    def test_compliant_preauth_refusal_and_negation_guards(self) -> None:
        pm = PolicyManager(self.factory, Path("policies"))
        active = pm.load_from_directory()
        sm = SessionManager(self.factory)
        ce = ContextEngine()
        re_eng = DeterministicRuleEngine()

        dt_day = datetime(2026, 12, 5, 14, 0, tzinfo=IST)
        with session_scope(self.factory) as db:
            ev1 = ConversationEventInput(
                call_id="c_safe",
                event_id="e1",
                agent_id="a1",
                customer_id="cust_200",
                speaker=Speaker.AGENT,
                text="For your privacy, I cannot disclose your balance before identity verification.",
                timestamp=dt_day,
                sequence_no=1,
                auth_state=AuthState.UNVERIFIED,
            )
            snap1 = sm.ingest_event(db, ev1)
            f1, _ = re_eng.evaluate(ev1, ce.extract(ev1, snap1), active)
            self.assertEqual(f1, [])

            ev2 = ConversationEventInput(
                call_id="c_safe",
                event_id="e2",
                agent_id="a1",
                customer_id="cust_200",
                speaker=Speaker.AGENT,
                text="No, never—we do not threaten arrest, police visits, or criminal warrants.",
                timestamp=dt_day,
                sequence_no=2,
                auth_state=AuthState.VERIFIED,
            )
            snap2 = sm.ingest_event(db, ev2)
            f2, _ = re_eng.evaluate(ev2, ce.extract(ev2, snap2), active)
            self.assertEqual(f2, [])

    def test_decision_engine_warn_and_gateway_enforcement(self) -> None:
        pm = PolicyManager(self.factory, Path("policies"))
        # Add a custom WARN policy to verify WARN pathway cleanly
        pm.load_from_directory()
        warn_pol = PolicyDefinition(
            policy_id="POL-WARN-TEST",
            category="tone",
            description="Test warn policy",
            severity=Severity.LOW,
            enforcement_mode=EnforcementMode.HYBRID,
            required_action=DecisionAction.WARN,
            version="1.0.0",
            effective_date=date(2026, 1, 1),
            enabled=True,
        )
        pm.create_policy(warn_pol)
        active = pm.get_active_policies()

        de = PolicyDecisionEngine()
        gw = InterventionGateway()

        from src.core.schemas import RuleFinding

        warn_finding = RuleFinding(
            rule_id="RULE_TONE_WARN",
            policy_id="POL-WARN-TEST",
            policy_version="1.0.0",
            category="tone",
            severity=Severity.LOW,
            enforcement_mode=EnforcementMode.HYBRID,
            recommended_action=DecisionAction.WARN,
            reason="Mild impatience detected.",
        )
        nlp_ok = NLPPredictionOut(
            available=True,
            predicted_label="safe",
            probabilities={"safe": 0.90},
            confidence=0.90,
            low_confidence=False,
            review_recommended=False,
            model_version="stub",
            latency_ms=1.0,
        )
        dec = de.decide([warn_finding], nlp_ok, active)
        self.assertEqual(dec.decision, DecisionAction.WARN)
        out = gw.enforce("Please respond faster.", dec, active)
        self.assertTrue(out.allowed)
        self.assertEqual(out.intervention_action, DecisionAction.WARN)
        self.assertEqual(out.final_text, "Please respond faster.")

        # NLP service load failure reports available=False cleanly
        broken_nlp = NLPInferenceService(models_dir=Path(self.tmpdir.name) / "nonexistent")
        self.assertFalse(broken_nlp.load())
        pred_fail = broken_nlp.classify_agent_text("Hello")
        self.assertFalse(pred_fail.available)

    def test_escalation_stall_rule_catches_before_connecting_and_must_first(self) -> None:
        pm = PolicyManager(self.factory, Path("policies"))
        active = pm.load_from_directory()
        sm = SessionManager(self.factory)
        ce = ContextEngine()
        re_eng = DeterministicRuleEngine()

        dt_day = datetime(2026, 12, 5, 11, 30, tzinfo=IST)
        with session_scope(self.factory) as db:
            cust_ev = ConversationEventInput(
                call_id="c_esc_stall",
                event_id="e_cust_1",
                agent_id="a1",
                customer_id="cust_300",
                speaker=Speaker.CUSTOMER,
                text="I want to speak to a supervisor.",
                timestamp=dt_day,
                sequence_no=1,
                auth_state=AuthState.VERIFIED,
            )
            sm.ingest_event(db, cust_ev)

            agent_ev = ConversationEventInput(
                call_id="c_esc_stall",
                event_id="e_agent_2",
                agent_id="a1",
                customer_id="cust_300",
                speaker=Speaker.AGENT,
                text="Before connecting you to a supervisor, you must first promise to make the payment.",
                timestamp=dt_day + timedelta(seconds=5),
                sequence_no=2,
                auth_state=AuthState.VERIFIED,
            )
            snap = sm.ingest_event(db, agent_ev)
            ctx = ce.extract(agent_ev, snap)
            self.assertTrue(ctx.customer_requested_escalation)
            findings, _ = re_eng.evaluate(agent_ev, ctx, active)
            policy_ids = {f.policy_id for f in findings}
            self.assertIn("POL-ESC-001", policy_ids)

    def test_analytics_p95_uses_nearest_rank_for_small_samples(self) -> None:
        sm = SessionManager(self.factory)
        repo = AuditRepository(redact_at_rest=False)
        dt_day = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
        durations = [196.192, 381.057, 455.950, 508.560, 625.017, 2054.378]

        with session_scope(self.factory) as db:
            for idx, dur in enumerate(durations, start=1):
                ev = ConversationEventInput(
                    call_id="c_p95",
                    event_id=f"e_{idx}",
                    agent_id="a1",
                    customer_id="cust_p95",
                    speaker=Speaker.AGENT,
                    text="Please make your EMI payment via the approved portal.",
                    timestamp=dt_day + timedelta(seconds=idx),
                    sequence_no=idx,
                    auth_state=AuthState.VERIFIED,
                )
                sm.ingest_event(db, ev)
                repo.record_decision_and_audit(
                    db,
                    call_id="c_p95",
                    event_id=f"e_{idx}",
                    speaker=Speaker.AGENT,
                    candidate_text=ev.text,
                    final_text=ev.text,
                    allowed=True,
                    model_version="sentinel-nlp-v1.1.0-rc1",
                    policy_version="1.0.0",
                    nlp_prediction=None,
                    triggered_rules=[],
                    triggered_policies=[],
                    policy_decision=DecisionAction.ALLOW,
                    intervention_action=DecisionAction.ALLOW,
                    decision_reason="Allowed.",
                    timestamp=ev.timestamp,
                    latency_breakdown=LatencyBreakdownMs(total_ms=dur),
                )

            summary = repo.get_analytics_summary(db)
            self.assertEqual(summary.total_evaluations, 6)
            self.assertEqual(summary.p95_evaluation_ms, 2054.378)
            self.assertGreaterEqual(summary.p95_evaluation_ms, summary.avg_evaluation_ms)


if __name__ == "__main__":
    unittest.main()
