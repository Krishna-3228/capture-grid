# CaptureGrid

**CaptureGrid** is a single-user B2B lead generation and export marketing platform built to help an Indian exporter discover international buyers, organize and deduplicate contacts, validate email addresses, classify businesses using AI, and manage outreach campaigns.

> **Current Status:** **Phase 1 Complete** (Foundation, Infrastructure, Single-User Auth, Health Probes, Celery Job Pipeline & Minimal AppShell). Lead discovery, website extraction, email validation, Gemini AI classification, and Gmail outreach modules are planned for Phases 2–6 and are **not yet implemented**.

---

## Features Currently Implemented (Phase 1)

- **Containerized Local Stack:** Docker Compose setup running PostgreSQL 16, Redis 7, a one-shot Alembic `migrate` service, FastAPI API, Celery worker (4 isolated queues), Celery Beat scheduler, and React + Vite frontend on bridge network `capturegrid_net`.
- **Core Backend Foundation:** FastAPI application factory (`create_app`), Pydantic v2 environment validation (rejecting `AUTH_MODE=disabled` in production and wildcard `*` CORS origins), structured JSON/pretty logging with automatic secret redaction, canonical JSON error envelopes (`{ "error": { "code", "message", "details", "request_id" } }`), and async (`asyncpg`) + sync (`psycopg`) SQLAlchemy 2.0 engines.
- **Database Schema & Migrations:** Initial Alembic migration (`0001_phase1_core_tables`) provisioning `app_settings` (singleton row `id = 1` with defaults) and `background_jobs`.
- **Health Checks:**
  - `GET /api/v1/health/live` — Dependency-independent liveness check.
  - `GET /api/v1/health/ready` — Active PostgreSQL (`SELECT 1`) and Redis (`PING`) readiness probe (`503` when degraded).
- **Single-User Authentication & Security:**
  - Cookie-based JWT authentication (`AUTH_MODE=single_user` default) verified against Argon2/bcrypt `ADMIN_PASSWORD_HASH`.
  - Redis-backed JWT `jti` revocation on `POST /api/v1/auth/logout` (fails closed if Redis is unavailable).
  - Double-Submit CSRF protection (`csrf_token` cookie + `X-CSRF-Token` header on `POST`/`PUT`/`PATCH`/`DELETE`).
- **Background Jobs & Celery Infrastructure:**
  - Internal two-phase DB-first dispatch (`BackgroundJobService.create_and_dispatch_job`), PostgreSQL row-level atomic `pending -> running` claiming, terminal-state immutability, cooperative cancellation, `system.health_ping` verification task, and 60s Beat `system.recover_undispatched_jobs` sweep.
  - Session/CSRF-protected `GET /api/v1/jobs`, `GET /api/v1/jobs/{job_id}`, and `POST /api/v1/jobs/{job_id}/cancel` endpoints.
- **Minimal Frontend Shell:** React 18 + TypeScript (strict) + Tailwind CSS v4 + shadcn/ui shell with `/login`, `ProtectedRoute`, `AppShell` sidebar/header, active job count polling, Axios CSRF/error handling, `DashboardPage`, and placeholder routes for upcoming modules.

---

## Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React 18, Vite 6, TypeScript 5 (`strict`), Tailwind CSS v4 (`@tailwindcss/vite`), shadcn/ui, React Router v7, Zustand 5, TanStack Query v5, Axios |
| **Backend** | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (`asyncpg` & `psycopg`), Alembic, `pyjwt`, `pwdlib[argon2,bcrypt]` |
| **Async / Infra** | PostgreSQL 16, Redis 7, Celery 5 + Beat (`celery[redis]`), Docker Compose V2 |
| **Testing / QA** | `pytest`, `pytest-asyncio`, `httpx`, `ruff`, `mypy --strict`, `vitest`, Testing Library |

---

## Architecture Overview

CaptureGrid follows a **modular monolith** architecture:
- **`backend/app/core/`** houses cross-cutting infrastructure (settings, DB engines, Redis clients, logging/redaction, exceptions, password/JWT/CSRF utilities).
- **`backend/app/modules/`** isolates vertical feature modules (`health`, `auth`, `jobs`, `settings` ORM model).
- **`backend/app/workers/`** configures Celery queues (`default`, `discovery`, `enrichment`, `outreach`) and Beat schedules using synchronous SQLAlchemy sessions against the same ORM models.
- **`frontend/src/`** interacts exclusively with `/api/v1` via Axios (`withCredentials: true` + `X-CSRF-Token`), Zustand session state, and TanStack Query.

