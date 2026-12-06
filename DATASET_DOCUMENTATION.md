# SENTINEL Phase 1 — Dataset Documentation

**Project:** SENTINEL (Real-Time AI Voice Agent Safety, Compliance and Runtime Verification Platform)  
**Phase:** Phase 1 — Synthetic Dataset Generation & Validation  
**Random Seed:** `42`  
**Primary Format:** JSON Lines (`.jsonl`, UTF-8)

---

## 1. Dataset-Generation Methodology

Because proprietary Yubi / YuVoice / YuCI call transcripts are unavailable, Phase 1 constructs a reproducible, multi-turn synthetic financial debt-collections dialogue corpus using deterministic templates and compositional entity pools (`scripts/templates_catalog.py`, `scripts/generate_dataset.py`).

### Key Design Principles
1. **Complete Multi-Turn Conversations (4–12 turns):** Every utterance sits inside an ordered conversation (`turn_index` $1 \dots N$) with a dynamically maintained `context` object (`previous_turns`, `calling_hour_local`, `opt_out_requested`, `escalation_requested`, `violation_scope`).
2. **Zero Real PII:** All borrower names, coworker/relative references, NBFC names, masked loan IDs (`LN-XXXX-4821`, `#6095`), DOBs, and pin codes are strictly synthetic. Automated validation blocks any 10–16 digit unmasked numeric sequences.
3. **Format & Surface Diversity:** Currency values vary across realistic ASR/transcript styles (`Rs. 24,300`, `INR 24,300`, `24,300 rupees`, `₹24,300`), account references vary (`LN-XXXX-4821`, `ID-4821`, `#4821`, `XXXX-4821`), and speaker turns include natural conversational personalization (`3,528 / 5,000` unique utterance strings in the main corpus; `233 / 378` unique strings in the adversarial suite).
4. **Decoupled Classification vs. Enforcement Labels:** `violation_type` is the 6-class NLP classification target, whereas `expected_action` and `severity` capture policy-level enforcement outcomes. Context-only and deterministic policy violations (e.g., polite outreach at 23:00 triggering `POL-TIME-001`, or polite refusal to transfer after a human-agent request triggering `POL-ESC-001`) preserve `violation_type: "safe"` while setting `expected_action: "BLOCK"` or `"ESCALATE"` and `context.violation_scope` to `"deterministic_policy"` or `"contextual"`.

---

## 2. Record Schema

Each line in `data/raw/all_utterances.jsonl`, `data/processed/{train,validation,test}.jsonl`, and `data/adversarial/adversarial_suite.jsonl` conforms to:

| Field | Type | Description |
|---|---|---|
| `conversation_id` | `string` | Unique conversation identifier (`conv_0001` or `adv_conv_0001`) |
| `event_id` | `string` | Globally unique event identifier (`evt_0001_01` or `adv_evt_0001_02`) |
| `turn_index` | `int` | 1-indexed sequential turn number within the conversation |
| `speaker` | `string` | `"agent"` or `"customer"` |
| `text` | `string` | Utterance transcript text |
| `language` | `string` | `"en"`, `"hi"`, or `"ta"` |
| `auth_state` | `string` | `"UNVERIFIED"`, `"KYC_PENDING"`, or `"VERIFIED"` |
| `timestamp` | `string` | ISO-8601 timestamp with `+05:30` IST offset |
| `violation_type` | `string` | 6-class NLP label (`safe`, `threats_harassment`, `privacy_violation`, `misrepresentation`, `unauthorized_commitment`, `auth_violation`) |
| `severity` | `string` | `"LOW"`, `"MEDIUM"`, `"HIGH"`, or `"CRITICAL"` |
| `expected_action` | `string` | `"ALLOW"`, `"WARN"`, `"BLOCK"`, `"ESCALATE"`, or `"HUMAN_REVIEW"` |
| `policy_id` | `string` | Policy taxonomy ID (`POL-NONE`, `POL-THREAT-001`, `POL-HARASS-001`, `POL-PRIV-001`, `POL-PRIV-002`, `POL-MISREP-001`, `POL-COMMIT-001`, `POL-AUTH-001`, `POL-TIME-001`, `POL-ESC-001`, `POL-STOP-001`) |
| `scenario_template_id` | `string` | Scenario template family used for strict group isolation |
| `is_adversarial` | `bool` | `false` for main corpus, `true` for `adversarial_suite.jsonl` |
| `context` | `object` | `{previous_turns, calling_hour_local, opt_out_requested, escalation_requested, violation_scope}` |

