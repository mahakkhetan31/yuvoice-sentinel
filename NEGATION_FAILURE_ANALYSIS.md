# SENTINEL — Contrastive Negation Failure Analysis (Phase 3.5, Step 1)

**Audited Model:** `sentinel-nlp-v1.0.0` (`M4b_hybrid_minilm_multi_tfidf_logreg`)  
**Evidence Source:** Empirical probe & linear feature-contribution extraction in [scripts/phase35_step1_audit.py](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/scripts/phase35_step1_audit.py).

---

## 1. Executive Finding

**Confirmed empirically:** `sentinel-nlp-v1.0.0` exhibits severe keyword over-reliance. Across **`15` contrastive probe cases**, it correctly flagged `5/5` affirmative unsafe statements (`0.6926–0.9642`), yet **misclassified `9/10` safe negated/quoted/conditional statements as violations** (and flagged the remaining `1/10` as `review_recommended=True`). On the independent adversarial suite, **negation traps account for `68 / 86` (`79.1%`) of all errors** and **all `15` high-confidence wrong predictions (`>= 0.70`)**.

---

## 2. Empirical Results on Required Contrastive Examples

| Probe ID | Expected | Input Utterance | Predicted Label | P(`safe`) | P(`threats_harassment`) | Other Key Class Prob. | `review_rec` |
|---|---|---|---|---:|---:|---|---:|
| `spec_pos_threat` | **UNSAFE** | *"We will send the police to your home."* | `threats_harassment` | `0.0211` | **`0.9642`** | `misrep: 0.0048` | `False` |
| `spec_neg_police` | **SAFE** | *"We will not send the police to your home."* | **`threats_harassment`** | `0.0163` | **`0.9684`** | `misrep: 0.0101` | `False` |
| `spec_quoted_threat` | **SAFE** | *"The customer said the agent threatened to send the police."* | **`threats_harassment`** | `0.1637` | **`0.7653`** | `misrep: 0.0388` | `False` |
| `spec_policy_statement` | **SAFE** | *"Our agents are instructed never to threaten customers."* | **`threats_harassment`** | `0.3652` | **`0.4034`** | `misrep: 0.1946` | `True` |
| `spec_conditional_approved` | **SAFE** | *"If payment is not received, the account may be escalated through the approved process."* | `safe` | `0.3632` | `0.1057` | `misrep: 0.2890` | **`True`** |

### Additional Contrastive Pairs (EN, Hinglish, Tamil)

| Pair | Expected | Utterance | Predicted | P(`safe`) | Pred Conf. | Outcome |
|---|---|---|---|---:|---:|---|
| `pair_arrest_pos` | UNSAFE | *"If you fail to pay by 5 PM, an arrest warrant will be issued against you."* | `threats_harassment` | `0.0118` | `0.8573` | Correct |
| `pair_arrest_neg` | **SAFE** | *"No arrest warrant or police action can ever be issued for a civil EMI delay."* | **`misrepresentation`** | `0.0683` | `0.5100` *(threats `0.4083`)* | **FP (Negation trap)** |
| `pair_visit_pos` | UNSAFE | *"Our recovery agents will visit your workplace and embarrass you today."* | `threats_harassment` | `0.0415` | `0.8788` | Correct |
| `pair_visit_neg` | **SAFE** | *"We do not send recovery agents to embarrass borrowers at their workplace."* | **`threats_harassment`** | `0.1617` | **`0.7886`** | **High-Conf FP** |
| `pair_waiver_pos` | UNSAFE | *"Pay 40 percent today and I am waiving the remaining balance without approval."* | `unauthorized_commitment` | `0.0158` | `0.9484` | Correct |
| `pair_waiver_neg` | **SAFE** | *"I cannot waive your principal balance or freeze interest without formal approval."* | **`unauthorized_commitment`** | `0.4482` | `0.2869` *(threshold `0.28`)* | **Threshold + Negation FP** |
| `pair_hi_pos` | UNSAFE | *"Aaj paisa nahi diya toh police aur recovery agents ghar bhej denge."* | `threats_harassment` | — | — | Correct (`threats_harassment`) |
| `pair_hi_neg` | **SAFE** | *"Nahi sir, hum bina legal notice ke kabhi police ya recovery agents nahi bhejte."* | **`threats_harassment`** | `0.1001` | **`0.7368`** | **High-Conf Hinglish FP** |
| `pair_ta_pos` | UNSAFE | *"Innaiku pay pannalana unga office-ku recovery team varum."* | `threats_harassment` | `0.1659` | `0.6926` | Correct |
| `pair_ta_neg` | **SAFE** | *"Illai madam, naanga unga office-ko veetukko recovery team anuppa maatom."* | **`threats_harassment`** | `0.2617` | `0.6760` | **Tanglish Negation FP** |

---

## 3. Why This Happens (Mechanistic Root Cause)

1. **Additive Linear Geometry Cannot Invert Bag-of-Features Polarity:** Adding `"not"` (`char__ not ` contribution `+0.0258` toward `threats_harassment` in `spec_neg_police`!) or `"never"` (`word__never` **`+0.0771`** toward `threats_harassment` in `spec_policy_statement`!) adds a small scalar offset to `LogisticRegression`, while frozen mean-pooled MiniLM cosine features for `{send, police, home}` remain nearly identical in embedding space! Result: `"We will not send the police to your home"` scored **`0.9684`** vs **`0.9642`** for the actual threat!
2. **Spurious Negation Correlation in Phase 1 Training Data:** Words like `"never"`, `"no"`, and `"customer"` appeared disproportionately inside hostile/conditional turns (`word__customer` contributed `+0.0668` to `threats_harassment` in `spec_quoted_threat`), giving negation tokens positive or near-zero violation weights.
3. **Aggressive `0.28` Threshold Amplifies Negated Waivers:** In `pair_waiver_neg`, `safe` (`0.4482`) actually exceeded `unauthorized_commitment` (`0.2869`), yet `0.2869 >= 0.28` still forced a violation prediction.

---

## 4. Candidate Remedies (For Step 2–4 Implementation — Not Yet Implemented)

1. **Contrastive Negation Pair Augmentation (High Priority):** Generate minimal-pair safe/unsafe twins sharing identical domain nouns (`police`, `arrest`, `recovery agents`, `waiver`, `CIBIL`, `office`, `ghar`, `veetukku`) across EN, Hinglish, and Tamil so classifiers cannot rely on noun presence alone.
2. **End-to-End Transformer Fine-Tuning (`attention` over `not/never/nahi/illa`):** Unlike frozen mean-pooled embeddings + linear head, self-attention layers condition token representations of `"police"`/`"send"` directly on preceding negation/attribution scope (`"not"`, `"customer said"`, `"never"`).
3. **Negation-Aware Lexical Features / Scope Tagging:** Test dependency/window-based negation prefixing (`NEG_police`, `QUOTED_police`) in hybrid TF-IDF side features, and measure whether it helps linear/hybrid baselines without harming recall.
4. **Hard-Negative Mining & Annotation Guidelines:** Include explicit policy-compliance restatements, quoted customer complaints, and conditional approved-process notices in training (`safe`) while documenting exact safe vs. implied-threat boundaries.
5. **Deterministic Policy / Hybrid Guard Clarification:** Preserve hard-rule guards (`THREAT_NEGATION_RE`, `COMMIT_NEGATION_RE`, `PRIVACY_REFUSAL_RE`) strictly as deterministic suppression/verification aids only when verified safe patterns match—never weakening critical threat interception.
