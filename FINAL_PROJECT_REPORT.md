# SENTINEL — Final Competition Submission Report

**Project Title:** SENTINEL — Real-Time AI Voice Agent Safety, Compliance & Runtime Verification Platform  
**Problem Statement:** Problem 4 — AI Voice Agent Safety & Invariant Verification  
**Disclaimer:** SENTINEL is an independently developed safety and compliance verification layer designed for financial collections voice operations. It is **not** an official Yubi product or official integration.

---

## 1. Problem Statement & Proposed Solution

Autonomous AI voice agents in financial collections operate under strict regulatory and ethical boundaries: agents must never threaten or harass borrowers, leak data to third parties or voicemails, request sensitive credentials (CVV/PIN/OTP), fabricate RBI/court penalties, promise unauthorized write-offs, disclose account dues prior to KYC verification, call outside permitted hours (`08:00–19:00`), or ignore opt-out and human-escalation requests.

**SENTINEL** sits independently as a low-latency runtime enforcement and auditing layer between an AI voice orchestrator and customer delivery:
1. Separates **customer utterances** (ingested purely into isolated session state) from **agent candidate responses** (evaluated prior to delivery).
2. Combines **Policy-as-Code deterministic rules** with a **hybrid multilingual NLP classifier** (`sentinel-nlp-v1.1.0-rc1`, with untouched `sentinel-nlp-v1.0.0` preserved as rollback).
3. Enforces a strict **Intervention Gateway** (`ALLOW`, `WARN`, `BLOCK`, `ESCALATE`, `HUMAN_REVIEW`) with fail-closed behavior and safe replacement templates.
4. Persists every decision with PII redaction into an **immutable append-only audit ledger** (`audit_logs`), alongside interactive Policy Mutation Simulation, Adversarial Testing, and a clean enterprise React console.

---

## 2. System Architecture & Technology Stack

- **Backend (`src/`):** Python `3.13.1` / `3.11+`, FastAPI `0.135.2`, Pydantic `2.12.5`, SQLAlchemy `2.1.4`, SQLite WAL mode (`PRAGMA journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`, `BEFORE UPDATE/DELETE` triggers), PyYAML `6.0.2`, scikit-learn `1.6.1`, transformers `5.17.0`, PyTorch `2.14.0` (CPU).
- **NLP Layer (`models_v1_1_rc1/` & `models/`):** `paraphrase-multilingual-MiniLM-L12-v2` (384-d) + Word `(1,2)` & Char `(3,5)` TF-IDF (`14,787` total features) + Balanced Logistic Regression + (`v1.1.0-rc1` only) opt-in clause-scoped safe negation and reported-speech guard.
- **Deterministic Policy Engine & Gateway (`src/detection/rule_engine.py`, `src/compliance/decision_engine.py`, `src/intervention/gateway.py`):** 10 versioned YAML rules in [`policies/default_policies.yaml`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/policies/default_policies.yaml). `HARD_INVARIANT` rules always override permissive NLP predictions (`I1`, `I2`).
- **Audit, Retention & Security (`src/audit/`, `src/core/security.py`, `src/api/`):** SHA-256 customer hashing, cross-call isolation (`I5`), idempotent replay (`I4`), monotonic sequencing (`I9`), automatic PII/credential redaction (`redact_pii` + `redact_metadata`), fail-closed production `X-API-Key` enforcement, security headers, 64 KB payload guard (`413`), and `RetentionService` separating operational expiry from immutable compliance logs.
- **Frontend (`frontend/`):** React `18.3.1`, Vite `6.4.6`, TypeScript `5.7.2`, Tailwind CSS `3.4.17`, Recharts `2.15.4`, React Router DOM `6.28.0`, Lucide Icons across 7 interactive pages (`Overview`, `Live Monitoring`, `Safety Analytics`, `Policy Management` + non-mutating `Mutation Simulator`, `Audit Logs`, `Adversarial Testing`, `Settings / System Status`).

---

## 3. Experimental & Benchmark Summary

Detailed tables appear in [`FINAL_METRICS_AND_BENCHMARKS.md`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/FINAL_METRICS_AND_BENCHMARKS.md). Highlights:

