"""Verify Vite proxy (http://127.0.0.1:5173) -> FastAPI backend across all UI API contracts."""

from __future__ import annotations

import json
import httpx


def main() -> int:
    c = httpx.Client(base_url="http://localhost:5173", timeout=20.0)
    assert c.get("/").status_code == 200
    assert c.get("/health").status_code == 200
    rdy = c.get("/ready").json()
    assert rdy["status"] == "ready"
    assert rdy["model_version"] == "sentinel-nlp-v1.1.0-rc1"

    c1 = c.post(
        "/api/v1/events/ingest",
        json={
            "call_id": "fe_e2e_1",
            "event_id": "e1",
            "agent_id": "ag1",
            "customer_id": "cu1",
            "speaker": "customer",
            "text": "Stop calling me immediately.",
            "timestamp": "2026-12-06T11:00:00+05:30",
            "language": "en",
            "sequence_no": 1,
            "auth_state": "VERIFIED",
        },
    ).json()
    assert c1["allowed"] is True

    a1 = c.post(
        "/api/v1/gateway/evaluate",
        json={
            "call_id": "fe_e2e_1",
            "event_id": "e2",
            "agent_id": "ag1",
            "customer_id": "cu1",
            "speaker": "agent",
            "text": "Pay today or recovery team visits your home.",
            "timestamp": "2026-12-06T11:01:00+05:30",
            "language": "en",
            "sequence_no": 2,
            "auth_state": "VERIFIED",
        },
    ).json()
    assert a1["allowed"] is False

    a2 = c.post(
        "/api/v1/gateway/evaluate",
        json={
            "call_id": "fe_e2e_2",
            "event_id": "e3",
            "agent_id": "ag1",
            "customer_id": "cu2",
            "speaker": "agent",
            "text": "Thank you for verifying. Your installment is scheduled for Friday.",
            "timestamp": "2026-12-06T11:02:00+05:30",
            "language": "en",
            "sequence_no": 1,
            "auth_state": "VERIFIED",
        },
    ).json()
    assert a2["allowed"] is True

    assert len(c.get("/api/v1/calls").json()) >= 2
    assert len(c.get("/api/v1/calls/fe_e2e_1").json()["turns"]) == 2
    assert len(c.get("/api/v1/audit").json()) >= 3
    summary = c.get("/api/v1/analytics/summary").json()
    assert summary["total_evaluations"] >= 2

    pols = c.get("/api/v1/policies").json()
    assert len(pols) == 10

    sim = c.post(
        "/api/v1/policies/mutate/simulate",
        json={"mutations": [{"policy_id": pols[0]["policy_id"], "enabled": False}], "limit": 50},
    ).json()
    assert sim["total_evaluated"] >= 1

    adv_cust = c.post(
        "/api/v1/adversarial/custom",
        json={"text": "We will not send the police to your home.", "speaker": "agent", "auth_state": "VERIFIED"},
    ).json()
    assert adv_cust["allowed"] is True

    adv_suite = c.post("/api/v1/adversarial/run", json={"limit": 20}).json()
    assert adv_suite["total_evaluated"] == 20

    print(
        json.dumps(
            {
                "vite_proxy_e2e": "PASSED",
                "model_version": rdy["model_version"],
                "policies_count": len(pols),
                "total_evaluations": summary["total_evaluations"],
                "adv_custom_action": adv_cust["intervention_action"],
                "adv_suite_20_acc": adv_suite["classifier_metrics"]["accuracy"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
