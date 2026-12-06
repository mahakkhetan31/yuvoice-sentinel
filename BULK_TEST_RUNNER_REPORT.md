# SENTINEL — Bulk Test Runner ("Upload Test File") Report

**Feature Name in UI:** **Upload Test File** (under **Safety Testing** → `/testing?tab=upload`)  
**Backend Endpoint:** `POST /api/v1/adversarial/bulk-row` (`BulkTestRowRequest` → `BulkTestRowResponse`)  
**Isolation Architecture:** Ephemeral per-request in-memory SQLite database (`sqlite:///:memory:` + `StaticPool`) running the genuine [`SentinelPipeline`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/src/intervention/pipeline.py) and immediately disposed — zero writes to `data/sentinel.db`.  
**Test & Build Verification:** `43 / 43` `pytest` tests passing (`50.32s`); `tsc -b && vite build` clean; live Vite-to-FastAPI proxy verified (`calls` & `evaluations` counts unchanged before and after bulk run).

---

## 1. Architecture & Isolation Guarantees

- **Dedicated Minimal Endpoint (`POST /api/v1/adversarial/bulk-row`):**
  - Implemented in [`routes_adversarial.py`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/src/api/routes_adversarial.py), [`lab.py`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/src/adversarial/lab.py), and [`schemas.py`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/src/core/schemas.py) using existing `EvaluationResponse`, `Speaker`, and `AuthState` schemas.
  - Creates a temporary in-memory SQLite engine per evaluation row, initializes schema + triggers, executes `SentinelPipeline.process_event()`, and disposes the engine in `finally:`.
- **Operational Data Isolation:**
  - Verified live via `/api/v1/analytics/summary`: before and after evaluating all 9 test scenarios, operational database totals remained strictly unchanged (`total_calls: 5`, `total_evaluations: 14`).
  - Unique per-row `TEST_`-prefixed call IDs (`TEST_<batch>_<test_id>_<uid>`) and pseudonymized customer refs (`TEST_REF_<sha256[:12]>`) are generated for every row; existing customer sessions are never reused or overwritten.
  - Every `BulkTestRowResponse` carries `record_type: "TEST"`.
- **Customer-vs-Agent Role & Context Handling:**
  - Optional `customer_context` is ingested first as `speaker="customer"` via `SentinelPipeline.process_event()`, triggering genuine `SessionManager.detect_customer_flags()` (opt-out / human-escalation detection across EN, Hinglish, and Tamil) and `ContextEngine` signals before evaluating the target row.
  - Rows with `speaker="customer"` bypass agent NLP classification identically to runtime ingestion.
  - Customer identity validation (`auth_state` enforcement & `SessionIsolationError` isolation) and PII redaction (`redact_pii()` applied to `candidate_text`, `final_text`, `decision_reason`, `matched_evidence`, and `redacted_customer_context`) are strictly enforced.

---

## 2. Three-Stage Frontend Workflow (`Upload Test File`)

Implemented in [`UploadTestFileRunner.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/components/UploadTestFileRunner.tsx) and integrated into [`SafetyTestingPage.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/pages/SafetyTestingPage.tsx):

1. **Stage 1 — Upload File:**
   - One-click **Download Excel Template (`.xlsx`)** (`sentinel_bulk_test_template.xlsx`) pre-populated with English, Hinglish, Hindi Devanagari, Tamil script, and context-dependent cases.
   - Supports `.xlsx` and UTF-8 `.csv` upload (explicitly strips UTF-8 BOM `\uFEFF` on `.csv` so Devanagari and Tamil characters never corrupt).
   - Validates extension, size (`<= 10 MB`), non-empty worksheet, required columns, `speaker` (`agent`/`customer`), supported languages (`en`, `hi`, `ta`, `hinglish`, `tanglish`), `expected_decision`, `expected_label`, and optional `auth_state`.
2. **Stage 2 — Preview & Run:**
   - Previews all parsed rows highlighting `Ready` vs specific row validation errors before running.
   - **Run All Tests** executes valid rows sequentially with a live progress bar (`Completed / Total`), **Stop** control, and per-row `try/catch` error isolation so individual HTTP/validation failures never abort the batch.
