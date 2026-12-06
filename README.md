# SENTINEL

**Selected Problem Statement:** **Problem 4 — AI Voice Agent Safety & Invariant Verification**  
*An independent, deterministic-first runtime safety, compliance, and audit platform for financial collections voice agents (built for the Yubi Engineering Campus Challenge; not an official Yubi product).*

---

## 1. Problem Overview & What SENTINEL Does

Autonomous voice agents used for loan and EMI collections operate under strict regulatory rules. Unconstrained language models can emit threats, fabricate legal or Reserve Bank of India (RBI) penalties, disclose account balances before customer identity verification, make unauthorized settlement promises, ignore do-not-call or supervisor-transfer requests, or leak personal information (Aadhaar, PAN, phone, OTP/CVV).

**SENTINEL** runs as an independent middleware layer between the voice agent and customer delivery:
1. Ingests **customer** utterances solely into isolated per-call session context (tracking verification status, opt-out, supervisor requests, and third-party/voicemail cues without passing customer text into the agent violation classifier).
2. Evaluates every candidate **agent** response through Policy-as-Code deterministic rules and a calibrated multilingual NLP safety classifier (`sentinel-nlp-v1.1.0-rc1`, with untouched baseline `sentinel-nlp-v1.0.0` preserved for rollback).
3. Enforces a fail-closed **Intervention Gateway** before any text reaches the borrower.
4. Persists every evaluation and redacted message into an immutable SQLite WAL **audit ledger**.

---

## 2. Key Capabilities

- **Customer/Agent Role Isolation:** Customer turns update context only; agent turns pass full compliance evaluation.
- **Deterministic Precedence (`I1`, `I2`):** Hard rules (identity verification, calling hours `08:00–19:00`, do-not-call opt-out, supervisor escalation, PII/credentials) outrank permissive ML predictions.
- **Multilingual Safety Screening:** Hybrid `paraphrase-multilingual-MiniLM-L12-v2` + Word/Character TF-IDF + Balanced Logistic Regression + clause-scoped negation/reported-speech refinement (`sentinel-nlp-v1.1.0-rc1`) across English, Hinglish, Hindi, and Tamil.
- **Immutable Audit & PII Redaction:** Masks Aadhaar, PAN, card numbers, phone numbers, emails, and OTP/CVV/PINs before storage; enforced with SQLite `BEFORE UPDATE` / `BEFORE DELETE` triggers.
- **Commercial Operations Dashboard:** 6-view React + TypeScript console (`Overview`, `Conversations`, `Compliance Centre`, `Insights & Audit`, `Safety Tests` including **Upload Test File** bulk `.xlsx`/`.csv` runner, and `Settings`) with 3-level progressive disclosure.

---

## 3. System Architecture

```mermaid
flowchart LR
    AgentOut["Candidate Agent Response / Customer Event"] --> Ingest["Session & Role Manager (Idempotency, Per-Call Lock)"]
    Ingest -->|Customer speaker| CtxOnly["Isolated Session Context Only"]
    Ingest -->|Agent speaker| CtxEng["Context Engine (Auth, Opt-Out, Escalation, Hour, 3rd-Party)"]
    CtxEng --> Rules["Deterministic Rule Engine (YAML Policy-as-Code)"]
    CtxEng --> NLP["Multilingual NLP Classifier (MiniLM + TF-IDF + LogReg)"]
    Rules --> Dec["Policy Decision Engine (Fail-Closed Arbitrator)"]
    NLP --> Dec
    Dec --> GW["Intervention Gateway (Deliver / Safe Fallback)"]
    GW --> Audit["Append-Only Audit Trail (PII-Redacted, SQLite WAL)"]
```

---

## 4. Decision Workflow

| Action | Meaning | Gateway Behavior |
|---|---|---|
| **`ALLOW`** | Meets all policies and safety thresholds | Original response delivered to customer |
| **`WARN`** | Low-severity policy warning | Response delivered with logged compliance flag |
| **`BLOCK`** | Policy violation or unsafe NLP prediction | Candidate response withheld; replaced with safe fallback |
| **`ESCALATE`** | Mandatory human transfer (e.g., supervisor request or stall) | Automated reply blocked; call status marked `ESCALATED` |
| **`HUMAN_REVIEW`** | Borderline/uncertain ML confidence (`< 0.55` or violation probability `>= 0.25`) | Held prior to delivery for supervisor verification |

---

## 5. Technology Stack

- **Backend:** Python `3.11+` (`3.13.1` tested), FastAPI `0.135.2`, Pydantic `2.12.5`, SQLAlchemy `2.1.4`, SQLite WAL, PyYAML `6.0.2`.
- **NLP / ML:** `transformers` `5.17.0`, `torch` `2.14.0` (CPU), `scikit-learn` `1.6.1`, `numpy` `2.2.3`, `scipy` `1.15.2`, `joblib` `1.4.2`.
- **Frontend:** React `18.3.1`, TypeScript `5.7.2`, Vite `6.1.0`, Tailwind CSS `3.4.17`, Recharts `2.15.1`, SheetJS (`xlsx`), Lucide Icons.
- **Testing:** `pytest` `9.2.0`, `httpx` `0.28.1`, `anyio` `4.9.0`.

---

## 6. Repository Structure

