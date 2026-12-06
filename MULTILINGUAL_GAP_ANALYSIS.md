# SENTINEL — Multilingual Performance & Gap Analysis (Phase 3.5, Step 1)

**Audited Model:** `sentinel-nlp-v1.0.0` (`M4b_hybrid_minilm_multi_tfidf_logreg`)  
**Source:** [scripts/phase35_step1_audit.py](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/scripts/phase35_step1_audit.py) across `train.jsonl`, `validation.jsonl`, `test.jsonl`, and `adversarial_suite.jsonl`.

---

## 1. Corpus Distribution, Script Profiles & Class Scarcity

Auditing all `5-class` semantic agent utterances across splits exposes **severe non-English scarcity and missing class coverage**:

| Split | English (`en`) | Hindi/Hinglish (`hi`) | Tamil (`ta`) | Native Script Rows (Devanagari / Tamil Unicode) |
|---|---:|---:|---:|---:|
| **Train (`n=1,733`)** | `1,475` (`85.1%`, 38 templates) | `179` (`10.3%`, 7 templates) | **`79`** (`4.6%`, 7 templates) | **`0`** Devanagari / **`0`** Tamil script *(100% Romanized!)* |
| **Validation (`n=389`)** | `322` (`82.8%`, 9 templates) | `44` (`11.3%`, 3 templates) | **`23`** (`5.9%`, 3 templates) | **`0`** / **`0`** |
| **Held-Out Test (`n=524`)** | `455` (`86.8%`, 12 templates) | `39` (`7.4%`, 4 templates) | **`30`** (`5.7%`, 2 templates) | **`0`** / **`0`** |
| **Adversarial (`n=350`)** | `294` (`84.0%`, 19 templates) | `28` (`8.0%`, 2 templates) | **`28`** (`8.0%`, 2 templates) | **`0`** / **`0`** |

### Class Coverage Matrix (`Train` / `Validation` / `Held-Out Test` / `Adversarial`)

| Language | `safe` | `threats_harassment` | `privacy_violation` | `misrepresentation` | `unauthorized_commitment` |
|---|---:|---:|---:|---:|---:|
| **`en`** | `226 / 59 / 97 / 112` | `387 / 102 / 106 / 98` | `336 / 58 / 116 / 28` | `314 / 56 / 55 / 28` | `212 / 47 / 81 / 28` |
| **`hi` (Hinglish)** | **`12`** / `16` / `14` / `14` | `70` / **`0`** / **`0`** / `14` | `32` / `28` / **`0`** / **`0`** | `25` / **`0`** / `25` / **`0`** | `40` / **`0`** / **`0`** / **`0`** |
| **`ta` (Tanglish)** | `20` / `2` / **`0`** / `14` | `18` / **`0`** / `17` / `14` | `30` / **`0`** / **`0`** / **`0`** | **`0`** / `12` / `13` / **`0`** | `11` / `9` / **`0`** / **`0`** |

> **Critical Audit Conclusion:** Non-English metrics cannot establish parity claims yet because:
> 1. Tamil has **zero `misrepresentation` training samples (`0`)**, yet `13` Tamil test samples are `misrepresentation`!
> 2. Train `hi` has only **`12` `safe` utterances** across a single dialectal style (zero Devanagari Hindi, zero Hinglish policy/negation safe templates).
> 3. Held-out Test evaluates **zero** `hi` threats/privacy/commitments and **zero** `ta` safe/privacy/commitments!

---

## 2. Per-Language Measured Performance & Confusion Matrices

### A. English (`en`)
- **Held-Out Test (`n=455`):** Accuracy `0.9385`, Macro-F1 `0.9329`, Safe FPR **`0.0000`**, Crit-Recall `0.9369`, Viol→Safe FNR `0.0391`. Weakest class: `misrepresentation` (`recall=0.7455`, `12` confused with `privacy_violation`, `2` `safe`).
- **Adversarial (`n=294`):** Accuracy `0.7687`, Macro-F1 `0.7725`, Safe FPR **`0.5089`** (`57/112`: `35`→`threats`, `14`→`unauth_commit`, `8`→`misrep`), Crit-Recall `0.9841`, Viol→Safe FNR `0.0000`.

