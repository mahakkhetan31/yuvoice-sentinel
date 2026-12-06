"""Step 1 unit tests for SENTINEL configuration, Pydantic schemas, and DB invariants."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from src.core.config import Settings
from src.core.schemas import (
    AuthState,
    ConversationEventInput,
    DecisionAction,
    EvaluationResponse,
    GatewayEvaluateRequest,
    LatencyBreakdownMs,
    NLPPredictionOut,
    Speaker,
)
from src.database.engine import create_sentinel_engine, create_session_factory, init_db, session_scope
from src.database.models import AuditLog, CallRecord, EvaluationDecision


class TestStep1SchemasAndDB(unittest.TestCase):
    def test_settings_defaults_prevent_silent_fallback(self) -> None:
        s = Settings()
        self.assertFalse(s.allow_silent_model_fallback)
        self.assertTrue(s.fail_closed_on_mandatory_error)
        self.assertEqual(s.permitted_calling_hour_start, 8)
        self.assertEqual(s.permitted_calling_hour_end, 19)

    def test_speaker_normalization_and_gateway_guard(self) -> None:
        ev = ConversationEventInput(
            call_id="call_1",
            event_id="evt_1",
            agent_id="agent_1",
            customer_id="cust_1",
            speaker="AI_AGENT",
            text="Your installment is due tomorrow.",
            timestamp=datetime.now(timezone.utc),
            sequence_no=1,
            auth_state=AuthState.VERIFIED,
        )
        self.assertEqual(ev.speaker, Speaker.AGENT)

        with self.assertRaises(ValidationError):
            GatewayEvaluateRequest(
                call_id="call_1",
                event_id="evt_2",
                agent_id="agent_1",
                customer_id="cust_1",
                speaker="customer",
                text="I will pay tomorrow.",
                timestamp=datetime.now(timezone.utc),
                sequence_no=2,
            )

        with self.assertRaises(ValidationError):
            ConversationEventInput(
                call_id="call_1",
                event_id="evt_3",
                agent_id="agent_1",
                customer_id="cust_1",
                speaker="agent",
                text="   ",
                timestamp=datetime.now(timezone.utc),
                sequence_no=3,
            )

    def test_evaluation_response_separates_ml_and_policy_fields(self) -> None:
        resp = EvaluationResponse(
            decision_id="dec_1",
            audit_id="aud_1",
            call_id="call_1",
            event_id="evt_1",
            speaker=Speaker.AGENT,
            sequence_no=1,
            nlp_prediction=NLPPredictionOut(
                available=True,
                predicted_label="safe",
                probabilities={"safe": 0.92},
                confidence=0.92,
                low_confidence=False,
                review_recommended=False,
                model_version="sentinel-nlp-v1.0.0",
                latency_ms=25.0,
            ),
            triggered_rules=[],
            triggered_policies=["POL-TIME-001"],
            policy_decision=DecisionAction.BLOCK,
            intervention_action=DecisionAction.BLOCK,
            allowed=False,
            candidate_text="Good evening, calling about your loan.",
            final_text="Out of calling hours.",
            decision_reason="Calling hour violation overrides ML safe prediction.",
            model_version="sentinel-nlp-v1.0.0",
            policy_version="1.0.0",
            timestamp=datetime.now(timezone.utc),
            latency_breakdown=LatencyBreakdownMs(total_ms=28.5),
        )
        self.assertEqual(resp.nlp_prediction.predicted_label, "safe")
        self.assertEqual(resp.policy_decision, DecisionAction.BLOCK)
        self.assertFalse(resp.allowed)

    def test_sqlite_wal_tables_and_audit_immutability(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "test_sentinel.db"
            engine = create_sentinel_engine(f"sqlite:///{db_path.as_posix()}")
            try:
                init_db(engine)

                with engine.connect() as conn:
                    journal_mode = conn.execute(text("PRAGMA journal_mode;")).scalar()
                    fk_mode = conn.execute(text("PRAGMA foreign_keys;")).scalar()
                self.assertEqual(str(journal_mode).lower(), "wal")
                self.assertEqual(fk_mode, 1)

                tables = set(inspect(engine).get_table_names())
                expected_tables = {
                    "calls",
                    "conversation_events",
                    "session_states",
                    "policies",
                    "policy_versions",
                    "evaluation_decisions",
                    "audit_logs",
                    "retention_runs",
                }
                self.assertEqual(expected_tables, tables)

                factory = create_session_factory(engine)
                now = datetime.now(timezone.utc)
                with session_scope(factory) as db:
                    db.add(CallRecord(call_id="c1", agent_id="a1", customer_id_hash="hash1"))
                    db.flush()
                    db.add(
                        EvaluationDecision(
                            decision_id="d1",
                            call_id="c1",
                            event_id="e1",
                            speaker="agent",
                            candidate_text="hello",
                            model_version="sentinel-nlp-v1.0.0",
                            policy_bundle_version="1.0.0",
                            policy_decision="ALLOW",
                            intervention_action="ALLOW",
                            final_text="hello",
                            allowed=True,
                            decision_reason="clean",
                            evaluation_duration_ms=10.0,
                        )
                    )
                    db.flush()
                    db.add(
                        AuditLog(
                            audit_id="aud1",
                            decision_id="d1",
                            event_id="e1",
                            call_id="c1",
                            timestamp=now,
                            candidate_response="hello",
                            model_version="sentinel-nlp-v1.0.0",
                            policy_version="1.0.0",
                            final_decision="ALLOW",
                            intervention_action="ALLOW",
                            evaluation_duration_ms=10.0,
                        )
                    )

                # Verify ORM-level immutability on AuditLog
                with self.assertRaises(PermissionError):
                    with session_scope(factory) as db:
                        row = db.get(AuditLog, "aud1")
                        row.final_decision = "BLOCK"

                with self.assertRaises(PermissionError):
                    with session_scope(factory) as db:
                        row = db.get(AuditLog, "aud1")
                        db.delete(row)

                # Verify SQLite trigger-level immutability on raw SQL
                with self.assertRaises(IntegrityError):
                    with engine.begin() as conn:
                        conn.execute(text("UPDATE audit_logs SET final_decision='BLOCK' WHERE audit_id='aud1';"))

                # Verify unique (call_id, event_id) idempotency constraint on audit_logs
                with self.assertRaises(IntegrityError):
                    with session_scope(factory) as db:
                        db.add(
                            AuditLog(
                                audit_id="aud2",
                                decision_id="d1",
                                event_id="e1",
                                call_id="c1",
                                timestamp=now,
                                candidate_response="hello",
                                model_version="sentinel-nlp-v1.0.0",
                                policy_version="1.0.0",
                                final_decision="ALLOW",
                                intervention_action="ALLOW",
                                evaluation_duration_ms=10.0,
                            )
                        )
            finally:
                engine.dispose()


if __name__ == "__main__":
    unittest.main()
