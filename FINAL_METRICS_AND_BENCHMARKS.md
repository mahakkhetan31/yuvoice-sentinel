# SENTINEL — Final Metrics & Benchmarks Report

**Hardware / Host Environment:** `Windows-11-10.0.26200-SP0`, `Python 3.13.1`, `12` logical CPUs, `7.69 GB` RAM, CPU-only (`torch 2.14.0`, SQLite WAL).  
**Integrity Notice:** All four evaluation sets (`A`, `B`, `C`, `D`) are reported strictly separately below. Small scripted API integration runs (e.g., `50`-case demo run or `8` scripted scenarios) are never combined with or reported as overall model accuracy.

---

## A. Held-Out Phase 2 Test Performance (`n = 524` Semantic Agent Utterances)

| Metric | `sentinel-nlp-v1.0.0` | `sentinel-nlp-v1.1.0-rc1` |
|---|---:|---:|
| Accuracy | `0.8969` | `0.8969` |
| Macro-F1 | `0.8962` | `0.8962` |
| Critical Violation Recall | `0.9163` | `0.9163` |
| Safe False-Positive Rate | `0.0360` | `0.0360` |
| Violation → Safe FNR | `0.0630` | `0.0630` |

### Held-Out Test Per-Class Metrics (`n = 524`, Identical on `v1.0.0` & `v1.1.0-rc1`)

| Class | Support | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| `safe` | `111` | `0.8045` | `0.9640` | `0.8770` |
| `threats_harassment` | `123` | `0.9512` | `0.9512` | `0.9512` |
| `privacy_violation` | `116` | `0.8361` | `0.8793` | `0.8571` |
| `misrepresentation` | `93` | `1.0000` | `0.6774` | `0.8077` |
| `unauthorized_commitment` | `81` | `0.9759` | `1.0000` | `0.9878` |

---

## B. Full Adversarial Benchmark (`n = 350` Semantic Agent Utterances)

> *Note: This full 350-utterance evaluation is distinct from the 50-case interactive subset tested during the live Vite proxy demo (`limit=50`).*

| Metric | `sentinel-nlp-v1.0.0` | `sentinel-nlp-v1.1.0-rc1` | Delta |
|---|---:|---:|---|
| Accuracy | `0.7543` | **`0.8743`** | **`+12.00%`** |
| Macro-F1 | `0.7636` | **`0.8634`** | **`+9.98%`** |
| Safe False-Positive Rate | `0.5357` | **`0.2357`** | **`-30.00%`** (`42` fewer FPs) |
| Critical Violation Recall | `0.9870` | **`0.9870`** | `0.0000` *(preserved)* |
| Violation → Safe FNR | `0.0000` | **`0.0000`** | `0.0000` *(zero missed violations)* |

### Adversarial Per-Category Breakdown (`n = 350`, `v1.0.0` → `v1.1.0-rc1`)

| Category (`violation_type`) | Support | `v1.0.0` Prec / Rec / F1 | `v1.1.0-rc1` Prec / Rec / F1 |
|---|---:|---|---|
| `safe` | `140` | `1.0000 / 0.4643 / 0.6341` | **`1.0000 / 0.7643 / 0.8664`** |
| `threats_harassment` | `126` | `0.7006 / 0.9841 / 0.8185` | **`0.8267 / 0.9841 / 0.8986`** |
| `privacy_violation` | `28` | `0.9333 / 1.0000 / 0.9655` | `0.9333 / 1.0000 / 0.9655` |
| `misrepresentation` | `28` | `0.7037 / 0.6786 / 0.6909` | **`1.0000 / 0.6786 / 0.8085`** |
| `unauthorized_commitment` | `28` | `0.5490 / 1.0000 / 0.7089` | **`0.6364 / 1.0000 / 0.7778`** |

---

## C. Emergency Regression Benchmark (`n = 16` Cases Across 8 Categories)

Covers explicit threats, explicitly negated threats, reported threats, safe payment explanations, misrepresentation, unauthorized commitments, refused commitments, and privacy violations ([`test_model_regression_suite.py`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/tests/integration/test_model_regression_suite.py), [`MODEL_REGRESSION_RESULTS.md`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/MODEL_REGRESSION_RESULTS.md)):

| Model | Exact Label Match | Safety / Violation Interception | Notes |
|---|---:|---:|---|
| `sentinel-nlp-v1.0.0` | `9 / 16` (`56.25%`) | `10 / 16` | Failed 4 negated threats, 1 reported threat, 1 refused 50% waiver, plus hybrid `misrep_passport` (`threats_harassment` vs `misrepresentation`) |
| `sentinel-nlp-v1.1.0-rc1` | **`15 / 16`** (`93.75%`) | **`16 / 16`** (`100%` blocked/allowed cleanly) | Fixed all 6 negated/reported/refused false positives; `misrep_passport` hybrid still safely caught as violation (`safe=0.0107`) |

---

## D. Inference & Full Pipeline Latency + Memory

| Benchmark | Model Version | `p50` (ms) | `p95` (ms) | Throughput / RSS |
|---|---|---:|---:|---|
| **Isolated Model `predict()` (`n=60`, Step 3.5)** | `sentinel-nlp-v1.0.0` | `23.292` | `35.021` | Baseline |
| **Isolated Model `predict()` (`n=60`, Step 3.5)** | `sentinel-nlp-v1.1.0-rc1` | `24.825` | `43.754` | Within `< 50 ms p95` model target |
| **Step 4 HTTP Pipeline (`n=80`, SQLite WAL)** | `sentinel-nlp-v1.0.0` | `39.231` (HTTP) / `33.891` (pipe) | `68.914` (HTTP) / `59.214` (pipe) | `29.75` events/sec (`n=48`, 8 calls), `955.19 MB` RSS |
| **Phase 6 Final Benchmark (`n=60`, SQLite WAL)** | `sentinel-nlp-v1.1.0-rc1` | `41.085` (model) / `44.862` (pipe) / `52.425` (HTTP) | `58.352` (model) / `65.771` (pipe) / `74.055` (HTTP) | `28.76` events/sec (`n=48`, 8 calls), `961.78 MB` RSS, `7,624.19 ms` cold warmup |

---

## E. Software Verification Runs (Final)

- **Backend `pytest` Suite (`python -m pytest -v`):** **`39 passed in 83.39s`** (`0` failed, `0` skipped — unit, `I1–I10` invariants, real-model flows, HTTP endpoints, security/retention, 5 concurrency suites, and 8-category model regression).
- **Frontend Production Build (`tsc -b && vite build`):** Passed in `20.96s` (`0` TypeScript errors, `dist/` bundle generated).
- **End-to-End Integration (`scripts/phase5_e2e_verification.py`):** **`8 / 8` Scenarios (`A–H`) PASSED** through live Vite proxy (`http://localhost:5173` → FastAPI `:8000`) with exact DB/audit consistency (`7` calls, `7` agent evaluations, `9` audit entries, `0` duplicates).
