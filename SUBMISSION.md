# SENTINEL — Competition Submission

**Problem 4 — AI Voice Agent Safety & Invariant Verification**  
**Candidate Name:** Mahak Khetan  
**Institution & Roll Identifier:** Vellore Institute of Technology, Chennai | 23BDS1117  
**GitHub Repository Link:** https://github.com/mahakkhetan31/yuvoice-sentinel  
**Target Commit Hash:** See frozen `main` branch (`git rev-parse HEAD`; application baseline `c95483974961692a6401c53c5bd98ddc6acc93fd`)

---

## 1. Problem Definition

Autonomous voice agents in financial collections risk severe harm—police threats, fabricated RBI/court orders, unauthorized loan waivers, unverified account disclosures, or ignoring do-not-call and supervisor requests. Prompt instructions alone fail under adversarial phrasing or multilingual switches (English, Hinglish, Tamil). SENTINEL validates every candidate agent response before customer delivery, enforcing deterministic policy invariants alongside semantic safety screening.

## 2. Solution Approach with Use Case

During an EMI collection call, SENTINEL separates caller roles: **customer** utterances update isolated session context (`auth_state`, opt-out, supervisor requests, calling hour) without triggering agent classifiers; **agent** responses pass deterministic Policy-as-Code rules and a multilingual NLP safety model before the Intervention Gateway chooses `ALLOW`, `WARN`, `BLOCK` (safe replacement text), `ESCALATE`, or `HUMAN_REVIEW`. Teams monitor calls, run dry-run policy simulations, and upload `.xlsx`/`.csv` test batches isolated from live metrics.

## 3. User Interface Design

The React + TypeScript dashboard provides six restrained fintech views (`Overview`, `Conversations`, `Compliance Centre`, `Insights & Audit`, `Safety Tests` with **Upload Test File**, and `Settings`). Three-level progressive disclosure shows plain decisions first, expandable policy details second, and model classifications, confidences, IDs, and latencies third.

## 4. System Architecture & Technical Approach

Implemented as a modular monolith using **FastAPI**, **Python**, **SQLAlchemy**, **SQLite WAL**, **YAML** policies, **Scikit-learn**, **Multilingual Sentence Transformers** (`paraphrase-multilingual-MiniLM-L12-v2`), word/char **TF-IDF**, **Balanced Logistic Regression**, and **React + Vite + TypeScript**. A modular monolith avoids inter-service network serialization within a tight ~50 ms local budget, shares one in-process `CallLockRegistry`, and guarantees single-transaction atomicity across session state, decisions, and immutable audits.

## 5. Invariants, Concurrency & Edge Conditions

Invariants `I1–I10` are verified by `tests/invariants/test_invariants_core.py` and `tests/concurrency/test_concurrent_calls.py`:
- **I1:** Hard rules outrank permissive NLP predictions.
- **I2:** Account disclosures require verified `auth_state`.
- **I3:** Blocked responses cannot pass `InterventionGateway`.
- **I4:** Duplicate `(call_id, event_id)` events replay idempotently.
- **I5:** Per-call sessions and SHA-256 customer hashes stay isolated.
- **I6/I8:** Every decision records exact `model_version` and `policy_version`.
- **I7:** Missing models/policies or engine errors fail closed (`BLOCK`/`503`).
- **I9:** Out-of-order events never regress verification state.
- **I10:** Policy edits publish new versions while SQLite `BEFORE UPDATE/DELETE` triggers protect historical audits.

## 6. Empirical Benchmarks & Performance Metrics

Measured separately by dataset (`Windows 11`, `Python 3.13.1`, `12` logical CPUs, `7.69 GB RAM`, SQLite WAL, single-process):
- **Held-Out Phase 2 Test (`n = 524`):** Accuracy `89.69%`, Macro-F1 `89.62%`, Critical Recall `91.63%`, Safe FPR `3.60%`.
- **Full Adversarial Suite (`n = 350`, `v1.1.0-rc1`):** Accuracy `87.43%`, Macro-F1 `86.34%`, Critical Recall `98.70%`, Safe FPR `23.57%`, Violation-to-Safe FNR `0%`.
- **Emergency Regression (`n = 16`):** `15/16` exact decisions; `16/16` safe-vs-violation interception.
- **HTTP Pipeline:** Model `p50/p95` `41.09 / 58.35 ms`, Pipeline `44.86 / 65.77 ms`, HTTP `52.43 / 74.06 ms`, Burst `28.76` events/sec, RSS `961.78 MB`.

Single-process benchmarks do not claim 100k daily calls in production; horizontal scaling and distributed state remain future work.

## 7. Trade-Off Analysis & Scalability Limits

SQLite WAL + single worker simplifies locking today but becomes a write bottleneck at 10x scale, solvable via PostgreSQL, Redis per-call locks, and sticky routing. Hybrid MiniLM + TF-IDF delivers ~41 ms CPU inference without GPUs, trading off ~36% review deferrals and residual paraphrased-negation FPs, addressable post-competition via ONNX INT8 export and transformer fine-tuning. Deterministic rules prioritize regulatory safety over ML permissiveness.

## 8. AI Assistance Audit Log

**Tools Used:** Antigravity agentic coding assistant (Gemini workflows).

**Verified Defects Fixed:**
1. **Frontend UTC Timestamp & `p95` Truncation Bug:** Early generated composer code emitted `new Date().toISOString()` (`04:01Z` UTC vs `09:31 IST`) without `calling_hour_local`, triggering `POL-TIME-001` (`[08:00, 19:00)`) on `6/6` demo turns (`0%` compliant). Simultaneously, `AuditRepository.get_analytics_summary()` computed `int(0.95 * n) - 1`, returning `625.0 ms` (< `703.5 ms` mean for `n=6`). Diagnosed via `scripts/phase6_diagnose_db.py`, fixed via local ISO formatting + `calling_hour_local` and `math.ceil(0.95 * n) - 1` (`2054.378 ms`), and verified by unit tests.
2. **Negation Over-Reliance in `v1.0.0`:** Frozen embeddings + linear TF-IDF misclassified *"We will not send the police to your home"* (`0.9684` `threats_harassment`; `9/10` contrastive failures). Diagnosed via feature attribution (`scripts/phase35_step1_audit.py`), resolved in `v1.1.0-rc1` via `_maybe_refine_clause_scope`, and verified via `pytest` regression (`16/16` interception).
