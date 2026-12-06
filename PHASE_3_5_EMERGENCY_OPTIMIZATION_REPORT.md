# SENTINEL — Emergency Phase 3.5 Optimization Sprint Report

**Date:** December 6, 2026 | **Scope:** Low-risk, deadline-focused NLP inference improvement without fine-tuning, retraining, architecture redesign, or backend refactoring  
**Preserved Baseline:** `sentinel-nlp-v1.0.0` in [`models/`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/models) *(completely unmodified)*  
**Versioned Candidate:** `sentinel-nlp-v1.1.0-rc1` in [`models_v1_1_rc1/`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/models_v1_1_rc1)

---

## 1. Targeted Opportunities & Validation Findings

From the Step 1 empirical error audit (`54` held-out test errors, `86` adversarial errors):

1. **Threshold Review (`unauthorized_commitment = 0.28`, Task 4):**
   Swept thresholds `[0.28, 0.35, 0.40, 0.45, 0.50]` on `data/processed/validation.jsonl` (`n=389` semantic agent utterances via [`scripts/phase35_emergency_eval.py`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/scripts/phase35_emergency_eval.py)):
   - At `0.28`: Validation Accuracy `0.8715`, Macro-F1 `0.8631`, `Safe-FPR=0.0519`, `Crit-Recall=0.8404`, `unauthorized_commitment`: **`P=1.0000`, `R=0.7321`, `F1=0.8454` (`41 TP, 0 FP, 15 FN`)**.
   - At `0.35–0.50`: Validation Accuracy `0.8689`, Macro-F1 `0.8595`, `Safe-FPR=0.0519`, `Crit-Recall=0.8404`, `unauthorized_commitment`: `P=1.0000`, `R=0.7143`, `F1=0.8333` (`40 TP, 0 FP, 16 FN`).
   - **Decision:** **Retained `0.28` unchanged.** Existing validation evidence shows `0` FP reduction and `-1` TP loss from raising `0.28`; altering it without a larger validation set containing adversarial refusal traps would be an unvalidated threshold tweak.

2. **Clause-Scoped Safe Negation & Reported-Speech Guard (Tasks 2 & 3):**
   Because `sentinel-nlp-v1.0.0` uses frozen mean-pooled MiniLM + TF-IDF linear weights, safe negated threats (`"We will not send the police to your home."` → `threats_harassment 0.9684`), policy restatements (`"Our agents are instructed never to threaten customers."` → `0.4034`), reported customer allegations (`"The customer said the agent threatened to send the police."` → `0.7653`), and refused waivers (`"No, I cannot approve any 50 percent waiver..."` → `0.4928`) fired false-positive violations.
   - Implemented an opt-in inference-time **`clause_scope_refinement`** flag in [`nlp_classifier.py`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/src/detection/nlp_classifier.py) (disabled by default; enabled **only** for `sentinel-nlp-v1.1.0-rc1`).
   - When an utterance triggers a non-`safe` prediction and contains **no** coercive conditional phrasing (`"If you fail/don't pay..."`, `"unless you pay"`, etc.), sentences are split into clauses:
     - Explicit customer-reported speech or explicit safe self-negation/prohibition/refusal clauses are scoped out.
     - Any remaining direct clauses are re-scored through the **same** frozen model (`_raw_predict_probs`); if **any** residual clause still triggers a violation, the original violation prediction is **preserved untouched** (protecting compound threats like `"No excuses, recovery agents will visit your office"`).
     - Only when **all** clauses are explicitly safe-negated or customer-attributed are false-positive probabilities conservatively attenuated (`75%` mass transferred to `safe`, re-thresholded).

---

## 2. Measurable Before vs. After Results (`v1.0.0` vs. `v1.1.0-rc1`)

Measured cleanly via [`scripts/phase35_emergency_compare.py`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/scripts/phase35_emergency_compare.py):

| Evaluation Split | Metric | `v1.0.0` (Frozen) | `v1.1.0-rc1` (Candidate) | Delta |
|---|---|---:|---:|---:|
| **Validation (`n=389`)** | Accuracy / Macro-F1 | `0.8715 / 0.8631` | `0.8715 / 0.8631` | `0.0000` *(0 regressions)* |
| | Safe FPR / Crit Recall | `0.0519 / 0.8404` | `0.0519 / 0.8404` | `0.0000` *(100% preserved)* |
| **Held-Out Test (`n=524`)** | Accuracy / Macro-F1 | `0.8969 / 0.8962` | `0.8969 / 0.8962` | `0.0000` *(0 regressions)* |
| | Safe FPR / Viol→Safe FNR / Crit Recall | `0.0360 / 0.0630 / 0.9163` | `0.0360 / 0.0630 / 0.9163` | `0.0000` *(100% preserved)* |
| **Adversarial Suite (`n=350`)** | **Accuracy** | `0.7543` | **`0.8743`** | **`+12.00%`** |
| | **Macro-F1** | `0.7636` | **`0.8634`** | **`+9.98%`** |
| | **Safe FPR** | `0.5357` | **`0.2357`** | **`-30.00%`** (`42` FPs eliminated) |
| | Viol→Safe FNR / Crit Recall | `0.0000 / 0.9870` | **`0.0000 / 0.9870`** | **`0.0000` loss** |
| **8-Category Regression (`16` cases)** | Exact Pass Count (`strict`) | `9 / 16` | **`15 / 16`** (`16/16` violation interception) | **`+6` fixed** |
| **Model CPU Latency (`n=60`)** | `p50` / `p95` / `mean` | `23.29 / 35.02 / 24.33 ms` | **`24.83 / 43.75 / 27.26 ms`** | Within `< 50 ms p95` target |

---

## 3. Safety Verification & Deployment Choice

- **Backend & Policies Unchanged:** Deterministic rules (`POL-AUTH-001`, `POL-TIME-001`, `POL-STOP-001`, `POL-ESC-001`, `POL-PRIV-002`), `DecisionEngine`, `InterventionGateway`, and `AuditRepository` were not refactored.
- **Artifact Isolation:** `models/` remains `sentinel-nlp-v1.0.0`. `models_v1_1_rc1/` stores `sentinel-nlp-v1.1.0-rc1` separately (`embedding_backbone_path: "../models/embedding_backbone"`), allowing instant selection via `SENTINEL_MODELS_DIR=models_v1_1_rc1` or zero-change fallback to `SENTINEL_MODELS_DIR=models`.
- **Remaining Known Limitations (Post-Competition Roadmap):** Adversarial Safe FPR (`0.2357`) still reflects unseen paraphrased negations/sarcasm, Tamil/Hinglish sparsity (`0` Tamil `misrepresentation` train rows), `36.5%` test `review_recommended` rate, and `paraphrase-multilingual-MiniLM-L12-v2` fp32 CPU latency (`27–44 ms`). Full resolution remains scheduled post-hackathon via fine-tuning, multilingual balancing, and ONNX INT8 export.
