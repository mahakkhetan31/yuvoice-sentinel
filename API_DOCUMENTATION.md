# SENTINEL — API Documentation (Phase 3, Step 4)

**Base URL Prefix:** `/api/v1` (Health/Readiness mounted at `/health` and `/ready`)  
**Authentication (`X-API-Key`):**
- Uses constant-time verification (`hmac.compare_digest`).
- **Protected Operational & Governance Endpoints:** Always require `X-API-Key` when `SENTINEL_API_KEY` is set, and fail closed (`503`/`ValueError`) if `SENTINEL_ENV=production` lacks a strong key (`>= 16` chars).
- **Runtime Ingestion/Gateway & Policy Read Endpoints:** Open in `development` unless `SENTINEL_REQUIRE_GATEWAY_AUTH=true`; **mandatory `X-API-Key` in `production`**.
- **Probes (`/health`, `/ready`):** Unauthenticated for Kubernetes/Docker healthchecks; emit defensive headers without leaking credentials.

**Payload Limit:** Configurable via `SENTINEL_MAX_REQUEST_BYTES` (default `65536` bytes; returns `413 payload_too_large`).

---

## 1. Complete Endpoint Inventory

| Method | Path | Protected (Dev / Prod) | Purpose |
|---|---|---|---|
| `GET` | `/health` | No / No | Fast liveness probe (`{"status": "ok"}`) |
| `GET` | `/ready` | No / No | Separate readiness checks for DB connectivity, policy load, NLP model load, and warm-up timings (`200` ready / `503` degraded) |
| `POST` | `/api/v1/events/ingest` | Key if flag / Yes | Ingest customer or agent event; updates isolated session context & audits |
| `POST` | `/api/v1/gateway/evaluate` | Key if flag / Yes | Pre-delivery runtime verification & intervention for `AI_AGENT` candidate responses |
| `GET` | `/api/v1/calls` | Yes / Yes | Paginated call list with `auth_state`, opt-out/escalation flags, violation/block counts (batched session join) |
| `GET` | `/api/v1/calls/{call_id}` | Yes / Yes | Full ordered call transcript, isolated session state, and per-turn decisions |
| `GET` | `/api/v1/audit` | Yes / Yes | Query immutable append-only audit logs (`call_id`, `decision`, `intervention_action`, `policy_id`, `start_time`, `end_time`) |
| `GET` | `/api/v1/policies` | Key if flag / Yes | List active or all registered YAML/DB policies |
| `POST` | `/api/v1/policies` | Yes / Yes | Register a new validated policy version |
| `PATCH` | `/api/v1/policies/{policy_id}` | Yes / Yes | Publish a new immutable policy version without mutating historical audits |
| `POST` | `/api/v1/policies/mutate/simulate` | Yes / Yes | Dry-run historical replay under proposed policy mutations without altering active policies or audit logs |
| `POST` | `/api/v1/adversarial/run` | Yes / Yes | Evaluate the independent `data/adversarial/adversarial_suite.jsonl` suite separating classifier vs. gateway metrics |
| `POST` | `/api/v1/adversarial/custom` | Yes / Yes | Ephemerally evaluate a custom statement + simulated conversation context |
| `GET` | `/api/v1/analytics/summary` | Yes / Yes | Live grounded KPIs (calls, evaluations, allowed/blocked/escalated/review counts, category & policy trigger frequencies, avg/p95 latencies) |
| `POST` | `/api/v1/admin/retention/run` | Yes / Yes | Execute dry-run or live data retention lifecycle purge/anonymization while preserving `audit_logs` |
| `GET` | `/api/v1/admin/retention/runs` | Yes / Yes | List append-only retention execution logs (`retention_runs`) |

---

## 2. HTTP Security Headers

All HTTP responses include pure-ASGI defensive headers (`SecurityHeadersMiddleware`):
- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY`
- `Referrer-Policy: no-referrer`
- `Cache-Control: no-store`

---

## 3. Error Response Contracts

| Condition | HTTP Status | JSON `error_type` | Fail-Closed / Behavior |
|---|---|---|---|
| Invalid payload / customer speaker on `/gateway/evaluate` | `422` | FastAPI validation error | Request rejected |
| Request exceeds `max_request_bytes` | `413` | `payload_too_large` | Rejected in `MaxRequestBodyMiddleware` |
| Missing/invalid `X-API-Key` | `401` | FastAPI HTTPException | Access denied |
| Cross-customer `call_id` collision | `403` | `session_isolation_violation` | Blocked before state mutation (`I5`) |
| Database unavailable | `503` | `database_unavailable` | Never returns false `ALLOW` |
| Policy loading failure | `503` (`/ready`) / `200` (`BLOCK`) | `policy_unavailable` | Gateway fails closed to `BLOCK` (`I7`) |
| Mandatory NLP model unavailable | `503` (`/ready`) / `200` (`HUMAN_REVIEW`) | `nlp_model` error in `/ready` | Gateway fails closed (`allowed: false`, `I7`) |
