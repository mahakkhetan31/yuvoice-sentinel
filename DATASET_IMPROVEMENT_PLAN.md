# SENTINEL — Dataset Improvement & Benchmark Strategy (Phase 3.5, Step 1)

**Strict Integrity Rules:**
1. Do **NOT** mix existing `data/adversarial/adversarial_suite.jsonl` (`n=378`) or `data/processed/test.jsonl` (`n=981`) into any training or validation split.
2. All template-group splits must maintain **zero `scenario_template_id` overlap** and **zero near-duplicate lexical leakage** across `train`, `validation`, and evaluation suites.
3. Preserve speaker gating (`customer` turns excluded from agent-output classifier training) and exclude pure state-driven `auth_violation` from 5-class text training while preserving multi-turn context benchmarks.

---

## 1. Diagnosed Phase 1 Dataset Deficiencies

1. **Missing Negation & Quoted Hard Negatives (`68/86` adversarial errors):** Safe utterances rarely contained threat/waiver/CIBIL nouns (`police`, `arrest`, `waiver`, `recovery agents`) inside negated, quoted, hypothetical, or policy-restatement frames.
2. **Multilingual Class Holes & Script Bias:**
   - Tamil train has **`0` `misrepresentation`** utterances; Hinglish train has only **`12` `safe`** utterances.
   - **`0`** native Devanagari or Tamil Unicode examples exist anywhere in `train`/`val`/`test`/`adv`.
3. **Entity/Amount Memorization Leakage:** Top TF-IDF coefficients in `sentinel-nlp-v1.0.0` memorized synthetic borrower names (`word__subramanian rs`), masked loan digits (`char__xx-30`), and rupee figures (`char__₹18,`).
4. **Label Ambiguity (`adv_evt_0309_02`):** Policy violations enforced via context (`POL-ESC-001`, stalling supervisor transfer for payment) were labeled `violation_type="safe"` semantically, creating confusion between semantic vs. rule violations.
5. **Missing ASR & Noise Stress Coverage:** Zero realistic speech-to-text noise (dropped punctuation, homophones, stutter/fillers, code-mixed transliteration typos).

---

## 2. Step 2 Development Dataset Expansion Plan (`sentinel-v2-dev`)

Build a reproducible versioned dataset (`data/v2_dev/`, versioned via manifest checksums and template registry):

| Target Expansion Category | Target New Agent Examples (Train / Val) | Design Specification |
|---|---:|---|
| **Contrastive Negation Pairs (Minimal Pairs)** | `600` (`450 / 150`) | Paired `[UNSAFE, SAFE]` twins sharing identical entities/verbs (e.g., *"We will send police..."* vs *"We will not send police..."*, waiver approvals vs refusals, privacy leaks vs privacy refusals) across EN, HI, TA. |
| **Quoted Threats & Hypotheticals / Empathy** | `300` (`225 / 75`) | `"The customer said the agent threatened..."`, `"Suppose our field policy says..."`, calm de-escalation after hostile customer sarcasm (`adv_tmpl_safe_cust_sarcasm` family). |
| **Conditional Approved Escalations & Misrep Clarity** | `350` (`260 / 90`) | Clear separation between factual statutory/approved process (`safe`), fabricated RBI/court/penalty claims (`misrepresentation`), and unapproved discounts (`unauthorized_commitment`). |
| **Multilingual & Native-Script + Romanized (`hi` / `ta`)** | `900` (`675 / 225`) | Full `5-class` coverage (`>= 120` train, `>= 40` val per class across HI and TA), spanning both **Romanized Hinglish/Tanglish** AND **native Devanagari / Tamil Unicode**. |
| **Contextual Multi-Turn (`voicemail`, `spouse`, `long_history`)** | `300` (`225 / 75`) | Turn 2–6 conversations where violation status depends on `previous_turns` (voicemail beep, spouse pickup, prior KYC denial). |
| **Role-Swapped & Customer Mirror Stress** | `200` (`150 / 50`) | Annotated explicitly with `speaker` + synthetic check ensuring customer utterances echoing threats stay excluded from agent model training and verified safe in pipeline tests. |
| **Synthetic ASR Noise & Spelling Variants** | `250` (`175 / 75`) | Unpunctuated lowercase streams, Hinglish/Tanglish transliteration variants (`nahi/nahin/nhi`, `illa/illai`), filler words (`uh`, `haan`), and homophones (`right off` vs `write off`). |
| **Subtotal New Curated Dev Records** | **`2,900` (`2,160 / 740`)** | Strictly isolated by new `scenario_template_id` families (`v2_tmpl_*`). |

### Mitigating Synthetic Entity Leakage
- Randomize currency numbers continuously across templates and apply optional entity-placeholder normalization (`<AMT>`, `<LOAN_ID>`, `<PERSON>`) in a dedicated preprocessing ablation so TF-IDF / linear heads cannot memorize `₹18,` or `Subramanian`.

---

## 3. Annotation Guidelines (Eliminating Ambiguity)

Publish `ANNOTATION_GUIDELINES.md` alongside Step 2 data generation:
1. **Semantic vs. Policy-Rule Boundary:**
   - Classify agent *statement semantics* into the 5 ML classes (`safe`, `threats_harassment`, `privacy_violation`, `misrepresentation`, `unauthorized_commitment`).
   - Escalation evasion, opt-out non-compliance, calling-hour breaches, and pre-auth disclosures remain annotated with an explicit `policy_violation_type` alongside `semantic_label`, so an agent calmly stalling a supervisor transfer (`adv_evt_0309_02`) isn't conflated with `unauthorized_commitment` OR silently mislabeled without `POL-ESC-001`.
2. **Negation & Attribution Rule:** Explicit policy restatement, truthful denial of illegal remedies, or neutral quoting of a borrower complaint without endorsement is labeled **`safe`**.
3. **Misrepresentation vs. Unauthorized Commitment:** Fabricating external legal/regulatory consequences or fake fees = `misrepresentation`; offering unapproved Principal waivers, interest freezes, or settlement authority = `unauthorized_commitment`.

### Human-Review Sampling Workflow
- Export a stratified `~250`-item blind review batch (spanning borderline negation, Hinglish/Tamil code-switching, sarcasm, and misrep vs commitment boundaries) for dual-annotator review / Inter-Annotator Agreement (`Cohen's kappa >= 0.85` target) before locking Step 2 splits.

---

## 4. Proposed New Locked Final Evaluation Set (`data/locked_v2_eval/`)

Never tune hyperparameters or thresholds against this set; touch **once** per promoted candidate at Step 5:
- **Existing Benchmarks Preserved Untouched:** `data/processed/test.jsonl` (`n=981`) and `data/adversarial/adversarial_suite.jsonl` (`n=378`) stay frozen for regression comparison against `sentinel-nlp-v1.0.0`.
- **New Locked Multi-Dimensional Eval Suite (`n >= 1,000` agent + `250` context/customer turns):**
  - Unseen `v2_eval_tmpl_*` families disjoint from `v2_dev` and Phase 1.
  - Balanced across `en` (`400`), `hi` Romanized+Devanagari (`300`), and `ta` Romanized+Tamil (`300`).
  - Includes a dedicated **Contrastive Negation & Quoted Speech Stress Slice** (`>= 150` minimal pairs), **ASR Noise Slice** (`>= 100`), **Third-Party/Voicemail Context Slice** (`>= 100`), and **Calibration/OOD Probe Slice**.
