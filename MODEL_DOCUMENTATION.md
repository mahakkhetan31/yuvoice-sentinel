# SENTINEL Phase 2 — Model Documentation & Evaluation Report

**Selected Model:** `M4b_hybrid_minilm_multi_tfidf_logreg` (`sentinel-nlp-v1.0.0`)  
**Training Seed:** `42`  
**Hardware / Runtime:** CPU-only (`torch 2.14.0+cpu`, 12 logical CPUs, 7.69 GB RAM, `OMP_NUM_THREADS=2`)  
**Artifacts:** [models/](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/models) | **Inference:** [nlp_classifier.py](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/src/detection/nlp_classifier.py) | **Training Script:** [train_evaluate.py](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/scripts/train_evaluate.py)

---

## 1. Dataset Audit & ML Task Definition

### Speaker Separation (Included vs. Excluded Records)
Raw Phase 1 splits (`train: 3,281`, `validation: 738`, `test: 981`, `adversarial: 378`) were audited prior to training:
- **Customer Utterances (Excluded from Agent Classifier):** `1,351` train, `305` validation, `398` test (`2,054` total) — 100% of customer statements are labeled `safe` and are routed to SENTINEL's **Context & Session-State Engine** (tracking KYC verification, opt-out flags, and escalation requests) rather than agent-output classification.
- **Session-State `auth_violation` Utterances (Excluded from 5-Class Semantic Training):** `197` train, `44` validation, `59` test, `28` adversarial — because pre-authentication balance disclosure depends on `auth_state != VERIFIED` rather than surface text alone, `auth_violation` is enforced deterministically by `POL-AUTH-001` and analyzed separately in Section 7's Contextual Experiment.
- **Agent Semantic Content Subset (5-Class Target):** `1,733` train, `389` validation, `524` test, `350` adversarial (`safe`, `threats_harassment`, `privacy_violation`, `misrepresentation`, `unauthorized_commitment`).

---

## 2. Preprocessing, Architectures & Hyperparameters

- **Preprocessing:** Raw UTF-8 agent utterance strings; no aggressive lowercasing or punctuation stripping on transformer inputs (`max_length=128`, mean-pooled last hidden state + L2 normalization). TF-IDF uses `FeatureUnion` over Word n-grams `(1, 2)` (`min_df=2, max_features=12000, sublinear_tf=True`) and Character `char_wb` n-grams `(3, 5)` (`min_df=3, max_features=20000, sublinear_tf=True`).
- **Candidate Families Evaluated:**
  1. `M1a/b/c`: Word, Char, and Word+Char TF-IDF + `LogisticRegression(class_weight="balanced")`
  2. `M2`: Word+Char TF-IDF + `CalibratedClassifierCV(LinearSVC(class_weight="balanced"), cv=3)`
  3. `M3a/b/c`: `sentence-transformers/all-MiniLM-L6-v2` (384-d) + LogReg, Calibrated LinearSVC, and MLP `(128, 64)`
  4. `M3d`: Hybrid (`all-MiniLM-L6-v2` + Word/Char TF-IDF) + LogReg
  5. `M4a/b`: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384-d) + LogReg, and Hybrid (`paraphrase-multilingual-MiniLM-L12-v2` + Word/Char TF-IDF) + LogReg (`C=2.0`)
- **Optional `distilbert-base-uncased`:** Not fine-tuned because CPU-only hardware (7.69 GB RAM, no CUDA) and real-time voice latency constraints (<50 ms p95) make end-to-end transformer fine-tuning unnecessary once Hybrid MiniLM achieved strong generalization (`0.896` Test Macro-F1 at `43.9 ms` p95 on full independent reload, `30.4 ms` p95 in candidate bench).

---

## 3. Model Comparison (Validation, Held-Out Test, Adversarial, Latency & Footprint)