- **Held-Out Phase 2 Test (`n = 524`):** `0.8969` Accuracy, `0.8962` Macro-F1, `0.9163` Critical Recall, `0.0360` Safe FPR, `0.0630` Violation→Safe FNR (`0` regressions from `v1.0.0` to `v1.1.0-rc1`).
- **Full Adversarial Suite (`n = 350`):** Upgrading `v1.0.0` → `v1.1.0-rc1` lifted Accuracy `0.7543 → 0.8743`, Macro-F1 `0.7636 → 0.8634`, cut Safe FPR `0.5357 → 0.2357` (`42` false positives fixed), while keeping **`0.0000` Violation→Safe FNR** and **`0.9870` Critical Recall**.
- **8-Category Regression Suite (`n = 16`):** `9/16` exact match (`v1.0.0`) → **`15/16` exact match (`v1.1.0-rc1`)**, with `16/16` safe vs. violation interception.
- **CPU Inference & Pipeline Latency (`v1.1.0-rc1`):** Isolated model `p50=24.83 ms` / `p95=43.75 ms` (Step 3.5) and `41.09 ms` / `58.35 ms` under full HTTP load test (`http_gateway p50=52.43 ms`, `p95=74.06 ms`, `28.76 events/sec` concurrent burst, `961.78 MB` RSS).
- **Automated Software Verification:** **`39/39` `pytest` tests passing** (`83.39s`), `tsc -b && vite build` passing (`0` errors), and **`8/8` live E2E Scenarios (`A–H`) passing** through the Vite proxy.

---

## 4. Known Limitations & Post-Competition Roadmap

Full details appear in [`KNOWN_LIMITATIONS.md`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/KNOWN_LIMITATIONS.md) and [`PHASE_3_5_ROADMAP.md`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/PHASE_3_5_ROADMAP.md):
- Residual adversarial Safe-FPR (`0.2357`) on unseen paraphrased negations/sarcasm; `hi`/`ta` class scarcity and lack of native Devanagari/Tamil Unicode rows; `36.5%` test `review_recommended` volume; local single-node SQLite measurements vs. 100k-call distributed PostgreSQL + ONNX INT8 deployment; no local `docker` CLI or Chrome remote debugging enabled on this dev host.

---

## 5. Final Submission Checklist

- [x] **Project Description & Independent Positioning:** Stated clearly; no official Yubi integration claims.
- [x] **Synthetic Dataset & Leakage Audit:** 5,000 main utterances + 378 adversarial examples verified zero-leakage ([`DATASET_DOCUMENTATION.md`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/DATASET_DOCUMENTATION.md)).
- [x] **Baseline & Optimized NLP Candidates:** `sentinel-nlp-v1.0.0` preserved intact in [`models/`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/models); `sentinel-nlp-v1.1.0-rc1` validated in [`models_v1_1_rc1/`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/models_v1_1_rc1).
- [x] **FastAPI Enforcement Backend & Hardening:** All APIs, `I1–I10`, PII redaction, retention lifecycle, `39/39` `pytest` passing.
- [x] **React + TypeScript Enterprise Frontend:** All 7 interactive pages built (`tsc -b && vite build` clean) & E2E Scenarios `A–H` verified through Vite proxy.
- [x] **Demo & Startup Documentation:** [`DEMO_SCRIPT.md`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/DEMO_SCRIPT.md), [`DEPLOYMENT_GUIDE.md`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/DEPLOYMENT_GUIDE.md), [`SYSTEM_ARCHITECTURE.md`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/SYSTEM_ARCHITECTURE.md), [`FINAL_METRICS_AND_BENCHMARKS.md`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/FINAL_METRICS_AND_BENCHMARKS.md), [`KNOWN_LIMITATIONS.md`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/KNOWN_LIMITATIONS.md), [`PROJECT_STATUS.md`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/PROJECT_STATUS.md).
- [ ] **Manual Local Visual Walkthrough (Recommended Before Presentation):** Launch both servers locally and review in Chrome (Chrome DevTools automation was unavailable on this host).
