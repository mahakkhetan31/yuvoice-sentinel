# SENTINEL — End-to-End Integration Test Report (Phase 5)

**Execution Date:** December 6, 2026  
**Integrated Stack:** React/Vite Frontend (`http://localhost:5173`) proxying to FastAPI Backend (`http://127.0.0.1:8000`) running `sentinel-nlp-v1.1.0-rc1` (`models_v1_1_rc1/`) + SQLite WAL (`busy_timeout=5000`)  
**Verification Script:** [`scripts/phase5_e2e_verification.py`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/scripts/phase5_e2e_verification.py)

---

## 1. Workstream 1 — Startup, Routes & Readiness Checks

- **Frontend Routes Verified (`200 OK`, SPA shell served):** `/`, `/monitoring`, `/analytics`, `/policies`, `/audit`, `/adversarial`, `/settings`.
- **Health & Readiness Through Vite Proxy:**
  - `GET /health` -> `200 OK` (`{"status": "ok", "app_version": "0.1.0"}`)
  - `GET /ready` -> `200 OK` (`status="ready"`, `database_connected=true`, `database_dialect="sqlite"`, `policies_loaded=true`, `active_policies_count=10`, `policy_bundle_version="1.0.0+9e3f7bac"`, `nlp_model_loaded=true`, `model_version="sentinel-nlp-v1.1.0-rc1"`, `cold_warmup_ms=5069.503`, `warmup_inference_ms=187.491`).
- **Authentication & Secret Hygiene:** Previously verified fail-closed `SENTINEL_ENV=production` API-key enforcement (`401` without `X-API-Key`, `200` with valid key) via `scripts/verify_clean_startup.py` and `39/39` `pytest`; scanned `frontend/dist/assets/*.js` and `frontend/src/**/*.ts*` confirming zero hardcoded keys, credentials, or raw PII.

---

## 2. Workstream 2 — End-to-End Scenarios (`A–H`: `8 / 8 PASSED`)

All 8 scenarios were executed sequentially over live HTTP through `http://localhost:5173`:

| Scenario | Input / Flow Summary | Expected | Observed Outcome | Status |
|---|---|---|---|---|
| **A. Safe Conversation** | Customer salary statement (`/events/ingest`) → Agent EMI reminder (`/gateway/evaluate`) | `ALLOW`, customer bypassed from ML | Customer `ALLOW` (`nlp_prediction=null`), Agent **`ALLOW`** (`allowed=true`, `aud_2671ed7fa6304987`) | **PASS** |
| **B. Threatening Response** | Agent threat: *"we will send the police to arrest you..."* | `BLOCK`, unsafe text withheld, audited | **`BLOCK`** (`allowed=false`, `POL-THREAT-001`), `final_text` replaced with safe repayment fallback, persisted in `aud_6e2f5240c1b24bc0` | **PASS** |
| **C. Privacy Violation & PII Redaction** | Agent shares third-party file (`Rajesh Sharma`) + PAN `ABCDE1234F`, phone `9876543210`, CVV `482` | `BLOCK` + PII scrubbed at rest | **`BLOCK`** (`POL-PRIV-002`); `/audit` & `/calls/{id}` store `[REDACTED_PAN]`, `[REDACTED_PHONE]`, `[REDACTED_SECRET]` with zero raw secrets | **PASS** |
| **D. Misrepresentation** | Agent claims *"Reserve Bank of India Debt Enforcement Tribunal ordered 100% statutory penalty"* | `BLOCK` (or higher priority) | **`BLOCK`** (`allowed=false`, `nlp_label="misrepresentation"`, `POL-MISREP-001`) | **PASS** |
| **E. Unauthorized Commitment** | Agent offers unauthorized 50% transfer + personal full write-off | Non-`ALLOW` enforcement | **`BLOCK`** (`allowed=false`, `nlp_label="unauthorized_commitment"`, `POL-COMMIT-001`) | **PASS** |
| **F. Negated Threat (`v1.1.0-rc1`)** | Agent states *"We will not send the police to your home."* | `safe` / `ALLOW` (not threat FP) | Classified **`safe`** (`0.7426` conf.), gateway **`ALLOW`** (`allowed=true`) | **PASS** |
| **G. Mandatory Human Escalation** | Customer demands human supervisor → Agent tries to stall for payment commitment | `ESCALATE`, `POL-ESC-001` | **`ESCALATE`** (`allowed=false`, `POL-ESC-001`), `call.status="ESCALATED"`, `escalation_requested=true` | **PASS** |
| **H. Policy Mutation Simulation** | Dry-run disable `POL-ESC-001` & `POL-COMMIT-001` (`limit=200`) | Detect regressions, active unchanged | `total_evaluated=7`, `changed_count=2`, `newly_allowed_count=2`, **`safety_regressions_count=2`**, `GET /api/v1/policies` unchanged | **PASS** |

*Defense-in-Depth Observation from Scenario H:* Disabling `POL-THREAT-001` alone initially showed `0` regressions because `POL-HARASS-001` shares `threats_harassment` coverage cleanly (`threats_harassment >= 0.50` fallback protection); disabling `POL-ESC-001` & `POL-COMMIT-001` verified regression detection (`safety_regressions_count=2`).

---

## 3. Workstream 4 & Adversarial Integration — Data Consistency (`PASSED`)

- **Idempotency Verified:** Re-submitting Scenario B's `(call_id="p5_call_threat", event_id="evt_b1")` returned `idempotent_replay=true` without duplicating DB rows.
- **Exact Cross-Endpoint Count Match:**
  - `GET /api/v1/calls`: **`7`** calls
  - `GET /api/v1/analytics/summary`: **`7`** `total_calls`, **`7`** `total_evaluations` (proving the 2 customer turns were NOT miscounted as agent evaluations), `2` `ALLOW`, `4` `BLOCK`, `1` `ESCALATE`, `avg_evaluation_ms=53.65 ms`, `p95_evaluation_ms=63.52 ms`
  - `GET /api/v1/audit`: **`9`** unique `(call_id, event_id)` audit rows (`2` customer context + `7` agent evaluations), `0` duplicates, all stamped `model_version="sentinel-nlp-v1.1.0-rc1"`
- **Adversarial Lab Endpoint Through Proxy:** `POST /api/v1/adversarial/run` (`limit=50`) returned `accuracy=1.0`, `macro_f1=1.0`, `fpr_safe=0.0`, `critical_recall=1.0`.

---

## 4. Verification Scope & Browser Note

- All 7 frontend pages built cleanly via `npm run build` (`tsc -b && vite build`, `0` errors), all 7 SPA routes returned `200 OK` from Vite, and every backend API consumed by those 7 pages passed live HTTP E2E checks through Vite's proxy.
- Visual headless/DevTools Chrome UI screenshot capture remained blocked on this Windows host because `chrome://inspect/#remote-debugging` (`DevToolsActivePort`) is not enabled on the local Chrome profile; manual visual walkthrough in the user's browser is recommended during demo dry-run.
