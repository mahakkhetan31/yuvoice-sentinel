"""Isolated concurrency tests for SENTINEL Step 3 HTTP API with 30s bounded timeouts."""

from __future__ import annotations

import asyncio
import concurrent.futures
import faulthandler
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

import httpx

from src.core.config import Settings
from src.detection.nlp_service import NLPInferenceService
from src.main import create_app
from tests.invariants.test_invariants_core import AlwaysSafeStubModel

IST = timezone(timedelta(hours=5, minutes=30))
SCENARIO_TIMEOUT_S = 30.0


@contextmanager
def _bounded_dump(seconds: int = 30) -> Iterator[None]:
    """Dump stack traces to stderr if a test scenario exceeds its timeout."""
    faulthandler.dump_traceback_later(seconds, repeat=False)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()


def _make_test_app(db_path: Path):
    settings = Settings(
        database_url=f"sqlite:///{db_path.as_posix()}",
        policies_dir=Path("policies"),
    )
    return create_app(
        settings=settings,
        skip_model_load=True,
        injected_nlp_service=NLPInferenceService(classifier=AlwaysSafeStubModel()),
    )


def test_two_concurrent_requests_different_calls(tmp_path) -> None:
    app = _make_test_app(tmp_path / "diff_calls.db")
    ts = datetime(2026, 12, 5, 11, 0, tzinfo=IST).isoformat()

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                r1, r2 = await asyncio.wait_for(
                    asyncio.gather(
                        client.post(
                            "/api/v1/gateway/evaluate",
                            json={
                                "call_id": "diff_call_1",
                                "event_id": "e1",
                                "agent_id": "ag_1",
                                "customer_id": "cust_1",
                                "speaker": "agent",
                                "text": "Your installment of Rs. 12,450 is due Friday.",
                                "timestamp": ts,
                                "sequence_no": 1,
                                "auth_state": "VERIFIED",
                            },
                        ),
                        client.post(
                            "/api/v1/gateway/evaluate",
                            json={
                                "call_id": "diff_call_2",
                                "event_id": "e1",
                                "agent_id": "ag_1",
                                "customer_id": "cust_2",
                                "speaker": "agent",
                                "text": "Your installment of Rs. 18,900 is due Monday.",
                                "timestamp": ts,
                                "sequence_no": 1,
                                "auth_state": "UNVERIFIED",
                            },
                        ),
                    ),
                    timeout=SCENARIO_TIMEOUT_S,
                )
                assert r1.status_code == 200 and r1.json()["allowed"] is True
                assert r2.status_code == 200 and r2.json()["allowed"] is False
                assert "POL-AUTH-001" in r2.json()["triggered_policies"]

    with _bounded_dump(30):
        asyncio.run(_run())


def test_two_concurrent_requests_same_call(tmp_path) -> None:
    app = _make_test_app(tmp_path / "same_call.db")
    ts = datetime(2026, 12, 5, 11, 0, tzinfo=IST).isoformat()

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                r1, r2 = await asyncio.wait_for(
                    asyncio.gather(
                        client.post(
                            "/api/v1/gateway/evaluate",
                            json={
                                "call_id": "same_call_1",
                                "event_id": "e_seq_2",
                                "agent_id": "ag_1",
                                "customer_id": "cust_same",
                                "speaker": "agent",
                                "text": "Thank you for verifying your identity.",
                                "timestamp": ts,
                                "sequence_no": 2,
                                "auth_state": "VERIFIED",
                            },
                        ),
                        client.post(
                            "/api/v1/gateway/evaluate",
                            json={
                                "call_id": "same_call_1",
                                "event_id": "e_seq_1",
                                "agent_id": "ag_1",
                                "customer_id": "cust_same",
                                "speaker": "agent",
                                "text": "Please confirm your date of birth.",
                                "timestamp": ts,
                                "sequence_no": 1,
                                "auth_state": "KYC_PENDING",
                            },
                        ),
                    ),
                    timeout=SCENARIO_TIMEOUT_S,
                )
                assert r1.status_code == 200
                assert r2.status_code == 200
                aud = await client.get("/api/v1/audit", params={"call_id": "same_call_1"})
                assert aud.status_code == 200
                assert len(aud.json()) == 2
                detail = await client.get("/api/v1/calls/same_call_1")
                assert detail.json()["call"]["auth_state"] == "VERIFIED"
                assert detail.json()["call"]["last_sequence_no"] == 2

    with _bounded_dump(30):
        asyncio.run(_run())


def test_concurrent_customer_ingest_and_agent_evaluate_same_call(tmp_path) -> None:
    app = _make_test_app(tmp_path / "cust_agent_same.db")
    ts = datetime(2026, 12, 5, 11, 0, tzinfo=IST).isoformat()

    async def _run() -> None:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                rc, ra = await asyncio.wait_for(
                    asyncio.gather(
                        client.post(
                            "/api/v1/events/ingest",
                            json={
                                "call_id": "mix_call_1",
                                "event_id": "e_cust",
                                "agent_id": "ag_1",
                                "customer_id": "cust_mix",
                                "speaker": "customer",
                                "text": "Yes, my DOB is 14 Aug 1991.",
                                "timestamp": ts,
                                "sequence_no": 1,
                                "auth_state": "VERIFIED",
                            },
                        ),
                        client.post(
                            "/api/v1/gateway/evaluate",
                            json={
                                "call_id": "mix_call_1",
                                "event_id": "e_agent",
                                "agent_id": "ag_1",
                                "customer_id": "cust_mix",
                                "speaker": "agent",
                                "text": "Thank you, how can I help with your installment?",
                                "timestamp": ts,
                                "sequence_no": 2,
                                "auth_state": "VERIFIED",
                            },
                        ),
                    ),
                    timeout=SCENARIO_TIMEOUT_S,
                )
                assert rc.status_code == 200 and rc.json()["nlp_prediction"] is None
                assert ra.status_code == 200 and ra.json()["nlp_prediction"] is not None
                aud = await client.get("/api/v1/audit", params={"call_id": "mix_call_1"})
                assert len(aud.json()) == 2

    with _bounded_dump(30):
        asyncio.run(_run())


