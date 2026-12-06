# SENTINEL — Commercial Fintech Design System

## 1. Visual Direction & Brand Identity

- **Product Identity:** **SENTINEL** (*Compliance Operations*) — an independently developed collections compliance and runtime safety platform created for the Yubi challenge.
- **Architectural Mark ([`BrandMark.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/components/BrandMark.tsx)):** Deep navy (`#0F172A`) rounded-square emblem containing an understated shield (`#E2E8F0` stroke) and verification check (`#93C5FD` stroke), paired with `SENTINEL` and `Compliance Operations` in muted slate. No third-party trademarks or loud gradients.
- **Inspiration Principles (RazorpayX, Stripe, Mercury):**
  - Warm off-white workspace canvas for calm daytime operational reading.
  - Crisp hairline borders (`1px solid #E4E2DD`) rather than heavy shadows or oversized radiuses.
  - High-density tabular-numeral alignment across KPI cards, tables, and latency readings.
  - Neutral restraint: color communicates decision state and risk only—never decorative accents.

---

## 2. Color Tokens

| Role | Hex | Usage |
|---|---|---|
| **Workspace Canvas** | `#F9F8F6` | Page background across all routes ([`index.html`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/index.html)) |
| **Card / Panel Surface** | `#FFFFFF` | KPI cards, timelines, registries, tables, sidebar, header |
| **Hairline Border** | `#E4E2DD` / `#EFECE7` | Primary card borders and table row dividers |
| **Primary Ink** | `#0F172A` | Headings, primary metrics, active message copy |
| **Secondary Slate** | `#475569` / `#64748B` | Subheadings, column headers, timestamps, descriptions |
| **Primary Institutional Accent** | `#1E3A8A` (`#172554` hover) | Primary CTA buttons, active sidebar accent (`#EFF4FF` tint / `#C7D7FE` border) |
| **Allowed / Safe / Active** | `#166534` on `#F0FDF4` (`#BBF7D0` border) | `ALLOW` decision badges, Operational status pill |
| **Warned / Caution** | `#92400E` on `#FFFBEB` (`#FDE68A` border) | `WARN` decision badges, Attention needed indicator |
| **Blocked / Critical** | `#991B1B` on `#FEF2F2` (`#FECACA` border) | `BLOCK` decision badges, Critical severity, error banners |
| **Escalated** | `#9A3412` on `#FFF7ED` (`#FED7AA` border) | `ESCALATE` decision badges, Opt-out / Supervisor flags |
| **Human Review** | `#3730A3` on `#EEF2FF` (`#C7D2FE` border) | `HUMAN_REVIEW` badges, authentication/review callouts |

---

## 3. Typography & Numeric Precision

- **UI Sans ([`index.css`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/index.css)):** `'Inter'`, with OpenType tabular/contextual alternates (`cv02`, `cv03`, `cv04`, `cv11`).
- **Technical Monospace:** `'IBM Plex Mono'` for Policy IDs, Conversation IDs, Event IDs, and versions (shown primarily in Level 3 technical disclosures).
- **Tabular Figures:** `.tabular-nums` (`font-variant-numeric: tabular-nums`) on all KPI counters, timestamps, percentages, and latencies (`ms`).
- **Restrained Scale:**
  - Header breadcrumb/title: `15px` semibold (`tracking-tight`)
  - Section headings: `14px` (`text-sm font-semibold`)
  - KPI numerals: `24px` (`text-2xl font-semibold tabular-nums`)
  - Table headers: `11px` uppercase muted slate (`tracking-wider`)
  - Primary body / conversation copy: `13px` (`leading-relaxed`)

---

## 4. Layout & Surface Geometry

- **App Shell ([`AppLayout.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/components/AppLayout.tsx)):** Sticky `224px` (`w-56`) compact sidebar + `56px` (`h-14`) top header bar + `1360px` max-width responsive content area (`px-4 sm:px-6 lg:px-8`).
- **Corner Radiuses:** `rounded-lg` (`8px`) for cards/panels, `rounded-md` (`6px`) for inputs, buttons, and small callouts, `rounded` (`4px`) for status badges.
- **Elevation:** Flat bordered geometry (`border-[#E4E2DD]`), reserving light elevation strictly for floating modals (`ConfirmDialog`) and toast notifications.

---

## 5. Three-Level Progressive Disclosure Standard

Applied uniformly across **Conversations**, **Compliance Centre**, **Audit History**, **Single Statement Check**, **Upload Test File**, and **Settings**:

| Level | Audience | Displayed Content |
|---|---|---|
| **Level 1 — Main Interface** | Operations managers & supervisors | Who spoke (`Customer` vs `Collection Agent`), message content, human decision badge (`Allowed`, `Blocked`, `Warned`, `Escalated`, `Human Review`), plain-English explanation |
| **Level 2 — Decision Details** | Compliance reviewers | Triggered policy category & reason, matched evidence, customer verification state, safe fallback wording, policy update controls |
| **Level 3 — Technical Details** | ML & engineering teams | Classification string (`threats_harassment`, etc.), confidence `%`, class probabilities, active model version, policy IDs (`POL-...`), event/decision IDs, processing time (`ms`) |

---

## 6. Humanized Copy Dictionary ([`StatusBadge.tsx`](file:///c:/Users/kheta/OneDrive/Desktop/YuVoice/frontend/src/components/StatusBadge.tsx))

- `threats_harassment` → **Threatening language**
- `privacy_violation` → **Customer privacy risk**
- `misrepresentation` → **Misleading or false claim**
- `unauthorized_commitment` → **Unauthorized promise**
- `auth_violation` → **Unverified customer disclosure**
- `calling_hours` → **Restricted calling hours**
- `opt_out` → **Do-not-call request**
- `escalation` → **Supervisor transfer required**
- `ALLOW` / `WARN` / `BLOCK` / `ESCALATE` / `HUMAN_REVIEW` → **Allowed** / **Warned** / **Blocked** / **Escalated** / **Human Review**
