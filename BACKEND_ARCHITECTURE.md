# SENTINEL — Backend Architecture

**Status:** Phase 3, Step 4 Complete (Validated, Security Hardened, Container Ready — Pending Approval Gate)

---

## 1. Phase 2 Artifact Audit Summary

1. **Clean-Process Reload:** `SafetyNLPClassifier.from_artifacts("models")` loads `sentinel-nlp-v1.0.0` offline (`classes = ["misrepresentation", "privacy_violation", "safe", "threats_harassment", "unauthorized_commitment"]`).
2. **Adversarial Macro-F1 (`0.8000` vs `0.7636`):** `0.8000` is uncalibrated argmax (`safe_FPR=0.4857`); `0.7636` is validation-calibrated (`unauthorized_commitment` threshold `0.28`, `safe_FPR=0.5357`, `critical_recall=0.9870`, `Violation→Safe FNR=0.0000`).
3. **CPU p95 Latency (`30.4 ms` vs `43.92 ms`):** `30.408 ms` over `n=60` in candidate bench vs `43.922 ms` over `n=100` on reloaded artifacts (`p50=25.97 ms`, tail variance across longer utterances).

---

## 2. Implemented Modular Monolith Structure

```text
sentinel-yubi/
├── Dockerfile                         # Non-root python:3.11-slim single-worker image + /ready HEALTHCHECK
├── docker-compose.yml                 # Persistent SQLite volume, read-only model/policy mounts
├── requirements.txt                   # Pinned runtime & test dependencies
├── .env.example                       # Documented SENTINEL_* environment template
├── policies/
│   └── default_policies.yaml          # 10 versioned Policy-as-Code YAML rules
├── models/                            # Frozen Phase 2 model (sentinel-nlp-v1.0.0)
├── benchmarks/
│   ├── step3_api_benchmark.py         # Step 3 baseline benchmark
│   └── step4_perf_benchmark.py        # Step 4 per-stage, burst & query benchmark
├── scripts/
│   └── verify_clean_startup.py        # Live uvicorn subprocess E2E + production fail-closed check
├── src/
│   ├── main.py                        # App factory, lifespan warm-up, pure ASGI limits & headers, CORS, error handlers
│   ├── core/
│   │   ├── config.py                  # Validated Settings (production API key/CORS/fallback fail-closed checks)
│   │   ├── logging.py                 # Structured JSON logger
│   │   ├── schemas.py                 # Pydantic v2 domain, API & retention DTOs
│   │   └── security.py                # redact_pii + recursive redact_metadata before persistent storage
│   ├── database/
│   │   ├── engine.py                  # SQLAlchemy 2.0 + SQLite WAL + append-only triggers
│   │   └── models.py                  # 8 ORM tables + ORM immutability hooks (AuditLog, PolicyVersion, RetentionRunLog)
│   ├── ingestion/
│   │   └── session_manager.py         # Lock striping, idempotency, isolation, monotonic sequencing, metadata redaction
│   ├── detection/
│   │   ├── nlp_classifier.py          # Phase 2 SafetyNLPClassifier
│   │   ├── nlp_service.py             # Explicit fail-closed NLP service wrapper
│   │   ├── context_engine.py          # Bounded history & third-party/voicemail cues
│   │   └── rule_engine.py             # Deterministic compliance rules (auth, hours, opt-out, escalation, PII)
│   ├── compliance/
│   │   ├── policy_manager.py          # YAML validation & immutable PolicyVersion repo
│   │   ├── decision_engine.py         # Hard-rule precedence > Hybrid > ML > low-conf HUMAN_REVIEW
│   │   └── mutation_tester.py         # Non-mutating Policy Mutation Simulator
│   ├── intervention/
│   │   ├── gateway.py                 # Runtime output enforcement (I3)
│   │   └── pipeline.py                # End-to-end orchestration & stage latency tracking
│   ├── audit/
│   │   ├── repository.py              # Append-only audit persistence, batched call lookup, projected analytics
│   │   └── retention.py               # RetentionService purging expired conversation payloads while preserving audit_logs
│   ├── adversarial/
│   │   └── lab.py                     # Independent adversarial suite & custom simulator
│   └── api/                           # Thin FastAPI routers (health, events, calls, policies, adversarial, admin)
└── tests/
    ├── unit/                          # Step 1 & Step 2 unit tests
    ├── invariants/                    # Automated tests for I1–I10
    ├── integration/                   # Real-model flows, HTTP endpoints, security, failure modes & retention
    └── concurrency/                   # 5 bounded-timeout (30s) async/multi-loop concurrency tests
```

---

## 3. Step 4 Architectural & Operational Guarantees

- **Explicit Dependency Injection:** `AuditRepository` and `SessionManager` receive `redact_at_rest` explicitly from `SentinelPipeline` / `create_app`, eliminating hidden global `get_settings()` coupling.
- **Production Fail-Closed Security (`src/core/config.py`, `src/api/deps.py`):** Setting `SENTINEL_ENV=production` mandates a strong `SENTINEL_API_KEY` (`>= 16` chars), forbids wildcard CORS (`*`) and silent model fallbacks, and protects all `/api/v1/*` operational, gateway, ingestion, policy, adversarial, and admin endpoints with `X-API-Key`.
- **Operational vs. Regulatory Data Separation (`src/audit/retention.py`):** `RetentionService` expires short-lived `conversation_events` / `session_states` and anonymizes stale `calls.customer_id_hash` while strictly preserving immutable `audit_logs` and logging every execution in append-only `retention_runs`.
- **Single-Worker Concurrency Model:** Each Uvicorn worker holds one ~631–955 MB ML instance and `CallLockRegistry` (striping sync `RLock` by `call_id` and async `Lock` by `(id(loop), call_id)`).