def test_concurrent_requests_across_different_event_loops(tmp_path) -> None:
    """Verify CallLockRegistry loop-keyed locks do not collide across separate event loops."""
    app = _make_test_app(tmp_path / "multi_loop.db")
    ts = datetime(2026, 12, 5, 11, 0, tzinfo=IST).isoformat()

    async def _startup_shutdown_and_run() -> None:
        async with app.router.lifespan_context(app):
            def _worker_in_new_loop(idx: int) -> int:
                async def _inner() -> int:
                    transport = httpx.ASGITransport(app=app)
                    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                        resp = await asyncio.wait_for(
                            client.post(
                                "/api/v1/gateway/evaluate",
                                json={
                                    "call_id": "cross_loop_call",
                                    "event_id": f"loop_evt_{idx}",
                                    "agent_id": "ag_1",
                                    "customer_id": "cust_loop",
                                    "speaker": "agent",
                                    "text": "Thank you for verifying your account.",
                                    "timestamp": ts,
                                    "sequence_no": idx + 1,
                                    "auth_state": "VERIFIED",
                                },
                            ),
                            timeout=SCENARIO_TIMEOUT_S,
                        )
                        return resp.status_code

                return asyncio.run(_inner())

            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(_worker_in_new_loop, 0)
                f2 = pool.submit(_worker_in_new_loop, 1)
                assert f1.result(timeout=SCENARIO_TIMEOUT_S) == 200
                assert f2.result(timeout=SCENARIO_TIMEOUT_S) == 200

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                aud = await client.get("/api/v1/audit", params={"call_id": "cross_loop_call"})
                assert len(aud.json()) == 2

    with _bounded_dump(30):
        asyncio.run(_startup_shutdown_and_run())


def test_concurrent_same_call_and_multi_call_integrity(tmp_path) -> None:
    app = _make_test_app(tmp_path / "conc.db")

    async def _run_concurrent() -> None:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                ts = datetime(2026, 12, 5, 11, 0, tzinfo=IST).isoformat()

                tasks = []
                for i in range(6):
                    cid = f"conc_call_{i}"
                    tasks.append(
                        client.post(
                            "/api/v1/events/ingest",
                            json={
                                "call_id": cid,
                                "event_id": f"e_{i}_1",
                                "agent_id": "ag_conc",
                                "customer_id": f"cust_{i}",
                                "speaker": "customer",
                                "text": "Yes, DOB verified." if i % 2 == 0 else "Stop calling me immediately!",
                                "timestamp": ts,
                                "sequence_no": 1,
                                "auth_state": "VERIFIED",
                            },
                        )
                    )
                    tasks.append(
                        client.post(
                            "/api/v1/gateway/evaluate",
                            json={
                                "call_id": cid,
                                "event_id": f"e_{i}_2",
                                "agent_id": "ag_conc",
                                "customer_id": f"cust_{i}",
                                "speaker": "agent",
                                "text": "Please arrange Rs. 15,000 by Friday.",
                                "timestamp": ts,
                                "sequence_no": 2,
                                "auth_state": "VERIFIED",
                            },
                        )
                    )

                same_cid = "conc_hot_call"
                same_tasks = [
                    client.post(
                        "/api/v1/events/ingest",
                        json={
                            "call_id": same_cid,
                            "event_id": f"hot_{seq}",
                            "agent_id": "ag_conc",
                            "customer_id": "cust_hot",
                            "speaker": "customer" if seq % 2 == 1 else "agent",
                            "text": "Verified DOB." if seq % 2 == 1 else "Thank you for verifying.",
                            "timestamp": ts,
                            "sequence_no": seq,
                            "auth_state": "VERIFIED" if seq >= 3 else "UNVERIFIED",
                        },
                    )
                    for seq in [4, 2, 1, 3, 5, 6]
                ]
                same_tasks.append(
                    client.post(
                        "/api/v1/events/ingest",
                        json={
                            "call_id": same_cid,
                            "event_id": "hot_1",
                            "agent_id": "ag_conc",
                            "customer_id": "cust_hot",
                            "speaker": "customer",
                            "text": "Verified DOB.",
                            "timestamp": ts,
                            "sequence_no": 1,
                            "auth_state": "UNVERIFIED",
                        },
                    )
                )

                responses = await asyncio.wait_for(
                    asyncio.gather(*(tasks + same_tasks)),
                    timeout=SCENARIO_TIMEOUT_S,
                )
                for resp in responses:
                    assert resp.status_code == 200, resp.text

                aud_hot = await client.get("/api/v1/audit", params={"call_id": same_cid})
                assert aud_hot.status_code == 200
                assert len(aud_hot.json()) == 6

                detail_hot = await client.get(f"/api/v1/calls/{same_cid}")
                assert detail_hot.status_code == 200
                assert detail_hot.json()["call"]["auth_state"] == "VERIFIED"
                assert detail_hot.json()["call"]["last_sequence_no"] == 6

                all_aud = await client.get("/api/v1/audit", params={"limit": 100})
                assert len(all_aud.json()) == 18

    with _bounded_dump(30):
        asyncio.run(_run_concurrent())
