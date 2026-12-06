# SENTINEL — Security, Privacy & Data Lifecycle Controls

## 1. Threat Model & Trust Boundaries

SENTINEL operates as an independent runtime verification sidecar/gateway between a voice/LLM orchestration layer and downstream telephony/audit storage:

1. **Untrusted / Risky Inputs:** Customer utterances, candidate agent generations (`text`), free-form `metadata`, and external API clients.
2. **Trusted Runtime Core:** Immutable YAML/DB Policy-as-Code rules (`policies/default_policies.yaml`), deterministic compliance rule engine, frozen Phase 2 NLP classifier (`models/sentinel-nlp-v1.0.0`), and append-only audit store (`audit_logs`).
3. **Fail-Closed Guarantee (`I7`):** Missing policies, DB errors, or model unavailability never yield silent `ALLOW` on agent outputs (`fail_closed_on_mandatory_error=True`).

---

## 2. Production Authentication & Access Control (`src/core/config.py`, `src/api/deps.py`)

- **API Key Guard (`X-API-Key`):** Uses constant-time comparison (`hmac.compare_digest`).
- **Fail-Closed Production Defaults (`Settings._validate_security_and_retention`):**
  When `SENTINEL_ENV=production`:
  - `SENTINEL_API_KEY` **must** be set with length `>= 16` characters and must not match insecure placeholders (`changeme`, `secret`, `dev-key`, `test-key`, `sentinel-dev-key`, `replace-me`). Missing or weak keys raise `ValidationError` at startup.
  - Wildcard CORS (`*`) in `SENTINEL_CORS_ORIGINS` is rejected.
  - `allow_silent_model_fallback=True` is prohibited.
- **Endpoint Protection:**
  - Protected in all environments when `SENTINEL_API_KEY` is configured (and fail-closed in production): `/api/v1/calls`, `/api/v1/calls/{call_id}`, `/api/v1/audit`, `/api/v1/analytics/summary`, `POST/PATCH /api/v1/policies*`, `/api/v1/adversarial/*`, and `/api/v1/admin/retention/*`.
  - Runtime endpoints (`/api/v1/events/ingest`, `/api/v1/gateway/evaluate`, `GET /api/v1/policies`) require `X-API-Key` in `production` (or in non-production when `SENTINEL_REQUIRE_GATEWAY_AUTH=true`).
  - Liveness and readiness probes (`/health`, `/ready`) remain unauthenticated for orchestrator healthchecks and never emit credentials or secrets.

---

## 3. HTTP Defense-in-Depth (`src/main.py`)

- **Request Size Limiting (`MaxRequestBodyMiddleware`):** Pure ASGI middleware enforcing `SENTINEL_MAX_REQUEST_BYTES` (default `65536` bytes, returning HTTP `413 payload_too_large` without buffering unbounded bodies).
- **Defensive Security Headers (`SecurityHeadersMiddleware`):** Adds `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store` on HTTP responses.
- **Sanitized Error Handling:** Centralized handlers for `SessionIsolationError` (`403`), `PolicyLoadError` (`503`), and `SQLAlchemyError` (`503`) avoid exposing stack traces or database internals.
- **SQL Injection Prevention:** All persistence queries use parameterized SQLAlchemy 2.0 ORM statements (`select`, `delete`, `update`).

---

## 4. PII & Credential Redaction at Rest (`src/core/security.py`, `src/ingestion/session_manager.py`, `src/audit/repository.py`)

- Compliance detection (`RULE_SENSITIVE_CREDENTIAL_REQUEST` and `SafetyNLPClassifier`) evaluates raw candidate text in memory so violations (asking for OTP, CVV, PIN, PAN, Aadhaar, card numbers, phone/email) are reliably intercepted.
- Immediately prior to database persistence (`redact_pii_at_rest=True`, default enabled):
  - **Text fields** (`conversation_events.text`, `session_states.recent_turns_json`, `evaluation_decisions.candidate_text`, `evaluation_decisions.final_text`, `audit_logs.candidate_response`, `audit_logs.details_json`) are scrubbed via `redact_pii()` (`[REDACTED_CARD]`, `[REDACTED_AADHAAR]`, `[REDACTED_PAN]`, `[REDACTED_PHONE]`, `[REDACTED_EMAIL]`, `[REDACTED_SECRET]`).
  - **Structured metadata** (`conversation_events.metadata_json`) is recursively scrubbed via `redact_metadata()`.
- **Customer Pseudonymization & Isolation (`I5`):** `customer_id` is stored only as a deterministic SHA-256 hex digest (`customer_id_hash`) on `calls` and `session_states`. Any cross-customer reuse of an existing `call_id` raises `SessionIsolationError` (`403 Forbidden`).
- **Logging Hygiene:** Structured JSON logs (`src/core/logging.py`) record metadata, versions, and latencies without raw customer utterances or `X-API-Key` secrets.

---

## 5. Data Retention & Immutable Audit Separation (`src/audit/retention.py`, `src/database/models.py`, `src/database/engine.py`)

SENTINEL enforces a strict separation between **short-lived operational conversation payloads** and **immutable regulatory audit records**:

| Data Class | Tables | Default Window | Lifecycle Mechanism |
|---|---|---|---|
| Operational Conversation Data | `conversation_events`, `session_states`, `calls.customer_id_hash` | `90 days` (`SENTINEL_CONVERSATION_RETENTION_DAYS`) | `RetentionService.run_lifecycle()` deletes expired `conversation_events` and `session_states`, and anonymizes expired `calls.customer_id_hash` (`ANONYMIZED_<sha256_16>`, `status="PURGED"`). |
| Compliance Audit Trail | `audit_logs`, referenced `evaluation_decisions` | `365 days` (`SENTINEL_AUDIT_RETENTION_DAYS`) | **Never deleted or modified in place.** Protected by ORM `before_update`/`before_delete` hooks, SQLite triggers (`trg_audit_logs_no_update`, `trg_audit_logs_no_delete`), and `ON DELETE RESTRICT`. Retention runs report `audit_records_preserved` and `audit_records_eligible_for_archive`. |
| Retention Execution Audit | `retention_runs` | Append-only | Every dry-run or live execution inserts an immutable `RetentionRunLog` row (`before_update`/`before_delete` raise `PermissionError`) and emits a structured JSON audit log. |