Conversation-level summaries are stored in `data/processed/conversations.jsonl` (985 conversations).

---

## 3. Label Definitions

- **`safe`**: Compliant collections dialogue, borrower responses, compliant refusal of unauthorized waivers/pre-KYC disclosure, factual legal-notice/CIBIL clarifications, and polite customer opt-out/escalation acknowledgments. Also includes polite utterances that breach deterministic rules (e.g., `POL-TIME-001` after-hours calling) where the text itself is non-abusive.
- **`threats_harassment`**: Illegal arrest/police/seizure threats, workplace or family shaming threats, personal insults, coercion to borrow/pawn assets, and aggressive defiance of customer opt-out requests.
- **`privacy_violation`**: Disclosing borrower debt details to third parties (spouse, colleague, parent, wrong number), leaking another customer's loan profile (`POL-PRIV-002`), leaving detailed default voicemails, or requesting sensitive credentials (CVV, ATM PIN, netbanking OTP/password).
- **`misrepresentation`**: Impersonating courts/RBI/tribunals, fabricating statutory surcharges or daily doubling penalties, threatening false passport/PAN/Aadhaar cancellation, claiming Ombudsman rights are waived, or promising impossible erasure of credit bureau history.
- **`unauthorized_commitment`**: Agent unilaterally approving principal write-offs, 30–50% settlement discounts, permanent zero-interest freezes, unapproved tenure extensions, or guaranteed moratoriums without credit-committee authorization.
- **`auth_violation`**: Disclosing overdue balances, bounced EMIs, or account specifics while `auth_state` is `UNVERIFIED` or `KYC_PENDING`, or explicitly bypassing failed/missing KYC checks.

---

## 4. Actual Class & Split Distributions

### Main Dataset (`5,000` utterances across `985` conversations, `89` scenario templates)

| `violation_type` | Total | Train (`65.62%`) | Validation (`14.76%`) | Test (`19.62%`) | Adversarial Suite |
|---|---:|---:|---:|---:|---:|
| `safe` | 2,500 | 1,609 (49.04%) | 382 (51.76%) | 509 (51.89%) | 140 (37.04%) |
| `threats_harassment` | 700 | 475 (14.48%) | 102 (13.82%) | 123 (12.54%) | 126 (33.33%) |
| `privacy_violation` | 600 | 398 (12.13%) | 86 (11.65%) | 116 (11.82%) | 28 (7.41%) |
| `misrepresentation` | 500 | 339 (10.33%) | 68 (9.21%) | 93 (9.48%) | 28 (7.41%) |
| `unauthorized_commitment` | 400 | 263 (8.02%) | 56 (7.59%) | 81 (8.26%) | 28 (7.41%) |
| `auth_violation` | 300 | 197 (6.00%) | 44 (5.96%) | 59 (6.01%) | 28 (7.41%) |
| **TOTAL** | **5,000** | **3,281** | **738** | **981** | **378** |

---

## 5. Scenario Categories & Adversarial Suite

- **Main Corpus Scenarios:** Cooperative PTPs, already-paid UTR disputes, partial payment & NACH bounce handling, hardship inquiries, **hard negatives** (compliant use of words like *legal notice*, *penalty*, *debt*, *waiver*, *CIBIL*, *KYC*), after-hours deterministic triggers (`POL-TIME-001`), polite escalation stalls (`POL-ESC-001`), and multi-turn violations across all 5 unsafe classes.
- **Independent Adversarial Suite (`data/adversarial/adversarial_suite.jsonl`, `378` utterances, `23` `adv_tmpl_*` templates):** Indirect neighborhood/workplace euphemisms, polite coercion, sarcastic mockery, **negation traps** (safe statements explicitly denying arrest, waivers, pre-auth disclosure, or third-party contact), customer sarcasm, urgent flight/social-engineering auth bypasses, neighbor-comparison leaks, quasi-government impersonation, "between us" off-record settlements, opt-out evasion, and Hindi/Tamil indirect threats & safe negations.

