# SENTINEL — Phase 3.5 Execution Roadmap

**Objective:** Systematically resolve `sentinel-nlp-v1.0.0`'s measured weaknesses—contrastive negation (`9/10` SAFE probes misclassified; `68/86` adversarial errors), multilingual scarcity (`0` Tamil `misrepresentation` train rows; `hi` Adversarial Safe-FPR `1.0000`), high uncertainty deferral (`36.5%` `review_recommended`), entity TF-IDF leakage, and CPU inference latency (`31.6 ms p50` / `55.4 ms p95` model stage, `93.2%` of pipeline latency)—without sacrificing Critical Recall (`0.9163` Test / `0.9870` Adv) or breaking `I1–I10`.

---

## Phased Step Plan & Experimental Order

| Step | Name | Core Deliverables & Exit Gate | Status |
|---|---|---|---|
| **Step 1** | **Baseline Audit, Error Investigation & Research Plan** | Freeze `sentinel-nlp-v1.0.0`; full empirical error, negation, and multilingual audits; architectural failure split; model/dataset/calibration/optimization plans. | **COMPLETE (Awaiting Review)** |
| **Step 2** | **Dataset Enhancement & Benchmark Construction** | Build versioned `data/v2_dev/` (`+2,900` curated negation pairs, quoted/hypotheticals, multi-turn context, EN/HI/TA incl. Devanagari & Tamil scripts, ASR noise), publish `ANNOTATION_GUIDELINES.md`, complete human-reviewed calibration sample (`kappa >= 0.85`), and lock `data/locked_v2_eval/` (zero leakage from Phase 1/adversarial). | Pending Approval |
| **Step 3** | **Model Training, Ablation & Calibration Lab** | Tracked experiments comparing: (1) Entity-masked & negation-tagged TF-IDF hybrid baseline, (2) Context-aware `text_plus_prev2`, (3) Fine-tuned lightweight multilingual transformer (`Candidate F/E`) + hierarchical head (`Candidate H`), (4) Validation-only calibration (Temperature / Platt / Isotonic) + risk-coverage tuning + OOD probe. | Pending Step 2 |
| **Step 4** | **Inference Acceleration & Two-Tier Optimization** | Export best candidate to ONNX Runtime + dynamic INT8 quantization; tune CPU threads (`1/2/4`), exact sequence padding, and optional selective secondary negation/borderline verifier (`Candidate J`); verify `< 50 ms` p95 model-only latency & RSS reduction with zero recall regression. | Pending Step 3 |
| **Step 5** | **Locked Final Evaluation, Packaging & Shadow Rollout** | Single-shot evaluation against frozen `data/processed/test.jsonl`, `data/adversarial/adversarial_suite.jsonl`, and `data/locked_v2_eval/`; package `sentinel-nlp-v2.0.0` in new versioned artifact folder (`models/v2/` or promoted with rollback pointer preserving `v1.0.0`); update backend config & full `pytest` + benchmark verification before Phase 4 Frontend. | Pending Step 4 |

---

## Recommended Experiment Execution Sequence (Within Steps 3–4)

1. **Control Baseline on `v2_dev`:** Re-evaluate frozen `sentinel-nlp-v1.0.0` on `v2_dev/validation` to isolate **data gains vs. architecture gains**.
2. **Preprocessing & Feature Hygiene Ablation:** Apply entity/number masking + negation-scope bigrams (`NEG_`) on hybrid linear baseline; measure impact on `misrepresentation` vs `privacy_violation` confusion and TF-IDF leakage.
3. **Architecture & Context Ablation (`v2_dev`):** Fine-tune lightweight multilingual encoder (`top-N` layers on 7.69 GB CPU) comparing `text_only` vs `text_plus_prev2` and single 5-class head vs hierarchical (`Safe vs Unsafe` + `4 Violation Types`).
4. **Calibration & Selective Prediction:** Fit Temperature Scaling / Platt Scaling on `v2_dev/validation`, optimize class thresholds (`cost-sensitive`), verify ECE drop and `review_recommended` deferral `< 15%` at `>= 98%` Critical Recall.
5. **ONNX INT8 + Thread Optimization:** Convert top candidate to ONNX INT8, verify output parity (`macro_f1` & `crit_recall` delta `<= 0.005`), benchmark `batch=1` sequential & `8`-call concurrent burst in `benchmarks/`.
6. **Conditional Tier-2 Guard (Only if Needed):** If negation traps remain above target (`Safe-FPR > 0.08`), benchmark selective secondary verifier strictly on calibrated ambiguous/negation-flagged turns.

---

## Evaluation Discipline & Hardware Guardrails

- **Hardware Ceiling:** All training & benchmarking run on `12`-CPU, `7.69 GB` RAM CPU-only hardware (or explicitly noted if external GPU is ever provisioned). Constrain transformer fine-tuning to frozen lower layers / top-layer adaptation (`batch_size <= 16`, gradient accumulation) to avoid OS swapping.
- **No Test Leakage:** Never use `test.jsonl`, `adversarial_suite.jsonl`, or `locked_v2_eval` during training, feature selection, calibration fitting, or threshold search.
- **Honest Latency Reporting:** Always report **model-only latency** (`SafetyNLPClassifier.predict` / ONNX session) separately from **full FastAPI gateway HTTP latency** and **RSS memory**.
