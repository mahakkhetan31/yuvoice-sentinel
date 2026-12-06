# SENTINEL — Deployment & Operations Guide

## 1. Runtime Prerequisites

- **Python:** `3.11+` (verified locally on Python `3.13.1`; Docker container targets `python:3.11-slim`).
- **Node.js:** `20+` / `22+` for frontend build/dev (`verified on Node v22.13.1, npm 10.9.2`).
- **CPU / RAM:** Multi-core CPU (`12` logical CPUs, `7.69 GB` RAM tested); backend RSS with loaded MiniLM backbone is **~631 – 962 MB**.
- **Model Rollback Choice:**
  - `models_v1_1_rc1/` (`sentinel-nlp-v1.1.0-rc1`) — recommended candidate (clause-scoped safe negation & reported-speech guard).
  - `models/` (`sentinel-nlp-v1.0.0`) — preserved untouched rollback baseline (`492.39 MB`, zero network downloads).
- **Worker Topology (`--workers 1`):** Always run **1 Uvicorn worker per container/instance** so one ML model occupies RAM and in-process `CallLockRegistry` serializes per-call events safely.

---

## 2. Local Development Startup (Frontend + Backend)

**Terminal 1 — Backend API (`http://127.0.0.1:8000`):**
```powershell
pip install -r requirements.txt
$env:SENTINEL_MODELS_DIR = "models_v1_1_rc1"   # Omit or set to "models" for v1.0.0 rollback
python -m uvicorn src.main:app --host 127.0.0.1 --port 8000 --workers 1
```
Verify readiness: `GET http://127.0.0.1:8000/ready` -> `200 OK` (`~5–8s` initial warm-up).

**Terminal 2 — Frontend UI (`http://localhost:5173`):**
```powershell
cd frontend
npm install
npm run dev
```
Production frontend bundle:
```powershell
cd frontend
npm run build   # Outputs static bundle to frontend/dist/
```

---

## 3. Production Security Configuration (`.env.example`)

When `SENTINEL_ENV=production`, `Settings` enforces fail-closed startup checks:
- `SENTINEL_API_KEY`: Mandatory (`>= 16` chars, non-placeholder); protects all `/api/v1/*` operational, gateway, policy, audit, adversarial, and retention routes (`X-API-Key`).
- `SENTINEL_CORS_ORIGINS`: Explicit origin list required (wildcard `*` rejected).
- `SENTINEL_REDACT_PII`: Defaults to `true` (redacts cards, Aadhaar, PAN, phones, emails, CVV/PIN/OTP/passwords + metadata before persistence).
- Retention defaults: `SENTINEL_CONVERSATION_RETENTION_DAYS=90`, `SENTINEL_AUDIT_RETENTION_DAYS=365`.

---

## 4. Docker & Compose Artifacts

Files provided:
- [`Dockerfile`](Dockerfile) — `python:3.11-slim`, non-root `sentinel` user, pinned [`requirements.txt`](requirements.txt), copies `src/`, `policies/`, `models/`, `models_v1_1_rc1/`, and `data/adversarial/`, `/ready` `HEALTHCHECK`, `--workers 1`.
- [`.dockerignore`](.dockerignore) — excludes caches, raw/processed training JSONL, `.env`, and `.db` files.
- [`docker-compose.yml`](docker-compose.yml) — persistent volume `sentinel_data:/app/data`, read-only policy & model mounts, defaults `SENTINEL_MODELS_DIR=${SENTINEL_MODELS_DIR:-/app/models_v1_1_rc1}`, requires `SENTINEL_API_KEY` from `.env`/shell.

Run on a Docker-enabled host:
```bash
cp .env.example .env
# Set SENTINEL_ENV=production, SENTINEL_API_KEY, and explicit SENTINEL_CORS_ORIGINS in .env
docker compose up --build -d
curl -f http://127.0.0.1:8000/ready
```

> **Host Verification Note:** Docker CLI / Docker Desktop is not installed on this Windows development host (`docker` command not found), so `docker build` and container execution were **not** executed locally. Container readiness is verified via artifact inspection paired with live subprocess `uvicorn` startup verification (`scripts/verify_clean_startup.py`).

---

## 5. Data Retention Operations

```bash
curl -X POST http://127.0.0.1:8000/api/v1/admin/retention/run \
  -H "X-API-Key: $SENTINEL_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"dry_run": false, "triggered_by": "ops-cron"}'
```
Purges expired `conversation_events` and `session_states`, anonymizes stale `calls.customer_id_hash`, and preserves 100% of immutable `audit_logs`.
