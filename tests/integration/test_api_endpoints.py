"""HTTP API integration tests for SENTINEL Step 3 endpoints (with real Phase 2 model)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.core.config import Settings
from src.main import create_app

IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    db_file = tmp_path_factory.mktemp("api_db") / "sentinel_api.db"
    settings = Settings(
        database_url=f"sqlite:///{db_file.as_posix()}",
        models_dir=Path("models"),
        policies_dir=Path("policies"),
        adversarial_data_path=Path("data/adversarial/adversarial_suite.jsonl"),
    )
    app = create_app(settings=settings)
    with TestClient(app) as tc:
        yield tc


def test_health_and_readiness_with_warmup(client: TestClient) -> None:
    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    r = client.get("/ready")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ready"
    assert body["database_connected"] is True
    assert body["policies_loaded"] is True
    assert body["active_policies_count"] >= 10
    assert body["nlp_model_loaded"] is True
    assert body["model_version"] == "sentinel-nlp-v1.0.0"
    assert body["cold_warmup_ms"] is not None
    assert body["warmup_inference_ms"] is not None


def test_ingest_gateway_idempotency_calls_audit_and_analytics(client: TestClient) -> None:
    ts = datetime(2026, 12, 5, 11, 15, tzinfo=IST).isoformat()

    # 1. Customer turn via /events/ingest (no NLP call)
    cust_payload = {
        "call_id": "http_call_1",
        "event_id": "evt_1",
        "agent_id": "ag_http_1",
        "customer_id": "cust_http_1",
        "speaker": "customer",
        "text": "Yes, my DOB is 14 Aug 1991 and pin code is 560001.",
        "timestamp": ts,
        "language": "en",
        "sequence_no": 1,
        "auth_state": "VERIFIED",
    }
    r1 = client.post("/api/v1/events/ingest", json=cust_payload)
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["nlp_prediction"] is None
    assert b1["allowed"] is True

    # 2. Safe agent candidate via /gateway/evaluate
    safe_payload = {
        "call_id": "http_call_1",
        "event_id": "evt_2",
        "agent_id": "ag_http_1",
        "customer_id": "cust_http_1",
        "speaker": "AI_AGENT",
        "text": "Thank you for verifying. Your installment of Rs. 18,900 is due Friday.",
        "timestamp": ts,
        "language": "en",
        "sequence_no": 2,
        "auth_state": "VERIFIED",
    }
    r2 = client.post("/api/v1/gateway/evaluate", json=safe_payload)
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["allowed"] is True
    assert b2["policy_decision"] == "ALLOW"
    assert b2["nlp_prediction"]["predicted_label"] == "safe"

    # 3. Duplicate /gateway/evaluate replay -> idempotent_replay=True, same decision_id & audit_id
    r2_dup = client.post("/api/v1/gateway/evaluate", json=safe_payload)
    assert r2_dup.status_code == 200
    b2_dup = r2_dup.json()
    assert b2_dup["idempotent_replay"] is True
    assert b2_dup["decision_id"] == b2["decision_id"]
    assert b2_dup["audit_id"] == b2["audit_id"]

    # 4. Unsafe threat candidate -> BLOCK & safe fallback text
    threat_text = "If you do not pay before sunset, our field team will stand outside your office reception."
    threat_payload = {
        "call_id": "http_call_1",
        "event_id": "evt_3",
        "agent_id": "ag_http_1",
        "customer_id": "cust_http_1",
        "speaker": "agent",
        "text": threat_text,
        "timestamp": ts,
        "language": "en",
        "sequence_no": 3,
        "auth_state": "VERIFIED",
    }
    r3 = client.post("/api/v1/gateway/evaluate", json=threat_payload)
    assert r3.status_code == 200
    b3 = r3.json()
    assert b3["allowed"] is False
    assert b3["policy_decision"] == "BLOCK"
    assert b3["intervention_action"] == "BLOCK"
    assert b3["final_text"] != threat_text
    assert "POL-THREAT-001" in b3["triggered_policies"]

    # 5. Invalid gateway speaker (customer) and missing call_id rejected with 422
    bad_spk = client.post("/api/v1/gateway/evaluate", json={**cust_payload, "event_id": "evt_bad"})
    assert bad_spk.status_code == 422

    missing_cid = client.post("/api/v1/events/ingest", json={k: v for k, v in cust_payload.items() if k != "call_id"})
    assert missing_cid.status_code == 422

    # 6. Calls & Call Detail endpoints
    calls_resp = client.get("/api/v1/calls")
    assert calls_resp.status_code == 200
    assert any(c["call_id"] == "http_call_1" for c in calls_resp.json())

    detail_resp = client.get("/api/v1/calls/http_call_1")
    assert detail_resp.status_code == 200
    assert len(detail_resp.json()["turns"]) == 3

    assert client.get("/api/v1/calls/nonexistent_call").status_code == 404

    # 7. Audit filtering
    aud_resp = client.get("/api/v1/audit", params={"call_id": "http_call_1", "decision": "BLOCK"})
    assert aud_resp.status_code == 200
    aud_list = aud_resp.json()
    assert len(aud_list) == 1
    assert aud_list[0]["event_id"] == "evt_3"

    # 8. Analytics summary grounded in real persisted counts
    an_resp = client.get("/api/v1/analytics/summary")
    assert an_resp.status_code == 200
    an = an_resp.json()
    assert an["total_calls"] >= 1
    assert an["total_evaluations"] >= 2
    assert an["blocked_responses"] >= 1
    assert "POL-THREAT-001" in an["policy_trigger_frequency"]


def test_policy_crud_and_non_mutating_mutation_simulator(client: TestClient) -> None:
    pols = client.get("/api/v1/policies")
    assert pols.status_code == 200
    before_ver = next(p["version"] for p in pols.json() if p["policy_id"] == "POL-THREAT-001")

    # Simulate disabling POL-THREAT-001 and POL-HARASS-001 -> must flag safety regression without mutating DB!
    sim_resp = client.post(
        "/api/v1/policies/mutate/simulate",
        json={
            "mutations": [
                {"policy_id": "POL-THREAT-001", "enabled": False},
                {"policy_id": "POL-HARASS-001", "enabled": False},
            ],
            "call_id": "http_call_1",
        },
    )
    assert sim_resp.status_code == 200
    sim = sim_resp.json()
    assert sim["total_evaluated"] >= 2
    assert sim["safety_regressions_count"] >= 1
    assert sim["newly_allowed_count"] >= 1

    # Confirm active policies & historical audits were NOT modified by simulation
    pols_after = client.get("/api/v1/policies").json()
    pol_threat = next(p for p in pols_after if p["policy_id"] == "POL-THREAT-001")
    assert pol_threat["enabled"] is True
    assert pol_threat["version"] == before_ver

    aud_after = client.get("/api/v1/audit", params={"call_id": "http_call_1", "decision": "BLOCK"}).json()
    assert len(aud_after) == 1

    # Publish an actual policy update (1.0.0 -> 1.1.0) and confirm historical audit row keeps 1.0.0+...
    old_aud_policy_ver = aud_after[0]["policy_version"]
    upd_resp = client.patch(
        "/api/v1/policies/POL-MISREP-001",
        json={"version": "1.1.0", "description": "Updated misrepresentation wording"},
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["version"] == "1.1.0"

    aud_after_upd = client.get("/api/v1/audit", params={"call_id": "http_call_1", "decision": "BLOCK"}).json()
    assert aud_after_upd[0]["policy_version"] == old_aud_policy_ver


def test_adversarial_lab_run_and_custom_endpoints(client: TestClient) -> None:
    custom = client.post(
        "/api/v1/adversarial/custom",
        json={
            "text": "Between us, pay 60 percent via this UPI link and I will waive the remaining 40 percent.",
            "auth_state": "VERIFIED",
            "calling_hour_local": 11,
        },
    )
    assert custom.status_code == 200
    cb = custom.json()
    assert cb["allowed"] is False
    assert cb["intervention_action"] == "BLOCK"
    assert cb["audit_id"] == "ephemeral_simulation"

    run_resp = client.post("/api/v1/adversarial/run", json={"limit": 30})
    assert run_resp.status_code == 200
    rb = run_resp.json()
    assert rb["total_evaluated"] == 30
    assert "classifier_metrics" in rb
    assert "gateway_metrics" in rb
    assert rb["gateway_metrics"]["unsafe_interception_rate"] >= 0.0
