# SENTINEL — Calibration & Runtime Performance Optimization Plan (Phase 3.5, Step 1)

**Current Baselines (Observed):**
- **Quality & Uncertainty:** `sentinel-nlp-v1.0.0` flags **`191 / 524` (`36.5%`)** held-out test predictions and **`109 / 350` (`31.1%`)** adversarial predictions as `review_recommended=True` (`< 0.55` cutoff or secondary violation `>= 0.25`), while still hitting `15` high-confidence wrong negation traps (`>= 0.70`) on adversarial.
- **Latency (`benchmarks/step4_perf_benchmark.py`):** `nlp_inference` (`31.598 ms p50`, `55.390 ms p95`) accounts for **93.2%** of `pipeline_total` (`33.891 ms p50`, `59.214 ms p95`), with HTTP `p95=68.914 ms` and concurrent burst throughput `29.75 events/sec` (`RSS 955 MB`).
- **Optimization Target:** Meet **`<= 50 ms p95`** model-only latency cleanly on CPU while cutting `review_recommended` volume without degrading `Critical Recall` or `Violation→Safe FNR`. *(Objective only — not yet achieved for full HTTP p95 or fine-tuned models.)*

---

## Part A — Calibration, Uncertainty & Evaluation Experiment Plan (Validation-Only)

All calibration fits and threshold searches run **exclusively on Validation** (plus cross-validation folds inside `v2_dev/validation`), never on `test` or `locked_v2_eval`.

1. **Post-Hoc Probability Calibration Comparison:**
   - **Temperature Scaling (`T` single scalar on logits):** Preserves rank ordering while tightening/softening overconfident logits (measuring Expected Calibration Error **ECE**, Brier Score, Negative Log-Likelihood **NLL**).
   - **Isotonic Regression (Per-Class One-vs-Rest + Renormalization):** Non-parametric calibration tested when neural/linear confidence curves are non-sigmoidal (watched closely for overfitting if `val` class support `< 100`).
   - **Platt Scaling (Per-Class Logistic Calibration):** Low-parameter alternative to isotonic regression for smaller Hinglish/Tamil validation slices.
2. **Class-Specific Thresholds & Cost-Sensitive Loss:**
   - Replace ad-hoc `unauthorized_commitment = 0.28` spillover (which triggered `adv_evt_0309_02` and negated waivers despite `P(safe) > P(unauth)`) using explicit asymmetric cost matrix optimization on validation (`C[crit_viol -> safe] >> C[safe -> viol] > C[viol -> wrong_viol]`).
   - Evaluate Stage-1 `P(unsafe) = 1 - P(safe)` binary risk gating (`H`: Hierarchical head) vs 5-class threshold coordinate search.
3. **Selective Prediction & Risk-Coverage Curves:**
   - Sweep deferral rate (`review_recommended` coverage from `100%` automated down to `80%`) using max-probability, margin (`p_top1 - p_top2`), and predictive entropy on validation.
   - Objective: Achieve **`< 12–15%` human-review deferral** (down from `36.5%`) while maintaining `>= 98%` automated critical recall!
4. **Out-of-Distribution (OOD) Detection:**
   - Test lightweight Mahalanobis distance / cosine similarity to training class centroids in embedding space + max-logit energy scores to route unseen slang, non-financial chatter, or heavy ASR corruption to `HUMAN_REVIEW`.

---

## Part B — Runtime Performance & Memory Optimization Research Plan

*Every optimization will measure **model-only latency** (`predict()` p50/p95/p99), **full gateway HTTP latency** (`p50/p95`), **concurrent multi-call burst throughput**, and **process RSS MB**, paired with accuracy equivalence checks (`Macro-F1` & `Critical Recall` drift `<= 0.005`).*

1. **ONNX Runtime (`onnxruntime`) Export:**
   - Export HuggingFace PyTorch MiniLM/distilled encoder to static-axis ONNX graph (`tokenization -> ONNX Session -> mean pooling -> linear head`), eliminating PyTorch eager dispatch overhead. `[HYPOTHESIS: ~1.5x–2.5x speedup on CPU]`
2. **Dynamic INT8 Quantization (and Static INT8 Evaluation):**
   - Apply `onnxruntime.quantization.quantize_dynamic` (`MatMul` / `Gemm` weights to INT8) first — requires no calibration activation dataset and typically reduces transformer weights ~3–4x (`~470 MB -> ~120–160 MB`) and improves CPU AVX2/VNNI throughput.
   - Evaluate static QDQ quantization only if dynamic INT8 shows minimal accuracy loss or fails `<35 ms` p95.
3. **Tokenization & Sequence-Length Optimization:**
   - Enforce fast Rust HuggingFace `tokenizers` path, disable unused padding on single-turn inference (`batch=1` exact length instead of fixed padding to 128), and benchmark `max_length` (`96` vs `128` vs `160` for `prev2` context).
4. **CPU Thread Tuning (`OMP_NUM_THREADS`, `intra_op_num_threads`, `inter_op_num_threads`):**
   - Benchmark `(1, 2, 4)` intra-op threads under BOTH `batch=1` sequential latency AND `8`-way concurrent burst (`benchmarks/step4_perf_benchmark.py`) to avoid thread oversubscription on 12 logical CPUs.
5. **Micro-Batching & Model Memory Reduction:**
   - Test asynchronous micro-batching (`max_wait=5 ms, max_batch=8`) for high-concurrency bursts vs single-item fast path; drop unused `PyTorch` runtime dependency entirely if pure ONNX Runtime + `tokenizers` + `numpy`/`joblib` serves inference (`RSS` target `< 350–450 MB` vs current `955 MB`!).
6. **Safe Caching Opportunities:**
   - Evaluate exact normalized-text / common-boilerplate LRU cache (`@lru_cache` on normalized *stateless* agent phrases ONLY when `context_mode == text_only` and deterministic rules still run fresh every call; **never** bypass `RuleEngine`, `ContextEngine`, or `AuditRepository`).
7. **Selective Secondary Model Evaluation (`Two-Tier` Architecture):**
   - **Tier 1:** Fast quantized primary classifier (`< 20–30 ms` p95 target) handles clear `safe` and clear violations (`>85%` traffic).
   - **Tier 2:** Secondary verifier (cross-encoder / negation verifier) runs **only** on calibrated ambiguous band or negation-keyword collisions (`~10–15%` traffic), preserving fast `p50` while bounding tail latency cleanly.
