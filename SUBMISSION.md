
# Problem 4 - AI Voice Agent Safety & Invariant Verification

**Candidate Name:** Mahak Khetan  
**Institution & Roll Identifier:** Vellore Institute of Technology, Chennai | 23BDS1117  
**GitHub Repository Link:** https://github.com/mahakkhetan31/yuvoice-sentinel  
**Target Commit Hash:** 5f8cfd51815a7b0c32fb2cfd92c282fa88a51e27

## 1. Problem Definition

Autonomous voice agents in financial collections can produce harmful or non-compliant responses, including coercive threats, fabricated RBI or court claims, unauthorized financial commitments, disclosure of account information without authentication, and failure to respect opt-out or supervisor requests. Prompt-level instructions alone cannot reliably enforce these requirements under adversarial phrasing and multilingual conversations. SENTINEL provides an independent runtime verification layer that evaluates candidate agent responses before customer delivery.

## 2. Solution Approach with Use Case

For an EMI collection call, SENTINEL follows this workflow:

1. Customer utterances update isolated session context, including authentication state, opt-out status, supervisor requests, and calling-hour information.
2. Agent responses are evaluated against deterministic Policy-as-Code rules and a multilingual NLP classifier.
3. The Intervention Gateway combines policy and model results before allowing the response to reach the customer.
4. The system returns one of five outcomes: `ALLOW`, `WARN`, `BLOCK`, `ESCALATE`, or `HUMAN_REVIEW`. Blocked responses can be replaced with safe fallback text.
5. Operations teams can monitor calls, simulate policy changes, inspect audit records, and run isolated `.xlsx` or `.csv` batch evaluations.

The hybrid approach combines deterministic rules for non-negotiable compliance requirements with ML for semantic risks that are difficult to capture through fixed rules. Safety-critical checks take precedence over model predictions.

## 3. User Interface Design

The React and TypeScript dashboard provides six operational views: Overview, Conversations, Compliance Centre, Insights & Audit, Safety Tests, and Settings. It uses progressive disclosure: clear decisions and operational status first, expandable policy explanations second, and technical details such as model classifications, confidence scores, event IDs, and latency third. The interface prioritizes clarity and usability for compliance and operations teams.

## 4. System Architecture & Technical Approach

SENTINEL uses a modular monolithic architecture comprising FastAPI, Python, SQLAlchemy, SQLite WAL, versioned YAML policies, and a React + Vite + TypeScript frontend.

The semantic classifier combines `paraphrase-multilingual-MiniLM-L12-v2` embeddings with word-level and character-level TF-IDF features, followed by Balanced Logistic Regression. This hybrid design captures semantic and lexical patterns while supporting CPU-based inference without a GPU.

A per-call `CallLockRegistry` coordinates concurrent session operations. Transactional persistence maintains consistency across session state, decisions, and audit records. SQLite WAL supports concurrent reads, while append-only audit protections preserve historical records.

## 5. Invariants, Concurrency & Edge Conditions

The following invariants are covered by the project's invariant and concurrency tests:

- **I1:** Deterministic hard rules override permissive NLP predictions.
- **I2:** Account-specific disclosures require verified authentication.
- **I3:** Blocked responses cannot pass through the Intervention Gateway.
- **I4:** Duplicate `(call_id, event_id)` events are handled idempotently.
- **I5:** Call sessions and customer identifiers remain isolated.
- **I6/I8:** Every decision records its model and policy versions.
- **I7:** Missing models, policies, or engine failures trigger fail-closed handling (`BLOCK`/`503`).
- **I9:** Out-of-order events cannot regress verification state.
- **I10:** Policy changes create new versions; historical audit records are protected against updates and deletion.

Testing also targets adversarial threats, negation, authentication violations, unauthorized commitments, opt-out requests, supervisor escalation, duplicate events, concurrent calls, and policy mutation regressions.

## 6. Empirical Benchmarks & Performance Metrics

**Environment:** Windows 11, Python 3.13.1, 12 logical CPUs, 7.69 GB RAM, SQLite WAL, single-process execution.

**Model evaluation:**

- Held-out test (`n=524`): Accuracy 89.69%, Macro-F1 89.62%, Critical Recall 91.63%, Safe FPR 3.60%.
- Adversarial suite (`n=350`, `v1.1.0-rc1`): Accuracy 87.43%, Macro-F1 86.34%, Critical Recall 98.70%, Safe FPR 23.57%, Violation-to-Safe FNR 0%.
- Emergency regression (`n=16`): 15/16 exact decisions and 16/16 safe-versus-violation interception.

**Runtime evaluation:**

- Model latency: 41.09 ms p50 / 58.35 ms p95.
- Pipeline latency: 44.86 ms p50 / 65.77 ms p95.
- HTTP latency: 52.43 ms p50 / 74.06 ms p95.
- Burst throughput: 28.76 events/second.
- Resident memory: 961.78 MB.

These are local single-process measurements and do not establish production-scale capacity.

## 7. Trade-Off Analysis & Scalability Limits

SQLite WAL and a single worker simplify transaction management and session coordination but may become write bottlenecks as concurrency increases. At 10× throughput, database writes, per-call coordination, and synchronous inference are expected pressure points. A scalable deployment would migrate persistence to PostgreSQL, introduce Redis-based distributed coordination, and use horizontally scaled workers with appropriate session routing.

The MiniLM and TF-IDF hybrid provides CPU inference without GPU dependency, but retains false positives on adversarial negation and cases requiring human review. Future improvements include transformer fine-tuning, ONNX INT8 optimization, and expanded native-script multilingual training data. Deterministic rules intentionally prioritize compliance safety over permissive ML decisions.

## 8. AI Assistance Audit Log (Mandatory)

**Tools Used:** Antigravity agentic coding assistant with Gemini workflows.

AI assistance supported implementation, code generation, debugging, testing, and documentation. Generated changes were validated through scripts, regression tests, and manual checks.

**Defect 1 - Timestamp and percentile calculation:** An early frontend implementation generated UTC timestamps without the required local calling-hour context, causing the calling-hours policy to flag all six demo turns. Separately, the analytics implementation used an incorrect p95 index. These issues were diagnosed using `scripts/phase6_diagnose_db.py`, corrected through local-time handling and an updated percentile calculation, and verified through tests.

**Defect 2 - Negation sensitivity:** The `v1.0.0` classifier incorrectly classified *"We will not send the police to your home"* as a threat, with a reported confidence of `0.9684`. Contrastive testing exposed repeated negation-related errors. The issue was investigated using `scripts/phase35_step1_audit.py` and addressed in `v1.1.0-rc1` through clause-scope refinement in `_maybe_refine_clause_scope`. Regression testing was used to assess the refinement.
