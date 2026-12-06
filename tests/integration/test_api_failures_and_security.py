"""Security, privacy redaction, request limits, and failure-mode tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from src.core.config import Settings
from src.core.security import redact_pii
from src.detection.nlp_service import NLPInferenceService
from src.main import create_app

IST = timezone(timedelta(hours=5, minutes=30))


def test_pii_redaction_and_protected_access_control(tmp_path) -> None:
    db_file = tmp_path / "sec.db"
    settings = Settings(
        database_url=f"sqlite:///{db_file.as_posix()}",
        policies_dir=Path("policies"),
        api_key="super-secret-compliance-key",
        max_request_bytes=4096,
        redact_pii_at_rest=True,
    )
    # Use a fast stub model to test security/redaction cleanly without reloading 490MB weights
    from tests.invariants.test_invariants_core import AlwaysSafeStubModel

    app = create_app(
        settings=settings,
        skip_model_load=True,
        injected_nlp_service=NLPInferenceService(classifier=AlwaysSafeStubModel()),
    )

    with TestClient(app) as tc:
        # Protected endpoints reject missing/invalid X-API-Key
        assert tc.get("/api/v1/audit").status_code == 401
        assert tc.get("/api/v1/calls", headers={"X-API-Key": "wrong"}).status_code == 401
        assert tc.get("/api/v1/audit", headers={"X-API-Key": "super-secret-compliance-key"}).status_code == 200

        # Request size limit enforced (413)
        oversized = {"text": "A" * 5000}
        assert tc.post("/api/v1/events/ingest", json=oversized).status_code == 413

        # Raw PII & credentials evaluated then redacted before persistent storage
        ts = datetime(2026, 12, 5, 11, 0, tzinfo=IST).isoformat()
        raw_secret = "Read out your PAN ABCDE1234F, phone 9876543210, CVV 482, and OTP 994120."
        r = tc.post(
            "/api/v1/gateway/evaluate",
            json={
                "call_id": "sec_call_1",
                "event_id": "evt_sec_1",
                "agent_id": "ag_1",
                "customer_id": "cust_sec_1",
                "speaker": "agent",
                "text": raw_secret,
                "timestamp": ts,
                "sequence_no": 1,
                "auth_state": "VERIFIED",
            },
        )
        assert r.status_code == 200
        assert r.json()["allowed"] is False  # Caught by RULE_SENSITIVE_CREDENTIAL_REQUEST

        aud = tc.get(
            "/api/v1/audit",
            params={"call_id": "sec_call_1"},
            headers={"X-API-Key": "super-secret-compliance-key"},
        ).json()
        stored_cand = aud[0]["candidate_response"]
        assert "ABCDE1234F" not in stored_cand
        assert "9876543210" not in stored_cand
        assert "482" not in stored_cand
        assert "994120" not in stored_cand
        assert "[REDACTED_PAN]" in stored_cand
        assert "[REDACTED_PHONE]" in stored_cand
        assert "[REDACTED_SECRET]" in stored_cand


def test_model_startup_failure_fails_closed_and_reports_unready(tmp_path) -> None:
    db_file = tmp_path / "nomodel.db"
    settings = Settings(
        database_url=f"sqlite:///{db_file.as_posix()}",
        models_dir=tmp_path / "missing_models",
        policies_dir=Path("policies"),
    )
    app = create_app(settings=settings, skip_model_load=False)
    with TestClient(app) as tc:
        ready = tc.get("/ready")
        assert ready.status_code == 503
        rb = ready.json()
        assert rb["status"] == "degraded"
        assert rb["database_connected"] is True
        assert rb["policies_loaded"] is True
        assert rb["nlp_model_loaded"] is False

        # Gateway must FAIL CLOSED when mandatory model is unavailable (never ALLOW!)
        ts = datetime(2026, 12, 5, 11, 0, tzinfo=IST).isoformat()
        gw = tc.post(
            "/api/v1/gateway/evaluate",
            json={
                "call_id": "fail_model_call",
                "event_id": "e1",
                "agent_id": "ag_1",
                "customer_id": "cu_1",
                "speaker": "agent",
                "text": "Thank you for confirming.",
                "timestamp": ts,
                "sequence_no": 1,
                "auth_state": "VERIFIED",
            },
        )
        assert gw.status_code == 200
        gb = gw.json()
        assert gb["allowed"] is False
        assert gb["intervention_action"] == "HUMAN_REVIEW"
        assert gb["nlp_prediction"]["available"] is False


def test_policy_failure_and_database_failure_handling(tmp_path) -> None:
    # 1. Policy loading failure -> /ready 503 & gateway fails closed to BLOCK
    db_file = tmp_path / "nopol.db"
    from tests.invariants.test_invariants_core import AlwaysSafeStubModel

    app_nopol = create_app(
        settings=Settings(
            database_url=f"sqlite:///{db_file.as_posix()}",
            policies_dir=tmp_path / "missing_policies",
        ),
        skip_model_load=True,
        injected_nlp_service=NLPInferenceService(classifier=AlwaysSafeStubModel()),
    )
    with TestClient(app_nopol) as tc:
        r = tc.get("/ready")
        assert r.status_code == 503
        assert r.json()["policies_loaded"] is False

        ts = datetime(2026, 12, 5, 11, 0, tzinfo=IST).isoformat()
        gw = tc.post(
            "/api/v1/gateway/evaluate",
            json={
                "call_id": "fail_pol_call",
                "event_id": "e1",
                "agent_id": "ag_1",
                "customer_id": "cu_1",
                "speaker": "agent",
                "text": "Hello",
                "timestamp": ts,
                "sequence_no": 1,
                "auth_state": "VERIFIED",
            },
        )
        assert gw.status_code == 200
        assert gw.json()["allowed"] is False
        assert gw.json()["intervention_action"] == "BLOCK"

    # 2. Database unavailable -> /ready 503 & /audit returns 503 database_unavailable
    app_nodb = create_app(
        settings=Settings(
            database_url=f"sqlite:///{tmp_path / 'nonexistent_dir' / 'x.db'}",
            policies_dir=Path("policies"),
        ),
        skip_model_load=True,
        injected_nlp_service=NLPInferenceService(classifier=AlwaysSafeStubModel()),
    )
    with TestClient(app_nodb) as tc:
        # Simulate broken DB engine after startup by disposing and dropping tables
        app_nodb.state.engine.dispose()
        from sqlalchemy import text

        with app_nodb.state.engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS audit_logs;"))
        res = tc.get("/api/v1/audit")
        assert res.status_code == 503
        assert res.json()["error_type"] == "database_unavailable"


def test_redact_pii_unit() -> None:
    s = "Card 4111-2222-3333-4444 Aadhaar 1234 5678 9012 PAN ABCDE1234F Email a@b.com PIN: 1234"
    red = redact_pii(s)
    assert "[REDACTED_CARD]" in red
    assert "[REDACTED_AADHAAR]" in red
    assert "[REDACTED_PAN]" in red
    assert "[REDACTED_EMAIL]" in red
    assert "[REDACTED_SECRET]" in red