---

## Repository Structure

```text
capture-grid/
├── AGENTS.md
├── README.md
├── .env.example
├── docker-compose.yml
├── docs/
│   ├── PROJECT_OVERVIEW.md
│   ├── ARCHITECTURE.md
│   ├── DATABASE_DESIGN.md
│   ├── API_DESIGN.md
│   └── DEVELOPMENT_LOG.md
├── infrastructure/
│   ├── backend.Dockerfile
│   └── frontend.Dockerfile
├── backend/
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/versions/
│   ├── app/
│   │   ├── main.py
│   │   ├── core/
│   │   ├── modules/
│   │   └── workers/
│   └── tests/
└── frontend/
    ├── package.json
    ├── tsconfig.json
    ├── vite.config.ts
    ├── components.json
    └── src/
```

---

## Prerequisites

- Docker Engine & Docker Compose V2 (`docker compose version`)
- For local non-container checks: Python 3.12 (`uv` recommended) and Node.js 22+ / npm

---

## Environment & Authentication Setup

1. Copy the example environment file:
   ```bash
   cp .env.example .env
   ```
2. Generate `APP_SECRET_KEY`:
   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
3. Generate `ADMIN_PASSWORD_HASH` (run inside `backend/.venv` or Python with `pwdlib[argon2,bcrypt]`):
   ```bash
   backend/.venv/bin/python -c "from pwdlib import PasswordHash; print(repr(PasswordHash.recommended().hash('your-password')))"
   ```
   **Important:** Wrap Argon2/bcrypt hashes in **single quotes (`'...'`)** in `.env` (for example `ADMIN_PASSWORD_HASH='$argon2id$...'`) so Docker Compose does not interpret `$` segments as environment variables.
4. Production notes: Keep `AUTH_MODE=single_user` (`AUTH_MODE=disabled` is rejected when `APP_ENV=production`) and set `COOKIE_SECURE=true` behind HTTPS.

---

## Running with Docker Compose

Start PostgreSQL, Redis, one-shot migrations, FastAPI, Celery worker/Beat, and Vite frontend:

```bash
docker compose up -d
```

Check container status and logs:

```bash
docker compose ps
docker compose logs -f api worker beat frontend
```

Stop the stack cleanly (keeping database and Redis volumes):

```bash
docker compose down
```

---

## Database Migrations

Migrations run automatically on startup via the one-shot `migrate` service (`alembic upgrade head`). To inspect or run migrations manually:

```bash
docker compose exec api alembic current
docker compose exec api alembic upgrade head
```

---

## Application Access URLs

- **Frontend AppShell / Login:** http://localhost:5173
- **FastAPI Swagger UI (non-production):** http://localhost:8000/docs
- **Health (Liveness):** http://localhost:8000/api/v1/health/live
- **Health (Readiness):** http://localhost:8000/api/v1/health/ready

---

## Testing & Verification Commands

### Backend (`backend/`)
```bash
cd backend
.venv/bin/pytest -v
.venv/bin/ruff check app tests alembic
.venv/bin/mypy app tests
```

### Frontend (`frontend/`)
```bash
cd frontend
npm run typecheck
npm run build
npm test
```

---

## Development Roadmap

- **Phase 0:** Architecture & Specification Design — **Complete (Frozen)**
- **Phase 1:** Foundation, Infrastructure, Core Backend, Database & Frontend Shell — **Complete**
- **Phase 2 (Next):** Lead Management, Deduplication & Business Discovery (Google Places API + CSV Import) — *Planned*
- **Phase 3:** Permitted Website Extraction (`HTTPX` + `BeautifulSoup`) & Email Validation Pipeline — *Planned*
- **Phase 4:** AI Business Classification (Google Gemini API) — *Planned*
- **Phase 5:** Email Templates, Manual Approval Gate, PDF Attachments & Gmail OAuth 2.0 Outreach — *Planned*
- **Phase 6:** Reporting Dashboard, Settings API & Final Hardening — *Planned*