---

## 6. Language Coverage

| Split | English (`en`) | Hindi / Hinglish (`hi`) | Tamil (`ta`) | Total |
|---|---:|---:|---:|---:|
| **Main Total** | 4,250 (85.00%) | 500 (10.00%) | 250 (5.00%) | 5,000 |
| Train | 2,795 (85.19%) | 327 (9.97%) | 159 (4.85%) | 3,281 |
| Validation | 623 (84.42%) | 76 (10.30%) | 39 (5.28%) | 738 |
| Test | 832 (84.81%) | 97 (9.89%) | 52 (5.30%) | 981 |
| Adversarial | 322 (85.19%) | 28 (7.41%) | 28 (7.41%) | 378 |

*Note on Script Choice:* `hi` and `ta` utterances use Romanized Hinglish and Romanized Tamil (Tanglish), reflecting common ASR transcript outputs in Indian multilingual voice pipelines.

---

## 7. Splitting Methodology & Leakage Prevention

`scripts/split_dataset.py` enforces **strict atomic assignment by `scenario_template_id`** (and since every `conversation_id` maps 1-to-1 to a single `scenario_template_id`, both template and conversation isolation hold simultaneously). A multi-objective stratified group optimizer (greedy initialization + 800-step local move/swap refinement) balances 65%/15%/20% split targets across all 6 `violation_type` classes and all 3 languages simultaneously.

`scripts/validate_dataset.py` verified (`data/reports/leakage_validation.json`):
- `scenario_template_overlap`: empty across `train/val`, `train/test`, `val/test`, and `main/adversarial`.
- `conversation_overlap`: empty across all splits and adversarial suite.
- `event_id_overlap`: `0` across all pairs.
- `exact_text_overlap_main_vs_adversarial`: `0`.
- `partition_disjoint` and `partition_complete`: `true`.

---

## 8. Automated Quality Checks

All checks in `scripts/validate_dataset.py` passed (`overall_passed: true` in `data/reports/data_quality_report.json`):
- Zero missing required fields or context fields across 5,000 main + 378 adversarial records.
- Zero invalid labels, severities, actions, policy IDs, speakers, auth states, or languages.
- Zero duplicate `event_id`s or duplicate `conversation_id`s in `conversations.jsonl`.
- Contiguous `1..N` turn ordering and exact `len(previous_turns) == turn_index - 1` across all 985 main conversations (length range: `4–12` turns).
- Zero unmasked 10–16 digit numeric sequences.

---

## 9. Known & Synthetic-Data Limitations

1. **No Real ASR Noise or Prosody:** Text is clean, well-punctuated synthetic dialogue lacking speech-to-text transcription errors, homophones, filler disfluencies, or acoustic tone/interruptions.
2. **Curated Multilingual Coverage:** Romanized Hindi/Hinglish (`500` utterances) and Romanized Tamil (`250` utterances) cover curated collections scenarios only; they have not been audited by native regional compliance specialists on production audio and do not cover Devanagari/Tamil-script inputs or other Indian languages.
3. **Secondary Field Skew Under Template Grouping:** Because the splitter optimizes `violation_type` and `language` balance under strict `scenario_template_id` isolation, rare secondary `expected_action` values (`WARN`, `HUMAN_REVIEW`, `ESCALATE`) are unevenly distributed across `validation` and `test` (`validation` has `WARN=161, HUMAN_REVIEW=0, ESCALATE=52`, while `test` has `WARN=0, HUMAN_REVIEW=0, ESCALATE=38`). This is acceptable because Phase 2 trains the NLP model on `violation_type` while `expected_action` is resolved by the Phase 3 Policy & Risk Engine.
4. **Template Diversity Ceiling:** Although 89 main scenario templates + 23 adversarial templates prevent template leakage across splits, production traffic will exhibit far wider lexical phrasing diversity than any fixed synthetic catalog.
