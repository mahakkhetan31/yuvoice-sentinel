# SENTINEL — Frontend Implementation Report (Phase 4)

**Frontend Stack:** React `18.3.1`, Vite `6.4.6`, TypeScript `5.7.2` (strict), Tailwind CSS `3.4.17`, Recharts `2.15.4`, React Router DOM `6.28.0`, Lucide React `0.475.0`  
**Design Identity:** Independent enterprise fintech light workspace (`#F7F8F6` background, `#FFFFFF` cards, `#E8EBE8` borders, `#252B33` charcoal, `#6689B7` muted blue, `#8BAE9A` soft sage, `#B6A8D8` lavender), original geometric SVG shield/check brand mark ([`BrandMark.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/components/BrandMark.tsx)), Inter typography, and consistent `ALLOW` / `WARN` / `BLOCK` / `ESCALATE` / `HUMAN_REVIEW` badges.

---

## 1. Completed Pages (`7 / 7`)

| Route | Page Component | Key Implemented Capabilities |
|---|---|---|
| `/` | [`OverviewPage.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/pages/OverviewPage.tsx) | 6 clickable KPI summary cards (calls, evaluations, allowed, blocked, escalations, human reviews), live `/ready` system status strip, 6-step plain-English safety flow diagram ([`SafetyFlowDiagram.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/components/SafetyFlowDiagram.tsx)), 3 Recharts charts (Intervention Distribution, Safety Events Over Time from `/audit`, Violation Categories), Recent Compliance Activity table, and calm empty state when DB has 0 calls. |
| `/monitoring` | [`LiveMonitoringPage.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/pages/LiveMonitoringPage.tsx) | Searchable/filterable call session list (`ACTIVE` / `ESCALATED` / `ALL`), interactive **"Send Test Turn"** composer calling `POST /api/v1/events/ingest` (customer) or `POST /api/v1/gateway/evaluate` (AI agent), clear Customer-vs-Agent turn timeline with redacted text, plain-English intervention summaries, and expandable Technical & Rule Details drawer. |
| `/analytics` | [`SafetyAnalyticsPage.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/pages/SafetyAnalyticsPage.tsx) | Powered strictly by `/api/v1/analytics/summary` and `/api/v1/audit` (with date range filter `start_time`/`end_time`), Compliance Rate / Human-Review Frequency / Critical Violations / Avg+p95 Latency cards, Recharts Intervention Donut, Decision Trend Line Chart, Violation Categories Bar Chart, and Language Distribution Bar Chart. |
| `/policies` | [`PolicyManagementPage.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/pages/PolicyManagementPage.tsx) | Policy registry table (`GET /api/v1/policies`), policy inspector with safe fallback message & enforcement mode, immutable version editor (`PATCH /api/v1/policies/{id}`) protected by confirmation modal ([`ConfirmDialog.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/components/ConfirmDialog.tsx)), and clearly labeled non-mutating **Policy Mutation Simulator** (`POST /api/v1/policies/mutate/simulate`) with impact KPIs & comparison diff table. |
| `/audit` | [`AuditLogsPage.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/pages/AuditLogsPage.tsx) | Server-filtered immutable audit ledger (`call_id`, `intervention_action`, `policy_id`, `limit=25`, `offset` pagination), client search, timestamp/duration sorting, and expandable decision details showing redacted text, classifier confidence, and deterministic rule findings. |
| `/adversarial` | [`AdversarialTestingPage.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/pages/AdversarialTestingPage.tsx) | Tab 1: Interactive Adversarial Benchmark runner (`POST /api/v1/adversarial/run`) with limit/language/category filters, 7 metric cards (Total, Exact Passed, Failed, Accuracy, Macro-F1, Safe FPR, Critical Recall), Recharts Gateway Intervention & Per-Class F1/Recall charts, and misclassified filter table. Tab 2: Ephemeral Custom Statement Tester (`POST /api/v1/adversarial/custom`). |
| `/settings` | [`SettingsPage.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/pages/SettingsPage.tsx) | Live `/health` & `/ready` subsystem diagnostics (DB dialect, NLP model version, active policy bundle version, warm-up ms), configurable Backend Base URL (`localStorage`), masked in-memory session `X-API-Key` input (never persisted or exposed), and governance summary (`sentinel-nlp-v1.1.0-rc1` vs rollback `sentinel-nlp-v1.0.0`). |

---

## 2. Shared Components & API Integration

- **Centralized API Client ([`client.ts`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/api/client.ts)) & TypeScript Contracts ([`sentinel.ts`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/types/sentinel.ts)):** Mapped directly to Pydantic v2 backend schemas across all 14 connected endpoints (`/health`, `/ready`, `/api/v1/events/ingest`, `/api/v1/gateway/evaluate`, `/api/v1/calls`, `/api/v1/calls/{id}`, `/api/v1/audit`, `/api/v1/analytics/summary`, `/api/v1/policies`, `PATCH /api/v1/policies/{id}`, `/api/v1/policies/mutate/simulate`, `/api/v1/adversarial/run`, `/api/v1/adversarial/custom`).
- **UI Infrastructure:** [`AppLayout.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/components/AppLayout.tsx) (responsive sidebar + mobile drawer + live `/ready` header badge), [`StatusBadge.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/components/StatusBadge.tsx), [`ToastContext.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/components/ToastContext.tsx), [`StateViews.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/components/StateViews.tsx) (loading, empty, 401 auth prompt, network error banner).

---

## 3. Build, Integration Verification & Honest Limitations

- **TypeScript & Production Bundle (`tsc -b && vite build`):** Exited with code `0` (`dist/` bundle generated cleanly, zero TS errors).
- **Live Vite Proxy → FastAPI Integration (`scripts/verify_vite_proxy_e2e.py`):** Verified `http://localhost:5173` serving the React app and proxying `/health`, `/ready` (`sentinel-nlp-v1.1.0-rc1`), `/api/v1/events/ingest`, `/api/v1/gateway/evaluate`, `/api/v1/calls`, `/api/v1/calls/{id}`, `/api/v1/audit`, `/api/v1/analytics/summary`, `/api/v1/policies`, `/api/v1/policies/mutate/simulate`, `/api/v1/adversarial/custom`, and `/api/v1/adversarial/run` end-to-end against live FastAPI (`PASSED`).
- **Automated Chrome Browser QA Limitation:** Interactive headless/DevTools Chrome UI screenshot inspection could not connect on this host (`DevToolsActivePort` missing / Chrome remote debugging disabled on host), so visual rendering in Chrome was not executed directly by the browser subagent and should be visually inspected locally using the startup commands below.
- **Polling vs. Streaming:** Overview/Settings status uses explicit Refresh buttons and 30s `/ready` health polling (no fabricated WebSocket streaming claims).

---

## 4. Exact Commands to Start Backend & Frontend

**Terminal 1 — Start SENTINEL Backend (with `sentinel-nlp-v1.1.0-rc1` or omit `SENTINEL_MODELS_DIR` for `v1.0.0` rollback):**
```powershell
$env:SENTINEL_MODELS_DIR = "models_v1_1_rc1"
python -m uvicorn src.main:app --host 127.0.0.1 --port 8000 --workers 1
```

**Terminal 2 — Start SENTINEL Frontend (`http://localhost:5173`):**
```powershell
cd frontend
npm run dev
```