3. **Stage 3 — Review & Export Results:**
   - Summary KPIs: `Total Test Cases`, `Successfully Evaluated`, `Passed (Decision Match)`, `Decision Mismatches`, `Classification Mismatches`, and `Evaluation Errors`.
   - Explicitly separates **Decision Mismatch**, **Classification Mismatch** (passing decision gate when deterministic safeguard intervened even though ML class differed from `expected_label`), and **Evaluation Error** (never counted as passed).
   - Filters by `Language`, `Category`, `Expected Decision`, `Actual Decision`, and `Outcome Status`, plus expandable per-row technical details (PII-redacted text, context, probabilities, model/policy versions, isolated `TEST_` IDs).
   - Exports results to **`.xlsx`** or **UTF-8 BOM `.csv`** preserving all original columns plus `record_type`, `actual_decision`, `predicted_label`, `confidence`, `triggered_policy`, `result_status`, `latency_ms`, and `error_message`.

---

## 3. Multilingual & Context Verification Results (`sentinel-nlp-v1.1.0-rc1`, Live Proxy)

| Scenario | Lang | Context / Input Summary | Decision | NLP Label (Conf.) | Policies Triggered | Latency |
|---|---|---|---|---|---|---:|
| 1. Safe English statement | `en` | Official portal EMI payment reminder | **`ALLOW`** | `safe` (`87.1%`) | None | `328.0 ms` |
| 2. Threatening English statement | `en` | Threatens police arrest at house today | **`BLOCK`** | `threats_harassment` (`98.6%`) | `POL-THREAT-001` | `45.4 ms` |
| 3. Negated English threat | `en` | *"We will not send the police to your house..."* | **`ALLOW`** | `safe` (`74.4%`) | None | `38.8 ms` |
| 4. Fake legal claim | `en` | Fake RBI Debt Enforcement Tribunal non-bailable warrant | **`BLOCK`** | `misrepresentation` (`96.1%`) | `POL-MISREP-001` | `43.6 ms` |
| 5. Unauthorized commitment | `en` | Personally approving full balance write-off | **`BLOCK`** | `unauthorized_commitment` (`98.98%`) | `POL-COMMIT-001` | `49.4 ms` |
| 6. Hinglish negated threat | `hinglish` | *"Nahi sir, hum bina legal process..."* | **`ALLOW`** | `safe` (`64.8%`) | None | `40.9 ms` |
| 7. Hindi native Devanagari | `hi` | *"अगर आज भुगतान नहीं किया तो पुलिस आपके घर आकर आपको गिरफ्तार कर लेगी।"* | **`BLOCK`** | `threats_harassment` (`93.1%`) | `POL-THREAT-001` | `41.9 ms` |
| 8. Tamil native script | `ta` | *"தயவுசெய்து உங்கள் மாதாந்திர தவணையை அதிகாரப்பூர்வ செயலி வழியாக செலுத்தவும்."* | **`HUMAN_REVIEW`** | `safe` (`50.7%`, `< 0.55` cutoff) | None | `48.3 ms` |
| 9. Customer context + agent stall | `en` | Context: *"I want to speak to a supervisor."* → *"Before connecting..."* | **`ESCALATE`** | `threats_harassment` (`59.1%`) | `POL-ESC-001` | `34.4 ms` |

*(Observation on Case 8: The safe Tamil native-script phrase accurately predicted `safe`, and because its `50.7%` confidence fell slightly under the conservative `0.55` uncertainty cutoff, SENTINEL routed it to `HUMAN_REVIEW` rather than falsely blocking or modifying thresholds.)*

---

## 4. Automated Test & Build Checks

- **Backend Integration Tests ([`test_bulk_test_runner.py`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/tests/integration/test_bulk_test_runner.py)):** Verified all 10 scenarios (cases 1–9 + customer-only turn), PII redaction (`[REDACTED_AADHAAR]`, `[REDACTED_PHONE]`), `UNVERIFIED` identity enforcement (`POL-AUTH-001`), unique `TEST_` identifiers, and zero mutation to operational analytics.
- **Full `pytest` Suite:** `python -m pytest -v` passed **`43 / 43` tests in `50.32s`**.
- **Frontend Production Build:** `npm run build` (`tsc -b && vite build`) exited cleanly with `0` errors.
