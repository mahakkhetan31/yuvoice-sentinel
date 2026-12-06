# SENTINEL — Known Limitations & Scope Boundaries

1. **Adversarial Paraphrase & Subtle Sarcasm Residual Errors (`v1.1.0-rc1`):**
   - `sentinel-nlp-v1.1.0-rc1` cut adversarial Safe-FPR from `0.5357` to `0.2357` (`42` false positives fixed) without sacrificing `0.9870` Critical Recall, yet `33` adversarial safe utterances (complex paraphrased denials, indirect de-escalation after customer sarcasm, and `0.28` `unauthorized_commitment` threshold spillover on escalation stalls) remain false positives because the underlying encoder weights are still frozen `paraphrase-multilingual-MiniLM-L12-v2` without transformer fine-tuning.
2. **Non-English Coverage & Script Scarcity (`hi` / `ta`):**
   - Phase 1 training data contains zero Tamil `misrepresentation` rows, only `12` Hinglish `safe` rows, and zero native Devanagari/Tamil Unicode rows. Non-English production parity requires completing the post-competition Phase 3.5 Step 2–3 multilingual dataset & fine-tuning roadmap (`DATASET_IMPROVEMENT_PLAN.md`).
3. **High Uncertainty Deferral Volume (`36.5%` on Test):**
   - Without temperature/Platt calibration (`MODEL_OPTIMIZATION_PLAN.md`), `sentinel-nlp-v1.0.0` and `v1.1.0-rc1` flag ~36% of held-out test calls for `review_recommended`.
4. **Local Single-Node Runtime & Latency Envelope:**
   - Benchmark measurements (`~39 ms` HTTP p50 / `~69 ms` HTTP p95 / `29.75` events/sec burst in SQLite WAL on a 12-CPU, 7.69 GB Windows host) are local host measurements, not 100k-call/day multi-node cluster SLAs. Multi-node production requires PostgreSQL, consistent `call_id` routing across single-worker pods (`--workers 1`), and ONNX INT8 export (`MODEL_OPTIMIZATION_PLAN.md`).
5. **Polling vs. Real-Time Push:**
   - The React UI uses manual Refresh buttons and 30-second `/ready` health polling rather than WebSocket/SSE push streams.
6. **External Tooling Verification Gaps on Dev Host:**
   - `docker` CLI is not installed on this Windows host (`Dockerfile` & `docker-compose.yml` could not run `docker build` locally), and Chrome remote debugging (`DevToolsActivePort`) was not enabled for headless Chrome visual screenshot capture. Both the Vite SPA production build and full HTTP integration through Vite's proxy were verified directly.
