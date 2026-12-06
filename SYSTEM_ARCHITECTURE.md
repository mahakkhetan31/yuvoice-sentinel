# SENTINEL — System Architecture

> **Positioning:** SENTINEL is an independently developed runtime safety, policy compliance, and verification layer for financial collections voice agents. It is not an official Yubi product or official Yubi integration.

---

## 1. End-to-End Architecture Overview

```text
+-----------------------------------------------------------------------------------+
|                        React + Vite + TypeScript UI (Port 5173)                   |
|  Overview · Live Monitoring · Analytics · Policies & Simulator · Audit · Lab · Ops|
+-----------------------------------------+-----------------------------------------+
                                          | REST + Vite Proxy (/api, /health, /ready)
                                          v
+-----------------------------------------------------------------------------------+
|                     FastAPI Gateway & Middleware Layer (Port 8000)                |
|  MaxRequestBodyMiddleware (64 KB) · SecurityHeadersMiddleware · CORS · X-API-Key  |
+----+-------------------------------------------------------------------------+----+
     |                                                                         |
     v                                                                         v
+--------------------+    +----------------------------------------------+    +-------------------+
| Session & Context  |    |      Dual-Layer Safety Evaluation Core       |    | Governance & Ops  |
| Manager            |--->| 1. Deterministic Rule Engine (POL-AUTH-001,  |    | - PolicyManager   |
| - CallLockRegistry |    |    POL-TIME-001, POL-STOP-001, POL-ESC-001,  |    | - Mutation Sim    |
| - Idempotency (I4) |    |    POL-PRIV-002, Harassment/Misrep/Commit)   |    | - Adversarial Lab |
| - SHA-256 Cust ID  |    | 2. Hybrid NLP Classifier (v1.1.0-rc1 / v1.0) |    | - RetentionSvc    |
| - Monotonic Seq/KYC|    +----------------------+-----------------------+    +-------------------+
+--------------------+                           |
                                                 v
                          +----------------------------------------------+
                          | PolicyDecisionEngine & InterventionGateway   |
                          | Priority: HARD_INVARIANT > HYBRID > ML > REV |
                          | Actions: ALLOW | WARN | BLOCK | ESCALATE | HR|
                          +----------------------+-----------------------+
                                                 |
                                                 v
                          +----------------------------------------------+
                          |   SQLite WAL Persistence (8 Tables)          |
                          |   - Conversation/Session (PII redacted)      |
                          |   - Append-Only audit_logs (ORM+SQL triggers)|
                          +----------------------------------------------+
```

---

## 2. Core Design Principles & Invariants (`I1–I10`)

1. **Strict Customer vs. Agent Role Separation:** Customer turns ingested via `/api/v1/events/ingest` update isolated call state (`auth_state`, `opt_out_requested`, `escalation_requested`, bounded turn history) and **never** enter the agent safety classifier.
2. **Deterministic Precedence (`I1`, `I2`):** Mandatory Policy-as-Code rules (pre-KYC account disclosure, calling hours `08:00–19:00`, do-not-call opt-out persistence, human escalation handoff, and credential requests) always override permissive ML predictions.
3. **Fail-Closed Intervention (`I3`, `I7`):** Blocked (`BLOCK`), escalated (`ESCALATE`), or held (`HUMAN_REVIEW`) responses never deliver unsafe candidate text; policy/model/DB failures fail closed instead of silently allowing.
4. **Immutable Audit & Data Lifecycle (`I6`, `I8`, `I10`):** Every decision records `model_version`, `policy_version`, redacted payloads (`[REDACTED_PAN]`, `[REDACTED_PHONE]`, `[REDACTED_SECRET]`), and rule findings in `audit_logs` protected by SQLite `BEFORE UPDATE/DELETE` triggers and ORM hooks. `RetentionService` cleans expired operational conversation data (`conversation_events`, `session_states`) while keeping `audit_logs` untouched.
5. **Non-Mutating Governance Tooling:** The Policy Mutation Simulator replays historical decisions against draft rule patches in memory without touching active production policies or audit records.
