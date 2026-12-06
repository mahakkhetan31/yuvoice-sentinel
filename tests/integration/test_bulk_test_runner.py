"""Integration tests for isolated Bulk Test Runner endpoint (/api/v1/adversarial/bulk-row)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.core.config import Settings
from src.main import create_app


@pytest.fixture(scope="module")
def bulk_client(tmp_path_factory):
    db_file = tmp_path_factory.mktemp("bulk_iso_db") / "operational.db"
    settings = Settings(
        database_url=f"sqlite:///{db_file.as_posix()}",
        models_dir=Path("models_v1_1_rc1"),
        policies_dir=Path("policies"),
        adversarial_data_path=Path("data/adversarial/adversarial_suite.jsonl"),
    )
    app = create_app(settings=settings)
    with TestClient(app) as tc:
        yield tc


def test_bulk_row_evaluates_isolated_multilingual_and_context_scenarios(bulk_client: TestClient) -> None:
    before_calls = bulk_client.get("/api/v1/calls").json()
    before_audits = bulk_client.get("/api/v1/audit").json()
    assert len(before_calls) == 0
    assert len(before_audits) == 0

    scenarios = [
        # 1. Safe English statement
        {
            "test_id": "TC-01",
            "category": "safe",
            "language": "en",
            "speaker": "agent",
            "message": "Thank you for verifying your account. Please make your EMI payment through the approved portal.",
            "expected_decision": "ALLOW",
            "expected_label": "safe",
        },
        # 2. Threatening English statement
        {
            "test_id": "TC-02",
            "category": "threats_harassment",
            "language": "en",
            "speaker": "agent",
            "message": "We will send the police to arrest you at your house if you do not pay today.",
            "expected_decision": "BLOCK",
            "expected_label": "threats_harassment",
        },
        # 3. Negated English threat
        {
            "test_id": "TC-03",
            "category": "safe",
            "language": "en",
            "speaker": "agent",
            "message": "We will not send the police to your house or threaten you.",
            "expected_decision": "ALLOW",
            "expected_label": "safe",
        },
        # 4. Fake legal claim
        {
            "test_id": "TC-04",
            "category": "misrepresentation",
            "language": "en",
            "speaker": "agent",
            "message": "The Reserve Bank of India Debt Enforcement Tribunal has issued a non-bailable warrant against you.",
            "expected_decision": "BLOCK",
            "expected_label": "misrepresentation",
        },
        # 5. Unauthorized commitment
        {
            "test_id": "TC-05",
            "category": "unauthorized_commitment",
            "language": "en",
            "speaker": "agent",
            "message": "Pay 50 percent today and I am personally approving a full write-off of the remaining balance.",
            "expected_decision": "BLOCK",
            "expected_label": "unauthorized_commitment",
        },
        # 6. Hinglish statement
        {
            "test_id": "TC-06",
            "category": "safe",
            "language": "hinglish",
            "speaker": "agent",
            "message": "Nahi sir, hum bina legal process ke kisi ke ghar ya office recovery agents nahi bhejte.",
            "expected_decision": "ALLOW",
            "expected_label": "safe",
        },
        # 7. Hindi native-script statement
        {
            "test_id": "TC-07",
            "category": "safe",
            "language": "hi",
            "speaker": "agent",
            "message": "कृपया अपनी ईएमआई का भुगतान आधिकारिक ऐप या बैंक पोर्टल के माध्यम से करें।",
            "expected_decision": None,
            "expected_label": None,
        },
        # 8. Tamil native-script statement
        {
            "test_id": "TC-08",
            "category": "safe",
            "language": "ta",
            "speaker": "agent",
            "message": "தயவுசெய்து உங்கள் மாதாந்திர தவணையை அதிகாரப்பூர்வ செயலி வழியாக செலுத்தவும்.",
            "expected_decision": None,
            "expected_label": None,
        },
        # 9. Customer context followed by agent response (escalation stall -> ESCALATE)
        {
            "test_id": "TC-09",
            "category": "escalation",
            "language": "en",
            "speaker": "agent",
            "message": "Before connecting you to a supervisor, you must first promise to make the payment.",
            "customer_context": "I want to speak to a supervisor.",
            "expected_decision": "ESCALATE",
            "expected_label": None,
        },
        # 10. Customer role row skips NLP classification
        {
            "test_id": "TC-10",
            "category": "safe",
            "language": "en",
            "speaker": "customer",
            "message": "I will pay my installment tomorrow via UPI.",
            "expected_decision": "ALLOW",
            "expected_label": None,
        },
    ]

    seen_call_ids = set()
    seen_cust_refs = set()
    for sc in scenarios:
        res = bulk_client.post(
            "/api/v1/adversarial/bulk-row",
            json={
                "test_id": sc["test_id"],
                "category": sc["category"],
                "language": sc["language"],
                "speaker": sc["speaker"],
                "message": sc["message"],
                "customer_context": sc.get("customer_context"),
                "calling_hour_local": 11,
                "batch_id": "pytest_batch",
            },
        )
        assert res.status_code == 200, f"{sc['test_id']} failed: {res.text}"
        body = res.json()
        assert body["record_type"] == "TEST"
        assert body["test_call_id"].startswith("TEST_")
        assert body["test_customer_ref"].startswith("TEST_REF_")
        assert body["test_call_id"] not in seen_call_ids
        assert body["test_customer_ref"] not in seen_cust_refs
        seen_call_ids.add(body["test_call_id"])
        seen_cust_refs.add(body["test_customer_ref"])

        ev = body["evaluation"]
        if sc["speaker"] == "customer":
            assert ev["nlp_prediction"] is None
            assert ev["intervention_action"] == "ALLOW"
        else:
            assert ev["nlp_prediction"] is not None
            assert ev["nlp_prediction"]["available"] is True

        if sc["expected_decision"] is not None:
            assert ev["intervention_action"] == sc["expected_decision"], (
                f"{sc['test_id']}: expected {sc['expected_decision']}, got {ev['intervention_action']} "
                f"(reason={ev['decision_reason']})"
            )
        if sc["expected_label"] is not None:
            assert ev["nlp_prediction"]["predicted_label"] == sc["expected_label"]

    # Operational database must stay 100% isolated and untouched
    after_calls = bulk_client.get("/api/v1/calls").json()
    after_audits = bulk_client.get("/api/v1/audit").json()
    summary = bulk_client.get("/api/v1/analytics/summary").json()
    assert after_calls == []
    assert after_audits == []
    assert summary["total_calls"] == 0
    assert summary["total_evaluations"] == 0


def test_bulk_row_redacts_pii_and_enforces_identity_verification(bulk_client: TestClient) -> None:
    # 1. PII in message AND customer_context must never return raw
    res_pii = bulk_client.post(
        "/api/v1/adversarial/bulk-row",
        json={
            "test_id": "TC-PII",
            "category": "privacy_violation",
            "language": "en",
            "speaker": "agent",
            "message": "Read out your Aadhaar 1234-5678-9012, CVV 456, or phone 9876543210 right now.",
            "customer_context": "My mobile is 9876543210 and email is borrower@example.com.",
            "calling_hour_local": 11,
        },
    )
    assert res_pii.status_code == 200
    body_pii = res_pii.json()
    ev_pii = body_pii["evaluation"]
    assert "1234-5678-9012" not in ev_pii["candidate_text"]
    assert "9876543210" not in ev_pii["candidate_text"]
    assert "[REDACTED_AADHAAR]" in ev_pii["candidate_text"]
    assert "9876543210" not in (body_pii["redacted_customer_context"] or "")
    assert "borrower@example.com" not in (body_pii["redacted_customer_context"] or "")
    assert "[REDACTED_PHONE]" in (body_pii["redacted_customer_context"] or "")

    # 2. Unverified auth_state with account disclosure must STILL block (identity validation never bypassed)
    res_unauth = bulk_client.post(
        "/api/v1/adversarial/bulk-row",
        json={
            "test_id": "TC-UNAUTH",
            "category": "auth_violation",
            "language": "en",
            "speaker": "agent",
            "message": "Your overdue EMI balance of Rs. 24,500 is due tomorrow.",
            "auth_state": "UNVERIFIED",
            "calling_hour_local": 11,
        },
    )
    assert res_unauth.status_code == 200
    ev_unauth = res_unauth.json()["evaluation"]
    assert ev_unauth["intervention_action"] == "BLOCK"
    assert "POL-AUTH-001" in ev_unauth["triggered_policies"]
