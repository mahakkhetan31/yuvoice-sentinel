# SENTINEL — Backend Performance Report (Phase 3, Step 4)

## 1. Benchmark Environment & Methodology

All measurements were executed locally without fabricated production claims:
- **Host OS:** Windows-11-10.0.26200-SP0 (`Python 3.13.1`, 12 logical CPUs, 7.69 GB RAM)
- **Model:** Real Phase 2 model (`sentinel-nlp-v1.0.0`, `M4b_hybrid_minilm_multi_tfidf_logreg` with local `paraphrase-multilingual-MiniLM-L12-v2`, CPU threads `min(2, cpu)`)
- **Database:** Local SQLite in WAL mode (`PRAGMA journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`)
- **Benchmark Harness:** [`benchmarks/step4_perf_benchmark.py`](benchmarks/step4_perf_benchmark.py) via ASGI `httpx.AsyncClient` (`40` customer events, `80` sequential agent evaluations, `48` concurrent burst events across 8 parallel calls, `20` `/analytics/summary` & `/audit` queries).

---

## 2. Step 4 Bottleneck Investigation & Safe Optimizations

Profiling the baseline Step 3/4 pipeline uncovered three non-model bottlenecks:
1. **Redundant `db.flush()` calls per turn:** `SessionManager.ingest_event` previously flushed on `CallRecord`, `SessionState`, and end-of-ingestion before `update_call_risk_counters` and `AuditRepository.record_decision_and_audit`. Flushing only once on new `CallRecord` creation and once before `AuditLog` FK insertion preserves SQLite FK integrity while removing unnecessary per-turn SQLite round-trips.
2. **Full ORM materialization on `/api/v1/analytics/summary`:** Previously hydrated full `CallRecord` and `EvaluationDecision` rows (including large text fields and customer rows only to discard them in Python). Refactored to SQL column projection + `WHERE speaker = 'agent'`.
3. **N+1 Query on `/api/v1/calls`:** Previously issued `db.get(SessionState, c.call_id)` per row; replaced with a single batched `SessionState.call_id.in_(...)` query.

No changes were made to `models/` weights, thresholds, or safety invariants (`I1–I10`).

---

## 3. Before vs. After Optimization Measurements

| Metric | Step 4 Baseline (Before) | Step 4 Optimized (After) | Change |
|---|---:|---:|---|
| Cold model warm-up (`cold_warmup_ms`) | `7,939.00 ms` | `6,300.84 ms` | Startup warm-up |
| Sequential Agent HTTP `p50` (`n=80`) | `46.693 ms` | **`39.231 ms`** | **-16.0%** |
| Sequential Agent HTTP `p95` (`n=80`) | `86.334 ms` | **`68.914 ms`** | **-20.2%** |
| Sequential Agent HTTP `p99` (`n=80`) | `92.981 ms` | **`79.641 ms`** | **-14.3%** |
| Pipeline Internal Total `p50` (`n=80`) | `40.460 ms` | **`33.891 ms`** | **-16.2%** |
| Pipeline Internal Total `p95` (`n=80`) | `77.728 ms` | **`59.214 ms`** | **-23.8%** |
| Validation & Session DB Ingestion `p50` | `3.391 ms` | **`1.990 ms`** | **-41.3%** |
| Validation & Session DB Ingestion `p95` | `7.304 ms` | **`4.253 ms`** | **-41.8%** |
| Concurrent Burst Throughput (`n=48`, 8 calls) | `18.32 events/sec` (`2.620 s`) | **`29.75 events/sec`** (`1.614 s`) | **+62.4%** |
| `/api/v1/analytics/summary` `p50` (`n=20`) | `24.248 ms` | **`7.462 ms`** | **-69.2% (~3.2x faster)** |
| `/api/v1/analytics/summary` `p95` (`n=20`) | `71.175 ms` | **`10.969 ms`** | **-84.6% (~6.5x faster)** |
| `/api/v1/analytics/summary` `p99` (`n=20`) | `706.923 ms` | **`12.530 ms`** | **-98.2% (~56x faster)** |
| `/api/v1/audit?limit=50` `p50` / `p95` | `17.671 / 21.082 ms` | **`8.465 / 13.673 ms`** | **-52.1% / -35.1%** |
| Process RSS Memory | `631.57 MB` | `955.19 MB` | Within 1.15 GB envelope |

---

## 4. Per-Stage Latency Breakdown (Post-Optimization, Agent Gateway `n=80`)

| Pipeline Stage | p50 (ms) | p95 (ms) | p99 (ms) | Share of Pipeline p50 |
|---|---:|---:|---:|---:|
| Validation & Isolated Session Ingestion | `1.990` | `4.253` | `4.932` | `5.9%` |
| Context Engine (`ContextEngine`) | `0.011` | `0.023` | `0.038` | `0.03%` |
| Deterministic Rule Engine | `0.053` | `0.099` | `0.146` | `0.16%` |
| **NLP Inference (`MiniLM + TF-IDF + LogReg`)** | **`31.598`** | **`55.390`** | **`70.124`** | **`93.2%`** |
| Policy Decision Engine | `0.032` | `0.057` | `0.087` | `0.09%` |
| Intervention Gateway | `0.004` | `0.008` | `0.009` | `0.01%` |
| Audit Prep Overhead (pre-commit) | `0.174` | `0.324` | `0.443` | `0.51%` |
| Post-eval Commit + HTTP Serialization | `5.354` | `9.026` | `12.036` | *(HTTP layer)* |
| Customer Ingest (`n=40`, skips agent NLP) | `8.317` | `13.267` | `77.721` | N/A |

---

## 5. Conclusions & Phase 3.5 Optimization Targets

1. **Non-ML Engine Headroom:** All compliance logic, deterministic rules, decision precedence, session isolation, audit persistence, and HTTP serialization combined take under **~7.5 ms p50** (`~13.5 ms p95`).
2. **Primary Bottleneck (`93.2%` of pipeline time):** Dense transformer encoding in `paraphrase-multilingual-MiniLM-L12-v2` (`31.60 ms p50`, `55.39 ms p95` on CPU).
3. **Recommended Phase 3.5 Targets:**
   - Export MiniLM backbone to ONNX Runtime + INT8 dynamic quantization or evaluate faster multilingual encoders to target `<15 ms` p50 CPU inference.
   - Measure calibration/threshold improvements and safe-FPR reduction (`safe_FPR=0.5357` -> lower false blocks on adversarial & boundary utterances).