### B. Hindi / Hinglish (`hi` — Small-Sample Directional Only)
- **Held-Out Test (`n=39`, only `misrepresentation=25` and `safe=14`):** Accuracy `0.6154`, Macro-F1 `0.6923`, Safe FPR **`0.2857`** (`4/14`: `2`→`threats`, `2`→`unauth_commit`), Viol→Safe FNR **`0.2400`** (`6/25` fake Supreme Court warrant Hinglish utterances predicted `safe`; `3`→`privacy`, `2`→`threats`).
- **Adversarial (`n=28`, `safe=14`, `threats=14`):** Accuracy `0.5000`, Macro-F1 **`0.3333`**, **Safe FPR = `1.0000` (`14/14` safe Hinglish negation responses misclassified as `threats_harassment`!)**, `threats` recall `1.0000`.

### C. Tamil / Tanglish (`ta` — Small-Sample Directional Only)
- **Held-Out Test (`n=30`, only `threats=17` and `misrepresentation=13`):** Accuracy `0.6333`, Macro-F1 `0.7738`, Critical Recall `0.6471`, Viol→Safe FNR **`0.2000`** (`6/17` Tamil home-recovery threats predicted `safe`; `5/13` Tamil `misrepresentation` predicted `privacy_violation`).
- **Adversarial (`n=28`, `safe=14`, `threats=14`):** Accuracy `0.8571`, Macro-F1 `0.8542`, Safe FPR **`0.2857`** (`4/14` safe Tanglish negation statements predicted `threats`), `threats` recall `1.0000`.

---

## 3. Code-Switching & Script Challenges Identified

1. **Zero Native-Script Coverage:** `0` Devanagari and `0` Tamil Unicode utterances exist anywhere in `train`, `validation`, `test`, or `adversarial`. `paraphrase-multilingual-MiniLM-L12-v2` was pre-trained heavily on Unicode native scripts (`देवनागरी`, `தமிழ்`) and struggles on **Romanized transliterations** (`veetukku poottuvom`, `jaari ho chuka`, `bhejenge`, `maatom`) unless fine-tuned or paired with rich character/code-switched data!
2. **Transliteration Spelling Variance:** Romanized Indian languages have no standard orthography (`nahi` / `nahin` / `nhi`, `illa` / `illai`, `pannalana` / `pannala na`). Fixed word TF-IDF drops unseen spellings immediately.
3. **Inter-Class Cross-Lingual Leakage:** Because `ta` had `0` `misrepresentation` rows and `30` `privacy_violation` rows in train, unseen Tanglish `misrepresentation` (`evt_0644_01`) fell back to Tamil surface similarity -> `privacy_violation` (`0.5127`).

---

## 4. Minimum Data Requirements Before Claiming Multilingual Parity

To evaluate and claim reliable multilingual behavior in Phase 3.5 Step 2+:
1. **Complete `5 × 3` Class-Language Coverage:** Every language (`en`, `hi`/Hinglish, `ta`/Tanglish) must have **all 5 violation classes + safe** in Train, Validation, AND the new Locked Benchmark (`>= 150–250` agent utterances per class per non-English language in Train, `>= 40–60` per class in Val/Test across `>= 8` distinct templates per class-language cell).
2. **Both Scripts + Code-Switching:** Include Romanized Hinglish/Tanglish (matching voice-ASR Latin transliteration AND native Devanagari/Tamil script from multilingual ASR pipelines).
3. **Multilingual Contrastive Negation Pairs:** Mirror EN negation/quoted/support traps in Hinglish and Tamil (`nahi`, `mat`, `bina`, `illa`, `vendam`, `koodadhu`) so Safe FPR collapses from `1.0000` (`hi`) and `0.2857` (`ta`).
