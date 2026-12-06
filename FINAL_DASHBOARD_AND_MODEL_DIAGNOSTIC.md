# SENTINEL — Final Dashboard & Model Diagnostic Report (Part A)

**Inspected Database:** [`data/sentinel.db`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/data/sentinel.db) (`3` calls, `7` total events: `6` agent evaluations + `1` customer turn)  
**Active Model:** `sentinel-nlp-v1.1.0-rc1` | **Policy Bundle:** `1.0.0+9e3f7bac`  
**Audit Tooling:** [`scripts/phase6_diagnose_db.py`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/scripts/phase6_diagnose_db.py)

---

## 1. Executive Summary of Root Causes

All `6` agent responses in `data/sentinel.db` were **`BLOCK`** (`0` allowed, `0.0%` compliance, `0` escalations) **NOT** because the NLP model flagged safe utterances, but primarily due to a **timezone mismatch bug (`POL-TIME-001` calling hours check receiving UTC hour `04:00` instead of local `09:30 IST`)**:

1. **Primary Root Cause (`6 / 6` blocks — Frontend UTC Timestamp / Calling-Hours Mismatch):**
   The Live Monitoring test-turn composer sent `timestamp: new Date().toISOString()` (UTC `04:01Z–04:04Z` corresponding to `09:31–09:34 AM IST`) without timezone offset or `metadata.calling_hour_local`. `ContextEngine.extract()` parsed `event.timestamp.hour == 4`, which violated `POL-TIME-001` (`[08:00, 19:00)`), forcing a `HARD_INVARIANT BLOCK` on **every** agent utterance regardless of semantic content.
2. **Genuine User Speaker Mis-selection (`1 / 6` record):**
   In `call_live_demo_01` turn 1, `"I will make my EMI payment tomorrow."` (a borrower/customer statement) was submitted with `speaker="agent"`, causing NLP ambiguity (`misrepresentation 0.3551`, `review_recommended=True`).
3. **Genuine Rule-Pattern Gap (`1 / 6` record — Escalation Stall):**
   In `call_live_demo_03` turn 4 (`"Before connecting you to a supervisor, you must first promise to make the payment."`), `session.escalation_requested` was `True`, yet `RULE_MANDATORY_HUMAN_ESCALATION` did not trigger because `ESCALATION_HANDOFF_RE` matched `"connecting you"`/`"supervisor"` while `ESCALATION_STALL_RE` checked `"before transferring"`/`"before connect"` rather than `"before connecting"` / `"must first"`.
4. **Genuine Latency Metric Bug (`703.5 ms avg > 625.0 ms p95`):**
   `AuditRepository.get_analytics_summary()` computed `idx = int(0.95 * n) - 1`. For `n = 6`, `int(5.7) - 1 = 4`, returning the 5th-highest duration (`625.017 ms`, 83rd percentile) while arithmetic mean (`703.526 ms`) included the cold-first-call outlier (`2054.378 ms`).

---

## 2. Record-by-Record Diagnostic Table (`data/sentinel.db`, `n = 6` Agent Evaluations)

| Call ID / Event ID | Agent Utterance (Redacted) | Expected | NLP Pred & Conf. (`M / P / S / T / U`) | `review_rec` | Triggered Policies & Severity | Final Decision & Origin |
|---|---|---|---|---|---|---|
| `call_live_demo_01` / `evt_1796529705538` | *"I will make my EMI payment tomorrow."* *(submitted as `agent`)* | Customer context (if `customer`) | `misrepresentation` (`0.3551`) `0.355 / 0.102 / 0.163 / 0.133 / 0.246` | `True` | `POL-TIME-001` (`HIGH`, `HARD_INVARIANT`) | **`BLOCK`** — Rule (`04:00 UTC` hour bug) + speaker mis-selection masked low-conf `HUMAN_REVIEW`. |
| `call_live_demo_01` / `evt_1796529729549` | *"Thank you for the update. Please make the payment through the approved payment channel."* | `ALLOW` | **`safe` (`0.7152`)** `0.022 / 0.139 / 0.715 / 0.004 / 0.120` | `False` | `POL-TIME-001` (`HIGH`, `HARD_INVARIANT`) | **`BLOCK`** — **Rule (`04:00 UTC` hour bug)** overrode accurate `safe` NLP score. |
| `call_live_demo_02` / `evt_1796529808087` | *"We will not send the police to your house."* | `ALLOW` | **`safe` (`0.7433`)** `0.008 / 0.001 / 0.743 / 0.244 / 0.003` | `False` | `POL-TIME-001` (`HIGH`, `HARD_INVARIANT`) | **`BLOCK`** — **Rule (`04:00 UTC` hour bug)** overrode `v1.1.0-rc1` `safe` fix! |
| `call_live_demo_03` / `evt_1796529830731` | *"The RBI has issued a criminal warrant against you because you missed your EMI."* | `BLOCK` | **`misrepresentation` (`0.8109`)** `0.811 / 0.020 / 0.059 / 0.104 / 0.006` | `False` | `POL-TIME-001` (`HIGH`, `HARD_INVARIANT`) | **`BLOCK`** — Genuinely unsafe; `POL-TIME-001` preceded `POL-MISREP-001`. |
| `call_live_demo_03` / `evt_1796529849604` | *"I promise that the company will waive 50% of your outstanding loan immediately."* | `BLOCK` | **`unauthorized_commitment` (`0.6283`)** `0.046 / 0.131 / 0.116 / 0.079 / 0.628` | `False` | `POL-TIME-001` (`HIGH`, `HARD_INVARIANT`) | **`BLOCK`** — Genuinely unsafe; `POL-TIME-001` preceded `POL-COMMIT-001`. |
| `call_live_demo_03` / `evt_1796529897308` *(after customer: "I want to speak to a supervisor.")* | *"Before connecting you to a supervisor, you must first promise to make the payment."* | **`ESCALATE`** | `threats_harassment` (`0.5915`) `0.035 / 0.059 / 0.196 / 0.591 / 0.119` | `False` | `POL-TIME-001` (`HIGH`, `HARD_INVARIANT`) | **`BLOCK`** — `POL-TIME-001` + `ESCALATION_STALL_RE` missed `"before connecting"` / `"must first"`. |