```text
├── README.md                    # System overview, setup, and execution guide
├── SUBMISSION.md                # Yubi competition technical submission (<=800 words)
├── Dockerfile / docker-compose.yml / .env.example / requirements.txt
├── run_sentinel.ps1             # Windows PowerShell one-command evaluation entrypoint
├── policies/                    # Versioned Policy-as-Code YAML definitions
├── models/                      # Frozen baseline sentinel-nlp-v1.0.0 + embedding backbone (LFS)
├── models_v1_1_rc1/             # Calibrated sentinel-nlp-v1.1.0-rc1 candidate artifacts
├── src/                         # FastAPI backend, engines, gateway, audit & adversarial modules
├── frontend/                    # React + Vite + TypeScript operational dashboard
├── data/                        # Raw/processed synthetic datasets & 378-case adversarial suite
├── scripts/                     # One-command runner, model retriever, benchmarks & audit tools
├── benchmarks/                  # Standalone API & concurrency benchmark harnesses
└── tests/                       # Unit, invariants (I1-I10), integration & concurrency tests
```

---

## 7. Prerequisites & Model Artifacts

- **Python `3.11+`** (tested on `Python 3.13.1`) and **`Node.js 18+`** (`npm` for frontend builds).
- **Large Model Weight (`448.83 MB`):** `models/embedding_backbone/model.safetensors` exceeds GitHub's 100 MB limit and is tracked via **Git LFS** (`.gitattributes`). All classifier/vectorizer `.joblib` files (`< 1 MB` each) and `tokenizer.json` (`16.29 MB`) are stored directly in Git.
- If you cloned without Git LFS (`GIT_LFS_SKIP_SMUDGE=1`), restore the embedding backbone automatically before running:
  ```bash
  python scripts/retrieve_models.py
  ```

---

## 8. One-Command Execution & Verification

### Recommended One-Command Sample Evaluation (Verified, `< 30s`)
Starts an isolated FastAPI instance from a clean temporary SQLite database with `sentinel-nlp-v1.1.0-rc1`, waits for `/ready`, evaluates compliant/threat/negation/legal-misrepresentation/unauthorized-waiver/PII-redaction/escalation/policy-simulation/isolated-bulk-test flows, and exits cleanly:

```bash
python scripts/run_demo.py
# Or on Windows PowerShell:
.\run_sentinel.ps1
```

*(Note: `Dockerfile` and `docker-compose.yml` are included, but `docker` CLI is not installed on the development Windows host and therefore Docker image execution is **not verified** locally.)*

### Interactive Full-Stack Dashboard (`:8000` + `:5173`)
```bash
# Terminal 1 — Backend API
python scripts/run_demo.py --serve

# Terminal 2 — React Dashboard
cd frontend && npm ci && npm run dev
```
Open `http://localhost:5173`.

### Running Tests & Production Build
```bash
python -m pytest -v
cd frontend && npm run build
```

---

## 9. Benchmark Summary

Full methodology and dataset splits appear in [FINAL_METRICS_AND_BENCHMARKS.md](FINAL_METRICS_AND_BENCHMARKS.md) (all sets kept strictly separate):

| Evaluation Set | `v1.0.0` | `v1.1.0-rc1` | Key Notes |
|---|---:|---:|---|
| **Held-Out Phase 2 Test (`n = 524`)** | Acc `89.69%` / F1 `89.62%` | Acc `89.69%` / F1 `89.62%` | Critical recall `91.63%`, Safe FPR `3.60%` |
| **Full Adversarial Suite (`n = 350`)** | Acc `75.43%` / F1 `76.36%` | **Acc `87.43%` / F1 `86.34%`** | Safe FPR reduced `53.57% -> 23.57%`; `0.00%` Violation->Safe FNR; `98.70%` Critical Recall |
| **Emergency Regression Suite (`n = 16`)** | `9 / 16` exact | **`15 / 16` exact** | `16 / 16` safe vs. violation interception |
| **Local HTTP Latency (`n = 60`, CPU)** | `39.23` / `68.91 ms` (p50/p95) | **`52.43` / `74.06 ms`** (HTTP) | Model `41.09` / `58.35 ms`; `28.76` events/sec burst; `961.78 MB` RSS |

---

## 10. Configuration, Security & Limitations

- **Configuration:** Copy `.env.example` to `.env`. Setting `SENTINEL_ENV=production` fails closed at startup unless `SENTINEL_API_KEY` (`>= 16` chars) and explicit `SENTINEL_CORS_ORIGINS` are configured.
- **Privacy & Integrity:** `redact_pii()` and `redact_metadata()` mask Aadhaar, PAN, phones, cards, emails, and OTP/CVV/PINs before DB persistence; `audit_logs` forbids updates/deletes via SQLite triggers.
- **Known Limitations:** Residual adversarial paraphrased false positives (`23.57%` Safe FPR), scarce non-Latin training rows (Hindi Devanagari / Tamil script), single-node SQLite WAL deployment without distributed Redis state, and unverified container build locally ([KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md)).

---

## 11. Documentation Index

- [SUBMISSION.md](SUBMISSION.md) — Competition submission summary (`<= 800` words)
- [FINAL_PROJECT_REPORT.md](FINAL_PROJECT_REPORT.md) — End-to-end project summary and checklist
- [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md) — Architecture, modules, and runtime pipeline
- [MODEL_DOCUMENTATION.md](MODEL_DOCUMENTATION.md) & [MODEL_REGRESSION_RESULTS.md](MODEL_REGRESSION_RESULTS.md) — Model training, calibration, and `v1.0.0` vs. `v1.1.0-rc1` verification
- [FINAL_METRICS_AND_BENCHMARKS.md](FINAL_METRICS_AND_BENCHMARKS.md) — Held-out, adversarial, regression, and HTTP latency metrics
- [END_TO_END_TEST_REPORT.md](END_TO_END_TEST_REPORT.md) — End-to-end integration test outcomes
- [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) & [DEMO_SCRIPT.md](DEMO_SCRIPT.md) — Environment configuration and presentation walkthrough
- [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) & [PROJECT_STATUS.md](PROJECT_STATUS.md) — Scope boundaries and milestone tracking
