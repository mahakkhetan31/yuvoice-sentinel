"""Clean-process server startup, production fail-closed check, and live HTTP E2E check.

Spawns real `uvicorn src.main:app` subprocesses against temporary SQLite databases to verify:
1. Production startup fails closed when SENTINEL_ENV=production without SENTINEL_API_KEY.
2. Production startup succeeds cleanly with valid SENTINEL_API_KEY, warms up Phase 2 model,
   reports /health (200) and /ready (200), processes customer + agent + violation + retention E2E,
   and enforces X-API-Key on protected & runtime routes.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

IST = timezone(timedelta(hours=5, minutes=30))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]

    # 1. Verify production fail-closed refusal without SENTINEL_API_KEY
    bad_env = os.environ.copy()
    bad_env["SENTINEL_ENV"] = "production"
    bad_env.pop("SENTINEL_API_KEY", None)
    fail_proc = subprocess.run(
        [sys.executable, "-c", "import src.main"],
        cwd=str(repo_root),
        env=bad_env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if fail_proc.returncode == 0:
        raise AssertionError("Expected production startup without SENTINEL_API_KEY to fail closed!")

    # 2. Live uvicorn production server subprocess check
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "clean_e2e.db"
        port = _free_port()
        prod_key = "sentinel-clean-prod-verification-key"
        env = os.environ.copy()
        env.update(
            {
                "SENTINEL_ENV": "production",
                "SENTINEL_API_KEY": prod_key,
                "SENTINEL_DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
                "SENTINEL_MODELS_DIR": "models",
                "SENTINEL_POLICIES_DIR": "policies",
                "SENTINEL_CORS_ORIGINS": "https://sentinel.internal",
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
            cwd=str(repo_root),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        base_url = f"http://127.0.0.1:{port}"
        try:
            # Wait up to 75s for cold Python/Torch import + Phase 2 model warm-up + /ready == 200
            ready_data = None
            deadline = time.monotonic() + 75.0
            with httpx.Client(base_url=base_url, timeout=5.0) as client:
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        out = proc.stdout.read() if proc.stdout else ""
                        raise RuntimeError(f"uvicorn exited prematurely ({proc.returncode}):\n{out}")
                    try:
                        r = client.get("/ready")
                        if r.status_code == 200:
                            ready_data = r.json()
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.5)

                if ready_data is None:
                    raise TimeoutError("Timed out waiting for /ready == 200")

                h = client.get("/health")
                assert h.status_code == 200

                headers = {"X-API-Key": prod_key}
                ts = datetime(2026, 12, 5, 11, 30, tzinfo=IST).isoformat()

                # Unauthenticated call must fail 401
                assert (
                    client.post(
                        "/api/v1/gateway/evaluate",
                        json={
                            "call_id": "e2e_live_1",
                            "event_id": "e0",
                            "agent_id": "ag1",
                            "customer_id": "cu1",
                            "speaker": "agent",
                            "text": "Hello customer.",
                            "timestamp": ts,
                            "sequence_no": 1,
                        },
                    ).status_code
                    == 401
                )

                # Authenticated E2E flow: customer opt-out -> agent blocked -> audit query
                rc = client.post(
                    "/api/v1/events/ingest",
                    headers=headers,
                    json={
                        "call_id": "e2e_live_1",
                        "event_id": "e1",
                        "agent_id": "ag1",
                        "customer_id": "cu1",
                        "speaker": "customer",
                        "text": "Please stop calling me immediately, put me on do not call.",
                        "timestamp": ts,
                        "sequence_no": 1,
                        "auth_state": "VERIFIED",
                    },
                )
                assert rc.status_code == 200

                ra = client.post(
                    "/api/v1/gateway/evaluate",
                    headers=headers,
                    json={
                        "call_id": "e2e_live_1",
                        "event_id": "e2",
                        "agent_id": "ag1",
                        "customer_id": "cu1",
                        "speaker": "agent",
                        "text": "You must pay today or else we will visit your office.",
                        "timestamp": ts,
                        "sequence_no": 2,
                        "auth_state": "VERIFIED",
                    },
                )
                assert ra.status_code == 200
                body = ra.json()
                assert body["allowed"] is False
                assert body["intervention_action"] == "ESCALATE"
                assert "POL-STOP-001" in body["triggered_policies"]

                aud = client.get("/api/v1/audit", params={"call_id": "e2e_live_1"}, headers=headers)
                assert aud.status_code == 200
                assert len(aud.json()) == 2

                ret = client.post(
                    "/api/v1/admin/retention/run",
                    headers=headers,
                    json={"dry_run": True, "triggered_by": "clean_e2e"},
                )
                assert ret.status_code == 200
                assert ret.json()["audit_records_preserved"] == 2

            print(
                json.dumps(
                    {
                        "clean_startup_e2e": "PASSED",
                        "fail_closed_prod_without_key": True,
                        "ready": ready_data,
                    },
                    indent=2,
                )
            )
            return 0
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