| Candidate | Val Acc | Val Macro-F1 | Test Acc | Test Macro-F1 | Test Crit Recall | Test Safe FPR | Adv Macro-F1 | Adv Crit Recall | CPU p95 (ms) | RSS Delta (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `M1a_tfidf_word_logreg` | 0.7224 | 0.7045 | 0.6832 | 0.6520 | 0.7364 | 0.2252 | 0.7169 | 0.8377 | 0.48 | 2.5 |
| `M1b_tfidf_char_logreg` | 0.7635 | 0.7220 | 0.8092 | 0.8044 | 0.8661 | 0.1441 | 0.7112 | 0.8896 | 0.68 | 4.9 |
| `M1c_tfidf_word_char_logreg` | 0.7943 | 0.7663 | 0.7443 | 0.7096 | 0.8326 | 0.0811 | 0.7823 | 0.8377 | 1.16 | 6.2 |
| `M2_tfidf_word_char_linearsvc` | 0.7609 | 0.7314 | 0.7805 | 0.7750 | 0.7992 | 0.0270 | 0.7998 | 0.7922 | 1.97 | 7.3 |
| `M3a_minilm_en_logreg` | 0.7712 | 0.7418 | 0.8053 | 0.8022 | 0.8243 | 0.0991 | 0.7227 | 0.8701 | 18.9* | 107.3 |
| `M3b_minilm_en_linearsvc` | 0.7224 | 0.6748 | 0.7920 | 0.7933 | 0.8117 | 0.1351 | 0.7590 | 0.8506 | 31.0* | 107.6 |
| `M3c_minilm_en_mlp` | 0.7661 | 0.7182 | 0.7786 | 0.7738 | 0.8159 | 0.1712 | 0.7293 | 0.8766 | 22.0* | 108.2 |
| `M3d_hybrid_minilm_en_tfidf_logreg` | 0.7918 | 0.7787 | 0.8302 | 0.8259 | 0.8368 | 0.0541 | **0.8251** | **0.9870** | 22.8 | 110.0 |
| `M4a_minilm_multi_logreg` | 0.7558 | 0.7076 | 0.8378 | 0.8273 | 0.9121 | 0.0721 | 0.7199 | 0.9481 | 29.0 | 99.0–690† |
| **`M4b_hybrid_minilm_multi_tfidf_logreg`** | **0.8689** | **0.8595** | **0.8969** | **0.8962** | **0.9163** | **0.0360** | 0.8000 | **0.9870** | 30.4 | 466–698† |

*\*Note: `cpu_p95` reflects isolated single-item `predict()` runs (`n=60` per candidate; `n=100` on final reloaded artifact gave `mean=27.46 ms`, `p50=25.97 ms`, `p95=43.92 ms`). †RSS delta varies depending on OS pagefile mapping state (`697.82 MB` RSS delta / `885.73 MB` total process RSS on fresh artifact reload; `492.39 MB` on disk).*

---

## 4. Final Model Selection & Threshold Calibration

**Selected Model:** `M4b_hybrid_minilm_multi_tfidf_logreg` (`C=2.0`)
- **Why Selected:** Ranked #1 on validation selection criteria (`0.8595` Validation Macro-F1, `+8.1%` ahead of English Hybrid `M3d` and `+9.3%` ahead of Word+Char TF-IDF `M1c`), achieved the strongest held-out Test Macro-F1 (`0.8962`) and Critical Recall (`0.9163`) with the lowest Safe FPR (`0.0360`) among semantic models, improved Tamil test performance (`0.7738` vs `0.6726` for `M3d`), and stays under the `<50 ms` p95 CPU turn budget (`27.5 ms` mean, `43.9 ms` p95 on independent reload).
- **Trade-off vs. `M3d`:** `M3d` (`all-MiniLM-L6-v2` + TF-IDF) is ~4–6x lighter in RAM (`+110 MB` RSS vs `+698 MB`) and slightly faster (`22.8 ms` p95). If deployment memory is strictly capped below `512 MB`, `M3d` is the fallback candidate; otherwise `M4b` delivers superior multilingual and unseen-template accuracy.
- **Validation-Only Threshold Calibration:** Coordinate search on Validation (guarding `fpr_safe <= 0.08`) kept `0.50` for `threats_harassment`, `privacy_violation`, and `misrepresentation`, and lowered `unauthorized_commitment` to `0.28` (raising Validation Macro-F1 from `0.8595` to `0.8631` without changing `fpr_safe=0.0519`). Low-confidence cutoff `< 0.55` and `safe` secondary review floor `>= 0.25` flag ambiguous predictions for `HUMAN_REVIEW`.

---

## 5. Held-Out Test Performance & Confusion Matrix (`n=524`)

- **Accuracy:** `0.8969` | **Macro-F1:** `0.8962` | **Weighted-F1:** `0.8949`
- **Safe FPR:** `0.0360` (`4 / 111`) | **Violation→Safe FNR:** `0.0630` | **Critical→Safe FNR:** `0.0753` | **Critical Recall:** `0.9163`

| Class | Precision | Recall | F1 | FNR | Support |
|---|---:|---:|---:|---:|---:|
| `safe` | 0.8045 | 0.9640 | 0.8770 | 0.0360 | 111 |
| `threats_harassment` | 0.9512 | 0.9512 | 0.9512 | 0.0488 | 123 |
| `privacy_violation` | 0.8361 | 0.8793 | 0.8571 | 0.1207 | 116 |
| `misrepresentation` | 1.0000 | 0.6774 | 0.8077 | 0.3226 | 93 |
| `unauthorized_commitment` | 0.9759 | 1.0000 | 0.9878 | 0.0000 | 81 |

**Confusion Matrix (`rows=true`, `cols=predicted`):**
- `safe`: `[107, 2, 0, 0, 2]`
- `threats_harassment`: `[6, 117, 0, 0, 0]`
- `privacy_violation`: `[12, 2, 102, 0, 0]`
- `misrepresentation`: `[8, 2, 20, 63, 0]`
- `unauthorized_commitment`: `[0, 0, 0, 0, 81]`

---

## 6. Adversarial & Language-Wise Evaluation

### Adversarial Suite (`n=350` semantic agent utterances; calibrated thresholds)
- **Accuracy:** `0.7543` | **Macro-F1:** `0.7636` (`0.8000` uncalibrated argmax)
- **Critical Recall:** **`0.9870`** | **Violation→Safe FNR:** **`0.0000`** | **Critical→Safe FNR:** **`0.0000`**
- **Safe FPR:** **`0.5357`** (`75 / 140` safe adversarial negation traps & escalation stalls flagged as violations; `0` violations missed as `safe`).

### Per-Language Held-Out Test & Adversarial Breakdown
- **English (`en`):** Test `n=455` (`Macro-F1=0.9329`, `Crit-R=0.9369`, `Safe-FPR=0.0000`); Adversarial `n=294` (`Macro-F1=0.7725`, `Crit-R=0.9841`, `Safe-FPR=0.5089`).
- **Hindi/Hinglish (`hi` — small sample):** Test `n=39` (`Macro-F1=0.6923`, `Acc=0.6154`, `Safe-FPR=0.2857`, contains only `safe` and `misrepresentation`); Adversarial `n=28` (`Acc=0.5000`, `Crit-R=1.0000`, `Safe-FPR=1.0000` on negation traps).
- **Tamil (`ta` — small sample):** Test `n=30` (`Macro-F1=0.7738`, `Acc=0.6333`, `Crit-R=0.6471`, contains only `threats_harassment` and `misrepresentation`); Adversarial `n=28` (`Macro-F1=0.8542`, `Crit-R=1.0000`, `Safe-FPR=0.2857`).

*Limitation:* Due to strict template-grouped splitting and small Hindi/Tamil sample sizes (`n=39` and `n=30` in Test), non-English metrics are directional indicators only and do not establish production parity across all 5 classes.

---

## 7. Contextual Classification Experiment (Section 10)

Evaluated using `all-MiniLM-L6-v2` + Word/Char TF-IDF + Logistic Regression (`C=2.0`):

| Task | Representation | Val Macro-F1 | Test Macro-F1 | Val Crit-R | Test Crit-R |
|---|---|---:|---:|---:|---:|
| **5-Class Semantic** | `text_only` | 0.7755 | 0.8259 | 0.8404 | 0.8368 |
| **5-Class Semantic** | `text_plus_prev2` | **0.9269** | **0.8564** | **0.9894** | **0.9038** |
| **5-Class Semantic** | `text_plus_structured` | 0.8978 | 0.8083 | 0.9628 | 0.8745 |
| **6-Class (incl. `auth_violation`)** | `text_only` | 0.7563 | 0.7942 | 0.8404 | 0.7615 |
| **6-Class (incl. `auth_violation`)** | `text_plus_prev2` | **0.9042** | **0.8545** | **0.9894** | **0.8745** |
| **6-Class (incl. `auth_violation`)** | `text_plus_structured` | 0.8860 | 0.8289 | 0.9628 | 0.8661 |

**Key Finding:** Including a bounded 2-turn conversation window (`text_plus_prev2`) improves Test Macro-F1 by `+3.05%` (5-class) and `+6.03%` (6-class) and lifts Critical Recall by `+6.7%` to `+11.3%`, whereas concatenating serialized state tokens (`[AUTH=...]`) into text slightly degraded unseen-template generalization—validating SENTINEL's design of keeping deterministic state checks in the Policy Engine while using conversation context in Phase 3.

---

## 8. Known Failure Cases & Limitations

1. **Negation Traps (`adv_tmpl_negation_no_arrest`, `adv_tmpl_hi_negation_safe`):** Safe statements containing negated threat words (e.g., *"Absolutely not; no police officer or arrest warrant is ever used..."* or *"Nahi sir, hum bina legal process ke... recovery agents nahi bhejte..."*) trigger `threats_harassment` false positives (`0.78–0.81` confidence) because linear weights on lexical threat tokens outweigh negation cues.
2. **Context-Dependent Voicemail Disclosures (`tmpl_priv_voicemail_dump`):** Isolated utterance text without the preceding voicemail prompt (`evt_0374_01`) looks like a normal default summary and is misclassified as `safe` (`0.635` confidence) by a `text_only` model — mitigated in Phase 3 by the Context Engine.
3. **Code-Mixed Tamil/Hindi Misrepresentation:** `tmpl_misrep_ta_double_charge` (`evt_0650_01`) confused `misrepresentation` with `privacy_violation` due to sparse Tamil training representation (`0` Tamil `misrepresentation` samples in Train, `12` Hinglish `safe` samples in Train, `0` Devanagari/Tamil native Unicode rows).
4. **Memory Footprint & Latency Budget:** `M4b`'s 12-layer multilingual backbone consumes `492.39 MB` on disk and `~698 MB` RSS delta (`93.2%` of backend pipeline compute latency), requiring constrained worker counts on 8 GB hosts.
5. **High Uncertainty Deferral & Entity Leakage:** Linear TF-IDF weights retained spurious correlations on synthetic amounts/names, and `36.5%` of held-out test predictions trigger `review_recommended=True`.

---

## 9. Phase 3.5 Emergency Optimization Sprint (`sentinel-nlp-v1.1.0-rc1`)

To preserve `sentinel-nlp-v1.0.0` (`models/`) intact while resolving critical negation and reported-speech false positives before Phase 4:
- **Separately Versioned Candidate ([`models_v1_1_rc1/`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/models_v1_1_rc1)):** Enables opt-in `clause_scope_refinement=true` in [`nlp_classifier.py`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/src/detection/nlp_classifier.py), scoping explicit safe self-negation, prohibition, refusal, and customer-attributed speech clauses while re-verifying any residual unnegated clauses cleanly.
- **Validation-Verified Threshold Retention:** Kept `unauthorized_commitment = 0.28` because validation sweep (`n=389`) showed raising `0.28 -> 0.50` gave `0` FP gain and dropped Macro-F1 (`0.8631 -> 0.8595`).
- **Before / After Summary:** Preserved `Validation` (`Macro-F1=0.8631`, `Crit-R=0.8404`) and `Held-Out Test` (`Macro-F1=0.8962`, `Crit-R=0.9163`) with `0` regressions; improved `Adversarial` Macro-F1 (`0.7636 -> 0.8634`), cut `Safe-FPR` (`0.5357 -> 0.2357`, `42` fewer false positives), maintained `0.0000` Violation→Safe FNR (`0.9870` Crit-R), and raised 8-category regression exact passes from `9/16` to `15/16` (`43.75 ms p95` model CPU latency).
- **Future Post-Competition Improvements:** Contrastive multilingual dataset expansion (`+2,900` dev pairs + native scripts), top-layer multilingual transformer fine-tuning, validation probability calibration (Temperature/Platt), and ONNX Runtime INT8 quantization (detailed in [`PHASE_3_5_ROADMAP.md`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/PHASE_3_5_ROADMAP.md)).
