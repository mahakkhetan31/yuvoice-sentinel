"""Step 4 security hardening, production auth defaults, metadata redaction, and retention tests."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select, update

from src.core.config import Settings
from src.database.engine import session_scope
from src.database.models import (
    AuditLog,
    CallRecord,
    ConversationEvent,
    RetentionRunLog,
    SessionState,
)
from src.detection.nlp_service import NLPInferenceService
from src.main import create_app
from tests.invariants.test_invariants_core import AlwaysSafeStubModel

UTC = timezone.utc


def test_production_settings_enforce_api_key_cors_and_no_fallback() -> None:
    with pytest.raises(ValidationError, match="SENTINEL_API_KEY"):
        Settings(environment="production")

    with pytest.raises(ValidationError, match="SENTINEL_API_KEY"):
        Settings(environment="production", api_key="short-key")

    with pytest.raises(ValidationError, match="placeholder"):
        Settings(environment="production", api_key="sentinel-dev-key")

    with pytest.raises(ValidationError, match="Wildcard CORS"):
        Settings(
            environment="production",
            api_key="prod-secret-key-minimum-length",
            cors_origins=["*"],
        )

    with pytest.raises(ValidationError, match="allow_silent_model_fallback"):
        Settings(
            environment="production",
            api_key="prod-secret-key-minimum-length",
            allow_silent_model_fallback=True,
        )

    valid_prod = Settings(
        environment="production",
        api_key="prod-secret-key-minimum-length",
        cors_origins=["https://sentinel.internal"],
    )
    assert valid_prod.environment == "production"


def test_production_api_auth_all_endpoints_and_security_headers(tmp_path) -> None:
    db_file = tmp_path / "prod_sec.db"
    settings = Settings(
        environment="production",
        database_url=f"sqlite:///{db_file.as_posix()}",
        policies_dir=Path("policies"),
        api_key="prod-sentinel-key-2026-secure",
        cors_origins=["https://console.sentinel.local"],
    )
    app = create_app(
        settings=settings,
        skip_model_load=True,
        injected_nlp_service=NLPInferenceService(classifier=AlwaysSafeStubModel()),
    )

    with TestClient(app) as tc:
        # Health probe open and emits security headers
        h = tc.get("/health")
        assert h.status_code == 200
        assert h.headers.get("x-content-type-options") == "nosniff"
        assert h.headers.get("x-frame-options") == "DENY"
        assert h.headers.get("cache-control") == "no-store"

        # Runtime & protected routes reject missing/bad key in production
        payload = {
            "call_id": "prod_c1",
            "event_id": "prod_e1",
            "agent_id": "ag_1",
            "customer_id": "cust_1",
            "speaker": "agent",
            "text": "Your EMI reminder is due tomorrow.",
            "timestamp": datetime(2026, 12, 5, 11, 0, tzinfo=UTC).isoformat(),
            "sequence_no": 1,
            "auth_state": "VERIFIED",
        }
        assert tc.post("/api/v1/gateway/evaluate", json=payload).status_code == 401
        assert tc.post("/api/v1/events/ingest", json=payload).status_code == 401
        assert tc.get("/api/v1/policies").status_code == 401
        assert tc.post("/api/v1/admin/retention/run", json={"dry_run": True}).status_code == 401

        # Valid key succeeds
        headers = {"X-API-Key": "prod-sentinel-key-2026-secure"}
        ok_resp = tc.post("/api/v1/gateway/evaluate", json=payload, headers=headers)
        assert ok_resp.status_code == 200
        assert ok_resp.json()["allowed"] is True
        assert tc.get("/api/v1/policies", headers=headers).status_code == 200


def test_metadata_pii_redaction_and_data_retention_lifecycle(tmp_path) -> None:
    db_file = tmp_path / "retention.db"
    settings = Settings(
        environment="development",
        database_url=f"sqlite:///{db_file.as_posix()}",
        policies_dir=Path("policies"),
        api_key="admin-retention-key-1234",
        redact_pii_at_rest=True,
        conversation_retention_days=90,
        audit_retention_days=365,
    )
    app = create_app(
        settings=settings,
        skip_model_load=True,
        injected_nlp_service=NLPInferenceService(classifier=AlwaysSafeStubModel()),
    )
    headers = {"X-API-Key": "admin-retention-key-1234"}

    with TestClient(app) as tc:
        now = datetime.now(UTC)
        old_ts = (now - timedelta(days=120)).replace(hour=11, minute=0, second=0, microsecond=0)
        recent_ts = (now - timedelta(days=5)).replace(hour=11, minute=0, second=0, microsecond=0)

        # Ingest old call with PII in both text and metadata
        r_old = tc.post(
            "/api/v1/gateway/evaluate",
            json={
                "call_id": "old_call_120d",
                "event_id": "evt_old_1",
                "agent_id": "ag_old",
                "customer_id": "cust_old_secret",
                "speaker": "agent",
                "text": "Verify phone 9876543210 and OTP 554433 please.",
                "timestamp": old_ts.isoformat(),
                "sequence_no": 1,
                "auth_state": "VERIFIED",
                "metadata": {"alt_phone": "9988776655", "pan": "ABCDE1234F"},
            },
        )
        assert r_old.status_code == 200

        # Ingest recent call within retention window
        r_new = tc.post(
            "/api/v1/gateway/evaluate",
            json={
                "call_id": "recent_call_5d",
                "event_id": "evt_new_1",
                "agent_id": "ag_new",
                "customer_id": "cust_new",
                "speaker": "agent",
                "text": "Your installment reminder is confirmed.",
                "timestamp": recent_ts.isoformat(),
                "sequence_no": 1,
                "auth_state": "VERIFIED",
            },
        )
        assert r_new.status_code == 200

        # Force old SessionState.updated_at to old_ts (onupdate sets utcnow at insert)
        with session_scope(app.state.session_factory) as db:
            db.execute(
                update(SessionState)
                .where(SessionState.call_id == "old_call_120d")
                .values(updated_at=old_ts)
            )
            db.execute(
                update(CallRecord)
                .where(CallRecord.call_id == "old_call_120d")
                .values(updated_at=old_ts)
            )
            ev_old = db.execute(
                select(ConversationEvent).where(ConversationEvent.call_id == "old_call_120d")
            ).scalar_one()
            meta_stored = json.loads(ev_old.metadata_json)
            assert meta_stored["alt_phone"] == "[REDACTED_PHONE]"
            assert meta_stored["pan"] == "[REDACTED_PAN]"

        # Dry run reports counts without mutating DB
        dry = tc.post(
            "/api/v1/admin/retention/run",
            json={"dry_run": True, "triggered_by": "pytest_dry"},
            headers=headers,
        )
        assert dry.status_code == 200
        dry_body = dry.json()
        assert dry_body["dry_run"] is True
        assert dry_body["events_purged"] == 1
        assert dry_body["sessions_purged"] == 1
        assert dry_body["calls_anonymized"] == 1
        assert dry_body["audit_records_preserved"] == 2

        with session_scope(app.state.session_factory) as db:
            assert db.execute(select(func.count(ConversationEvent.id))).scalar_one() == 2

        # Live retention run purges expired conversation payloads, anonymizes old call, preserves ALL audit_logs
        live = tc.post(
            "/api/v1/admin/retention/run",
            json={"dry_run": False, "triggered_by": "pytest_live"},
            headers=headers,
        )
        assert live.status_code == 200
        live_body = live.json()
        assert live_body["dry_run"] is False
        assert live_body["events_purged"] == 1
        assert live_body["sessions_purged"] == 1
        assert live_body["calls_anonymized"] == 1
        assert live_body["audit_records_preserved"] == 2

        with session_scope(app.state.session_factory) as db:
            remaining_events = db.execute(select(ConversationEvent)).scalars().all()
            assert len(remaining_events) == 1
            assert remaining_events[0].call_id == "recent_call_5d"

            remaining_sessions = db.execute(select(SessionState)).scalars().all()
            assert len(remaining_sessions) == 1
            assert remaining_sessions[0].call_id == "recent_call_5d"

            old_call = db.get(CallRecord, "old_call_120d")
            assert old_call is not None
            assert old_call.customer_id_hash.startswith("ANONYMIZED_")
            assert old_call.status == "PURGED"

            # Audit logs MUST remain completely intact and immutable
            assert db.execute(select(func.count(AuditLog.audit_id))).scalar_one() == 2

            # RetentionRunLog is also append-only
            run_row = db.execute(select(RetentionRunLog).limit(1)).scalar_one()
            run_row.events_purged = 999
            with pytest.raises(PermissionError, match="append-only"):
                db.flush()
            db.rollback()

        runs = tc.get("/api/v1/admin/retention/runs", headers=headers)
        assert runs.status_code == 200
        assert len(runs.json()) == 2
