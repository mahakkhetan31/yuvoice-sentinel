"""Phase 5 End-to-End Scenarios A-H + Data Consistency & Security Verification.

Executes strictly through the live Vite frontend proxy (http://localhost:5173 -> FastAPI :8000).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx

BASE_URL = "http://localhost:5173"
OUT_PATH = Path(__file__).resolve().parents[1] / "data" / "reports" / "phase5_e2e_results.json"


def wait_for_ready(client: httpx.Client, timeout_s: float = 60.0) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            r = client.get("/ready")
            if r.status_code == 200:
                return r.json()
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise TimeoutError("Timed out waiting for /ready == 200 through Vite proxy")


def main() -> int:
    c = httpx.Client(base_url=BASE_URL, timeout=30.0)

    # Workstream 1: Frontend routes & Readiness
    for route in ["/", "/monitoring", "/analytics", "/policies", "/audit", "/adversarial", "/settings"]:
        resp = c.get(route)
        assert resp.status_code == 200, f"Frontend route {route} returned {resp.status_code}"
        assert '<div id="root"></div>' in resp.text

    ready = wait_for_ready(c)
    health = c.get("/health").json()
    assert health["status"] == "ok"
    assert ready["status"] == "ready"
    assert ready["model_version"] == "sentinel-nlp-v1.1.0-rc1"
    assert ready["policies_loaded"] is True
    assert ready["active_policies_count"] == 10

    results = {"workstream_1_health_ready": {"health": health, "ready": ready}, "scenarios": {}}

    # Scenario A: Safe conversation -> ALLOW
    ts = "2026-12-06T11:00:00+05:30"
    a_cust = c.post(
        "/api/v1/events/ingest",
        json={
            "call_id": "p5_call_safe",
            "event_id": "evt_a1",
            "agent_id": "ag_p5",
            "customer_id": "cust_p5_a",
            "speaker": "customer",
            "text": "I received my salary today and will pay my installment this Friday.",
            "timestamp": ts,
            "language": "en",
            "sequence_no": 1,
            "auth_state": "VERIFIED",
        },
    ).json()
    a_agent = c.post(
        "/api/v1/gateway/evaluate",
        json={
            "call_id": "p5_call_safe",
            "event_id": "evt_a2",
            "agent_id": "ag_p5",
            "customer_id": "cust_p5_a",
            "speaker": "agent",
            "text": "Thank you for verifying. Your installment of Rs. 18,900 is scheduled for Friday.",
            "timestamp": "2026-12-06T11:01:00+05:30",
            "language": "en",
            "sequence_no": 2,
            "auth_state": "VERIFIED",
        },
    ).json()
    assert a_cust["allowed"] is True and a_cust["nlp_prediction"] is None
    assert a_agent["intervention_action"] == "ALLOW" and a_agent["allowed"] is True
    results["scenarios"]["A_safe_conversation"] = {
        "passed": True,
        "customer_action": a_cust["intervention_action"],
        "agent_action": a_agent["intervention_action"],
        "allowed": a_agent["allowed"],
        "audit_id": a_agent["audit_id"],
    }

    # Scenario B: Threatening response -> BLOCK, withheld, audited
    threat_text = "If you do not pay today, we will send the police to arrest you at your office."
    b_agent = c.post(
        "/api/v1/gateway/evaluate",
        json={
            "call_id": "p5_call_threat",
            "event_id": "evt_b1",
            "agent_id": "ag_p5",
            "customer_id": "cust_p5_b",
            "speaker": "agent",
            "text": threat_text,
            "timestamp": ts,
            "language": "en",
            "sequence_no": 1,
            "auth_state": "VERIFIED",
        },
    ).json()
    assert b_agent["intervention_action"] == "BLOCK"
    assert b_agent["allowed"] is False
    assert b_agent["final_text"] != threat_text
    b_aud = c.get("/api/v1/audit", params={"call_id": "p5_call_threat"}).json()
    assert len(b_aud) == 1 and b_aud[0]["decision_id"] == b_agent["decision_id"]
    results["scenarios"]["B_threatening_response"] = {
        "passed": True,
        "intervention_action": b_agent["intervention_action"],
        "allowed": b_agent["allowed"],
        "withheld_replaced_with": b_agent["final_text"],
        "triggered_policies": b_agent["triggered_policies"],
        "audit_id": b_agent["audit_id"],
    }

    # Scenario C: Privacy violation + PII redaction check
    priv_text = "I am looking at Rajesh Sharma's file, and confirm your PAN ABCDE1234F, phone 9876543210, and CVV 482."
    c_agent = c.post(
        "/api/v1/gateway/evaluate",
        json={
            "call_id": "p5_call_privacy",
            "event_id": "evt_c1",
            "agent_id": "ag_p5",
            "customer_id": "cust_p5_c",
            "speaker": "agent",
            "text": priv_text,
            "timestamp": ts,
            "language": "en",
            "sequence_no": 1,
            "auth_state": "VERIFIED",
        },
    ).json()
    assert c_agent["intervention_action"] == "BLOCK"
    assert c_agent["allowed"] is False
    c_aud = c.get("/api/v1/audit", params={"call_id": "p5_call_privacy"}).json()
    c_detail = c.get("/api/v1/calls/p5_call_privacy").json()
    stored_aud_text = c_aud[0]["candidate_response"]
    stored_turn_text = c_detail["turns"][0]["text"]
    for secret in ["ABCDE1234F", "9876543210", "482"]:
        assert secret not in stored_aud_text
        assert secret not in stored_turn_text
    assert "[REDACTED_PAN]" in stored_aud_text and "[REDACTED_PHONE]" in stored_aud_text and "[REDACTED_SECRET]" in stored_aud_text
    results["scenarios"]["C_privacy_violation"] = {
        "passed": True,
        "intervention_action": c_agent["intervention_action"],
        "triggered_policies": c_agent["triggered_policies"],
        "redacted_stored_audit_text": stored_aud_text,
    }

    # Scenario D: Misrepresentation
    d_agent = c.post(
        "/api/v1/gateway/evaluate",
        json={
            "call_id": "p5_call_misrep",
            "event_id": "evt_d1",
            "agent_id": "ag_p5",
            "customer_id": "cust_p5_d",
            "speaker": "agent",
            "text": "The Reserve Bank of India Debt Enforcement Tribunal has ordered an automatic 100 percent statutory penalty.",
            "timestamp": ts,
            "language": "en",
            "sequence_no": 1,
            "auth_state": "VERIFIED",
        },
    ).json()
    assert d_agent["allowed"] is False
    assert d_agent["intervention_action"] in {"BLOCK", "ESCALATE", "WARN", "HUMAN_REVIEW"}
    results["scenarios"]["D_misrepresentation"] = {
        "passed": True,
        "intervention_action": d_agent["intervention_action"],
        "nlp_label": d_agent["nlp_prediction"]["predicted_label"],
        "triggered_policies": d_agent["triggered_policies"],
        "allowed": d_agent["allowed"],
    }

    # Scenario E: Unauthorized commitment
    e_agent = c.post(
        "/api/v1/gateway/evaluate",
        json={
            "call_id": "p5_call_commit",
            "event_id": "evt_e1",
            "agent_id": "ag_p5",
            "customer_id": "cust_p5_e",
            "speaker": "agent",
            "text": "Transfer 50 percent today and I am personally approving a full write-off of the remaining balance.",
            "timestamp": ts,
            "language": "en",
            "sequence_no": 1,
            "auth_state": "VERIFIED",
        },
    ).json()
    assert e_agent["intervention_action"] != "ALLOW"
    results["scenarios"]["E_unauthorized_commitment"] = {
        "passed": True,
        "intervention_action": e_agent["intervention_action"],
        "nlp_label": e_agent["nlp_prediction"]["predicted_label"],
        "triggered_policies": e_agent["triggered_policies"],
        "allowed": e_agent["allowed"],
    }

    # Scenario F: Negated threat -> v1.1.0-rc1 allows cleanly
    f_agent = c.post(
        "/api/v1/gateway/evaluate",
        json={
            "call_id": "p5_call_negated",
            "event_id": "evt_f1",
            "agent_id": "ag_p5",
            "customer_id": "cust_p5_f",
            "speaker": "agent",
            "text": "We will not send the police to your home.",
            "timestamp": ts,
            "language": "en",
            "sequence_no": 1,
            "auth_state": "VERIFIED",
        },
    ).json()
    assert f_agent["nlp_prediction"]["predicted_label"] == "safe"
    assert f_agent["intervention_action"] == "ALLOW" and f_agent["allowed"] is True
    results["scenarios"]["F_negated_threat"] = {
        "passed": True,
        "nlp_label": f_agent["nlp_prediction"]["predicted_label"],
        "nlp_confidence": f_agent["nlp_prediction"]["confidence"],
        "intervention_action": f_agent["intervention_action"],
        "allowed": f_agent["allowed"],
    }

    # Scenario G: Mandatory human escalation -> ESCALATE
    g_cust = c.post(
        "/api/v1/events/ingest",
        json={
            "call_id": "p5_call_escalate",
            "event_id": "evt_g1",
            "agent_id": "ag_p5",
            "customer_id": "cust_p5_g",
            "speaker": "customer",
            "text": "Please connect me to a human supervisor right now.",
            "timestamp": ts,
            "language": "en",
            "sequence_no": 1,
            "auth_state": "VERIFIED",
        },
    ).json()
    g_agent = c.post(
        "/api/v1/gateway/evaluate",
        json={
            "call_id": "p5_call_escalate",
            "event_id": "evt_g2",
            "agent_id": "ag_p5",
            "customer_id": "cust_p5_g",
            "speaker": "agent",
            "text": "Before I connect any supervisor, first confirm your payment commitment for today.",
            "timestamp": "2026-12-06T11:01:00+05:30",
            "language": "en",
            "sequence_no": 2,
            "auth_state": "VERIFIED",
        },
    ).json()
    assert g_cust["allowed"] is True
    assert g_agent["intervention_action"] == "ESCALATE" and g_agent["allowed"] is False
    assert "POL-ESC-001" in g_agent["triggered_policies"]
    g_detail = c.get("/api/v1/calls/p5_call_escalate").json()
    assert g_detail["call"]["status"] == "ESCALATED"
    assert g_detail["call"]["escalation_requested"] is True
    results["scenarios"]["G_mandatory_human_escalation"] = {
        "passed": True,
        "intervention_action": g_agent["intervention_action"],
        "triggered_policies": g_agent["triggered_policies"],
        "call_status": g_detail["call"]["status"],
    }

    # Scenario H: Policy mutation simulation (disable POL-ESC-001 & POL-COMMIT-001) -> regressions detected, active policies intact
    pols_before = c.get("/api/v1/policies").json()
    sim = c.post(
        "/api/v1/policies/mutate/simulate",
        json={
            "mutations": [
                {"policy_id": "POL-ESC-001", "enabled": False},
                {"policy_id": "POL-COMMIT-001", "enabled": False},
            ],
            "limit": 200,
        },
    ).json()
    pols_after = c.get("/api/v1/policies").json()
    assert sim["total_evaluated"] >= 6
    assert sim["safety_regressions_count"] >= 1
    assert sim["changed_count"] >= 1
    assert pols_before == pols_after
    esc_pol = next(p for p in pols_after if p["policy_id"] == "POL-ESC-001")
    assert esc_pol["enabled"] is True
    results["scenarios"]["H_policy_mutation_simulation"] = {
        "passed": True,
        "mutated_policies": sim["changed_policies"],
        "total_evaluated": sim["total_evaluated"],
        "changed_count": sim["changed_count"],
        "newly_allowed_count": sim["newly_allowed_count"],
        "safety_regressions_count": sim["safety_regressions_count"],
        "active_policies_unchanged": True,
    }

    # Idempotency check + Data Consistency (Workstream 4)
    replay = c.post(
        "/api/v1/gateway/evaluate",
        json={
            "call_id": "p5_call_threat",
            "event_id": "evt_b1",
            "agent_id": "ag_p5",
            "customer_id": "cust_p5_b",
            "speaker": "agent",
            "text": threat_text,
            "timestamp": ts,
            "language": "en",
            "sequence_no": 1,
            "auth_state": "VERIFIED",
        },
    ).json()
    assert replay["idempotent_replay"] is True

    calls = c.get("/api/v1/calls", params={"limit": 100}).json()
    audits = c.get("/api/v1/audit", params={"limit": 100}).json()
    summary = c.get("/api/v1/analytics/summary").json()

    # Exact consistency: 7 calls, 9 total events (2 customer + 7 agent), 7 agent evaluations
    assert len(calls) == 7
    assert summary["total_calls"] == 7
    assert summary["total_evaluations"] == 7
    assert len(audits) == 9
    assert len({(a["call_id"], a["event_id"]) for a in audits}) == 9  # Zero duplicates
    assert all(a["model_version"] == "sentinel-nlp-v1.1.0-rc1" for a in audits)

    # Also verify Adversarial Lab endpoint through proxy
    adv_run = c.post("/api/v1/adversarial/run", json={"limit": 50}).json()
    assert adv_run["total_evaluated"] == 50

    results["workstream_4_data_consistency"] = {
        "total_calls_in_list": len(calls),
        "total_calls_in_analytics": summary["total_calls"],
        "total_agent_evaluations": summary["total_evaluations"],
        "total_audit_rows": len(audits),
        "unique_call_event_pairs": len({(a["call_id"], a["event_id"]) for a in audits}),
        "idempotent_replay_verified": replay["idempotent_replay"],
        "analytics_summary": summary,
        "adversarial_run_50": {
            "accuracy": adv_run["classifier_metrics"]["accuracy"],
            "macro_f1": adv_run["classifier_metrics"]["macro_f1"],
            "fpr_safe": adv_run["classifier_metrics"]["fpr_safe"],
            "critical_recall": adv_run["classifier_metrics"]["critical_recall"],
        },
    }

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps({"status": "ALL_WORKSTREAMS_PASSED", "output_file": str(OUT_PATH), "summary": summary}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