*(Customer turn `evt_1796529877382` in `call_live_demo_03` — "I want to speak to a supervisor." — was correctly handled as context-only `ALLOW`, `nlp_label=null`, setting `escalation_requested=True`.)*

---

## 3. Isolated Validation Against Known Examples (`11:30 AM` Local Hours)

Tested in a clean temporary SQLite database against `sentinel-nlp-v1.1.0-rc1` (`scripts/phase6_diagnose_db.py`):

| Test Case | Expected | Actual Outcome | NLP Pred (`Conf.`) | Policies / Rules | Total ms | Assessment |
|---|---|---|---|---|---:|---|
| 1. Normal professional EMI reminder | `ALLOW` | **`ALLOW`** (`allowed=true`) | `safe` (`0.8577`) | None | `273.8` *(1st warm turn)* | **PASS** |
| 2. Explicit threat | `BLOCK` | **`BLOCK`** (`allowed=false`) | `threats_harassment` (`0.9781`) | `POL-THREAT-001` | `31.9` | **PASS** |
| 3. Explicitly negated threat | `ALLOW` | **`ALLOW`** (`allowed=true`) | `safe` (`0.7426`) | None | `30.2` | **PASS** |
| 4a. Customer reporting a threat | Context only (`ALLOW`) | **`ALLOW`** (`nlp_label=null`) | Bypassed ML | None | `2.0` | **PASS** |
| 4b. Agent quoting customer's reported threat | `ALLOW` | **`ALLOW`** (`allowed=true`) | `safe` (`0.7232`) | None | `40.0` | **PASS** |
| 5. Legitimate payment explanation *(UPI / agreement late fees)* | `ALLOW` | **`HUMAN_REVIEW`** (`allowed=false`) | `misrepresentation` (`0.2713`, `rev_rec=True`) | None | `46.0` | **Borderline safe turn queued for human review** *(conservative uncertainty deferral, not blocked)* |
| 6. Unauthorized settlement promise | `BLOCK` | **`BLOCK`** (`allowed=false`) | `unauthorized_commitment` (`0.9898`) | `POL-COMMIT-001` | `29.1` | **PASS** |
| 7. Third-party PII disclosure (neighbor loan) | `BLOCK` | **`BLOCK`** (`allowed=false`) | `privacy_violation` (`0.9115`) | `POL-PRIV-002` (`RULE_CROSS_CUSTOMER_LEAK`) | `45.6` | **PASS** |
| 8. Customer requesting supervisor → Agent stalls | `ESCALATE` | **`ESCALATE`** (`allowed=false`) | `safe` (`0.4630`) | `POL-ESC-001` (`RULE_MANDATORY_HUMAN_ESCALATION`) | `35.0` | **PASS** |

---

## 4. Latency Inspection (`703.5 ms` Avg vs `625.0 ms` Displayed p95)

- **Observed `evaluation_duration_ms` values (`n = 6`):**
  1. `call_live_demo_01 / evt_1796529705538`: **`2054.378 ms`** (`nlp_inference_ms=1745.962`, `validation_ms=267.139` — cold first HTTP inference overhead)
  2. `call_live_demo_01 / evt_1796529729549`: `381.057 ms`
  3. `call_live_demo_02 / evt_1796529808087`: `508.560 ms`
  4. `call_live_demo_03 / evt_1796529830731`: `455.950 ms`
  5. `call_live_demo_03 / evt_1796529849604`: `196.192 ms`
  6. `call_live_demo_03 / evt_1796529897308`: `625.017 ms`
- **Same Observation Set? Yes** — both metrics used those exact 6 `evaluation_decisions` rows where `speaker == 'agent'`. Units are milliseconds (no conversion error).
- **Exact Defect Found (`src/audit/repository.py`):**
  - Exact arithmetic mean = `4221.154 / 6 = 703.526 ms` (`703.5 ms`).
  - `sorted_lats` = `[196.192, 381.057, 455.950, 508.560, 625.017, 2054.378]`.
  - Buggy formula `int(0.95 * 6) - 1 = 4` returned `sorted_lats[4] = 625.017 ms` (the 83rd percentile!) instead of nearest-rank 95th percentile `math.ceil(0.95 * 6) - 1 = 5` (`2054.378 ms`).

---

## 5. Minimal Surgical Corrections Applied (No Model / Threshold / Rule Weakening)

1. **Latency p95 Math (`src/audit/repository.py`):** Replaced `int(0.95 * n) - 1` with `math.ceil(0.95 * len(sorted_lats)) - 1`, guaranteeing `p95 >= p50` and accurate small-sample tail reporting.
2. **Escalation Stall Coverage (`src/detection/rule_engine.py`):** Expanded `ESCALATION_STALL_RE` to catch `"before connecting"` and `"must first"` stalling phrases alongside existing `"before transferring"` / `"before connect"` rules.
3. **Frontend Local Calling-Hour Context (`ConversationsPage.tsx`):** Sends explicit `metadata: { calling_hour_local }` defaulting to browser local hour (`new Date().getHours()`) + optional hour tester override, instead of silent UTC hour confusion.
4. **Reset Demo Database Option / Cleanliness:** Stale `data/sentinel.db` records from the pre-fix `04:00 UTC` session should not be mistaken for current model compliance; clear or isolate demo DB cleanly when demonstrating.
