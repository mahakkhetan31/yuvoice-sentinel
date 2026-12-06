# SENTINEL — Frontend Data Abstraction & Progressive Disclosure Report (Parts B–C)

**Frontend Build:** `npm run build` (`tsc -b && vite build`) — **PASS** (`dist/index.html`, `dist/assets/index-DRMc_Mrs.css`, `dist/assets/index-u8UTHNzT.js`, built in `14.87s`)  
**Live Route Verification:** `11 / 11` routes & backwards-compatible redirects returned `HTTP 200 OK` on `http://127.0.0.1:5173`  
**Backend API Compatibility:** Zero breaking changes to FastAPI routes or schemas; `41 / 41` pytest tests pass in `38.71s`.

---

## 1. Navigation Consolidation (6 Top-Level Routes)

The previous 7-item interface was consolidated into **6 intuitive business-aligned routes** in [`AppLayout.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/components/AppLayout.tsx) and [`App.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/App.tsx), while preserving seamless `<Navigate>` redirects for legacy bookmarks:

| Consolidated Route | Navigation Label | Replaced / Consolidated Views | Primary User Focus |
|---|---|---|---|
| `/` | **Overview** | Simplified Executive Overview | Executive compliance KPIs, service readiness pill, `Intervention Breakdown`, `Recent Activity` |
| `/conversations` | **Conversations** | `Live Monitoring` *(redirected from `/monitoring`)* | Primary customer–agent transcript timeline with progressive disclosure and live test composer |
| `/compliance` | **Compliance Centre** | `Policy Management` + `Policy Simulator` *(redirected from `/policies`)* | Plain-language safeguard rules (`Active Safeguards`) & isolated `Impact Simulator` |
| `/insights` | **Insights & Audit** | `Safety Analytics` + `Audit Logs` *(redirected from `/analytics`, `/audit`)* | Compliance trends (`Analytics` tab) & searchable `Audit History` (`Audit` tab) |
| `/testing` | **Safety Testing** | `Adversarial Testing` *(redirected from `/adversarial`)* | Isolated `Benchmark Suite` & `Custom Phrase Tester` with clear non-production notice |
| `/settings` | **Settings** | System & Model Info | Subsystem readiness probes (`/health`, `/ready`), active model/policy versions, local API configuration |

*(Removed superseded page files: `LiveMonitoringPage.tsx`, `PolicyManagementPage.tsx`, `SafetyAnalyticsPage.tsx`, `AuditLogsPage.tsx`, `AdversarialTestingPage.tsx`.)*

---

## 2. Plain-English Category Mapping & Decision Language

