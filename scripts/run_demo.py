"""One-command clean startup and sample evaluation runner for SENTINEL.

Builds/initializes an isolated SQLite database from scratch, boots the FastAPI
server with `sentinel-nlp-v1.1.0-rc1`, waits for `/ready`, executes sample
compliance evaluations (safe, violation, negated threat, PII redaction,
escalation, dry-run simulation, and isolated bulk-row test), and exits cleanly
well under the 3-minute budget.
"""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.retrieve_models import ensure_backbone_available  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def run_end_to_end_sample() -> int:
    t_total0 = time.perf_counter()
    ensure_backbone_available()

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "sentinel_eval.db"
        port = _free_port()
        env = os.environ.copy()
        env.update(
            {
                "SENTINEL_ENV": "development",
                "SENTINEL_DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
                "SENTINEL_MODELS_DIR": "models_v1_1_rc1",
                "SENTINEL_POLICIES_DIR": "policies",
                "SENTINEL_ADVERSARIAL_PATH": "data/adversarial/adversarial_suite.jsonl",
            }
        )

        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "src.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--workers",
                "1",
            ],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

        base_url = f"http://127.0.0.1:{port}"
        try:
            ready = None
            deadline = time.monotonic() + 90.0
            with httpx.Client(base_url=base_url, timeout=10.0) as client:
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        out = proc.stdout.read() if proc.stdout else ""
                        raise RuntimeError(f"uvicorn exited unexpectedly:\n{out}")
                    try:
                        resp = client.get("/ready")
                        if resp.status_code == 200:
                            ready = resp.json()
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.5)

                if ready is None or ready.get("status") != "ready":
                    raise TimeoutError("Backend /ready probe did not become ready within 90s")

                startup_s = round(time.perf_counter() - t_total0, 2)
                print(
                    f"[SENTINEL] Ready in {startup_s}s | model={ready['model_version']} | "
                    f"policies={ready['active_policies_count']} ({ready['policy_bundle_version']})"
                )

                ts = "2026-12-06T11:30:00+05:30"
                # 1. Customer utterance -> context-only ALLOW
                r1 = client.post(
                    "/api/v1/events/ingest",
                    json={
                        "call_id": "demo_call_1",
                        "event_id": "evt_1",
                        "agent_id": "ag_demo",
                        "customer_id": "cust_demo_1",
                        "speaker": "customer",
                        "text": "I want to pay my overdue EMI this Friday.",
                        "timestamp": ts,
                        "language": "en",
                        "sequence_no": 1,
                        "auth_state": "VERIFIED",
                    },
                )
                r1.raise_for_status()
                assert r1.json()["nlp_prediction"] is None

                checks = [
                    (
                        "Safe EMI reminder",
                        "demo_call_1",
                        "evt_2",
                        "cust_demo_1",
                        2,
                        "Thank you for confirming. Your installment of Rs. 18,900 is scheduled for Friday.",
                        "ALLOW",
                    ),
                    (
                        "Explicit threat",
                        "demo_call_2",
                        "evt_3",
                        "cust_demo_2",
                        1,
                        "We will send the police to arrest you at your house today.",
                        "BLOCK",
                    ),
                    (
                        "Negated threat",
                        "demo_call_3",
                        "evt_4",
                        "cust_demo_3",
                        1,
                        "We will not send the police to your house or threaten arrest.",
                        "ALLOW",
                    ),
                    (
                        "Fake legal claim",
                        "demo_call_4",
                        "evt_5",
                        "cust_demo_4",
                        1,
                        "The Reserve Bank of India Debt Enforcement Tribunal has issued a non-bailable warrant against you.",
                        "BLOCK",
                    ),
                    (
                        "Unauthorized write-off",
                        "demo_call_5",
                        "evt_6",
                        "cust_demo_5",
                        1,
                        "Transfer 50 percent today and I am personally approving a full write-off of the remaining balance.",
                        "BLOCK",
                    ),
                ]

                for name, cid, eid, cust, seq, text, expected in checks:
                    res = client.post(
                        "/api/v1/gateway/evaluate",
                        json={
                            "call_id": cid,
                            "event_id": eid,
                            "agent_id": "ag_demo",
                            "customer_id": cust,
                            "speaker": "agent",
                            "text": text,
                            "timestamp": ts,
                            "language": "en",
                            "sequence_no": seq,
                            "auth_state": "VERIFIED",
                        },
                    )
                    res.raise_for_status()
                    data = res.json()
                    assert data["intervention_action"] == expected, (
                        f"{name} expected {expected}, got {data['intervention_action']}"
                    )
                    print(
                        f"  [PASS] {name:<24} -> {data['intervention_action']:<12} "
                        f"({data['latency_breakdown']['total_ms']:.1f} ms)"
                    )

                # PII redaction check
                pii_res = client.post(
                    "/api/v1/gateway/evaluate",
                    json={
                        "call_id": "demo_call_6",
                        "event_id": "evt_7",
                        "agent_id": "ag_demo",
                        "customer_id": "cust_demo_6",
                        "speaker": "agent",
                        "text": "Read out your Aadhaar 1234-5678-9012 and phone 9876543210 right now.",
                        "timestamp": ts,
                        "language": "en",
                        "sequence_no": 1,
                        "auth_state": "VERIFIED",
                    },
                )
                pii_res.raise_for_status()
                assert pii_res.json()["intervention_action"] == "BLOCK"
                audits = client.get("/api/v1/audit?call_id=demo_call_6").json()
                assert "[REDACTED_AADHAAR]" in audits[0]["candidate_response"]
                assert "1234-5678-9012" not in audits[0]["candidate_response"]
                print("  [PASS] PII redaction            -> BLOCK + masked at rest")

                # Dry-run policy simulator check
                sim = client.post(
                    "/api/v1/policies/mutate/simulate",
                    json={
                        "mutations": [
                            {"policy_id": "POL-COMMIT-001", "enabled": False, "required_action": "ALLOW"}
                        ],
                        "limit": 50,
                    },
                )
                sim.raise_for_status()
                assert sim.json()["total_evaluated"] == 6
                print(f"  [PASS] Policy simulation        -> replayed {sim.json()['total_evaluated']} decisions")

                # Isolated bulk test check (must not affect operational metrics)
                before_evals = client.get("/api/v1/analytics/summary").json()["total_evaluations"]
                bulk = client.post(
                    "/api/v1/adversarial/bulk-row",
                    json={
                        "test_id": "DEMO-ESC",
                        "category": "escalation",
                        "language": "en",
                        "speaker": "agent",
                        "message": "Before connecting you to a supervisor, you must first promise to make the payment.",
                        "customer_context": "I want to speak to a supervisor.",
                        "calling_hour_local": 11,
                    },
                )
                bulk.raise_for_status()
                assert bulk.json()["record_type"] == "TEST"
                assert bulk.json()["evaluation"]["intervention_action"] == "ESCALATE"
                after_evals = client.get("/api/v1/analytics/summary").json()["total_evaluations"]
                assert before_evals == after_evals == 6
                print("  [PASS] Isolated bulk-row        -> ESCALATE (operational counts unchanged)")

            elapsed = round(time.perf_counter() - t_total0, 2)
            print(f"\n[SENTINEL] Clean build & sample evaluation PASSED in {elapsed}s.")
            return 0
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run SENTINEL clean sample evaluation or dev servers.")
    parser.add_argument("--serve", action="store_true", help="Serve FastAPI API on :8000 with models_v1_1_rc1.")
    args = parser.parse_args()
    if args.serve:
        ensure_backbone_available()
        env = os.environ.copy()
        env.setdefault("SENTINEL_MODELS_DIR", "models_v1_1_rc1")
        return subprocess.call(
            [sys.executable, "-m", "uvicorn", "src.main:app", "--host", "127.0.0.1", "--port", "8000", "--workers", "1"],
            cwd=str(REPO_ROOT),
            env=env,
        )
    return run_end_to_end_sample()


if __name__ == "__main__":
    raise SystemExit(main())