Machine labels and snake_case rule categories are translated centrally via `CATEGORY_LABELS`, `formatCategoryLabel()`, and `explainInterventionPlain()` in [`StatusBadge.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/components/StatusBadge.tsx):

| Raw Machine Identifier | Default Human-Readable UI Label |
|---|---|
| `safe` | `Compliant interaction` |
| `threats_harassment` | `Threatening language` |
| `privacy_violation` | `Privacy breach` |
| `misrepresentation` | `Misleading or false claim` |
| `unauthorized_commitment` | `Unauthorized promise` |
| `auth_violation` | `Pre-verification disclosure` |
| `calling_hours` | `Restricted calling hours` |
| `opt_out` | `Do-not-call opt-out` |
| `escalation` | `Human escalation required` |

---

## 3. Progressive Disclosure Architecture (3 Tiers)

| Screen / Component | Tier 1 (Always Visible — Default Surface) | Tier 2 (Plain-English Summary) | Tier 3 (Expandable `Technical Details` / Advanced View) |
|---|---|---|---|
| **Sidebar (`AppLayout.tsx`)** | 6 clean navigation items + compact `System Ready` / `Degraded` / `Offline` pill | — | Model version, active policy count, DB dialect moved into **Settings** |
| **Overview (`OverviewPage.tsx`)** | 6 business cards (`Calls monitored`, `Responses checked`, `Safe responses`, `Responses blocked`, `Escalations requiring attention`, `Human reviews pending`), service status banner, `Intervention Breakdown` chart, `Recent Activity` table | Plain category names (`Finding`) + outcome badges (`Allow`, `Block`, `Escalate`, `Human Review`, `Warn`) | Pipeline latency & internal breakdowns live in **Insights & Audit** (`Analytics` tab); event inspection links directly to `/conversations?call=...` |
| **Conversations (`ConversationsPage.tsx`)** | Distinct `Customer` (blue-tinted card, left) vs `AI Voice Agent` (right card + decision badge) transcript flow; live test composer sending local timezone ISO (`formatLocalIsoTimestamp()`) + explicit `metadata.calling_hour_local` | One-line `explainInterventionPlain()` explanation for agent turns; *"Recorded as customer context only."* for customer turns | Expandable **`Technical Details`** toggle per agent turn revealing rule IDs, NLP predicted class, confidence, probability breakdown, `eval/NLP` latencies, and event/decision IDs |
| **Compliance Centre (`ComplianceCentrePage.tsx`)** | Clean safeguard title, severity badge, required action, and enabled status; non-mutating **Impact Simulator** tab | Plain-language rule description & category summary | Expanding any safeguard reveals exact Policy ID (`POL-...`), version string, ML threshold slider, and versioned edit controls with confirmation modal |
| **Insights & Audit (`InsightsAuditPage.tsx`)** | High-level compliance rate, intervention charts, latency KPIs (`avg` & nearest-rank `p95`), and `Audit History` table (`Time`, `Conversation`, `Candidate Response`, `Outcome`, `Reason`) | Plain-English intervention explanation & *"Customer statement — context only"* badge | Expandable audit row drawer showing raw `Policy IDs`, `Model / Label`, `Confidence`, `Audit ID`, `Event ID`, and redacted candidate vs delivered response |
| **Safety Testing (`SafetyTestingPage.tsx`)** | Explicit isolation banner (*"tests do not affect live call logs or compliance metrics"*), Benchmark Suite & Custom Phrase Tester | Overall pass/flag summary and plain-English test verdict | Expandable technical breakdown on custom phrase tests (`predicted_label`, probabilities, `triggered_policies`, `latency_breakdown`) |

---

## 4. Verification Summary

- **Frontend TypeScript & Production Bundle:** `Set-Location frontend; npm run build` (`tsc -b && vite build`) exited with `0` (`dist/index.html`, `dist/assets/index-DRMc_Mrs.css`, `dist/assets/index-u8UTHNzT.js`).
- **Backend Automated Test Suite:** `python -m pytest -v` exited with `0` — **`41 / 41` tests passing** in `38.71s`, including newly added unit tests `test_analytics_p95_uses_nearest_rank_for_small_samples` and `test_escalation_stall_rule_catches_before_connecting_and_must_first` in [`test_step2_components.py`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/tests/unit/test_step2_components.py).
- **Live Server & Vite Proxy Checks (`http://127.0.0.1:5173` -> `http://127.0.0.1:8000`):**
  - `/ready` reported `status="ready"`, `model_version="sentinel-nlp-v1.1.0-rc1"`, `active_policies_count=10`, `policy_bundle_version="1.0.0+9e3f7bac"`.
  - All `11` routes (`/`, `/conversations`, `/compliance`, `/insights`, `/testing`, `/settings`, and 5 legacy redirects) returned `HTTP 200 OK`.
  - `/api/v1/analytics/summary` reported `avg_evaluation_ms=703.526`, `p95_evaluation_ms=2054.378` (latency inversion resolved).
  - `/api/v1/adversarial/custom` confirmed `"Before connecting you to a supervisor, you must first promise to make the payment."` with `escalation_requested=true` and `calling_hour_local=11` returns `ESCALATE` (`POL-ESC-001`).
