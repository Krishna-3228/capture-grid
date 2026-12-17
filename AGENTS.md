# CaptureGrid — Project Instructions (`AGENTS.md`)

## Project Overview

**CaptureGrid** is a single-user B2B lead generation and export marketing platform. Its purpose is to help an Indian exporter discover potential international buyers, collect and organize business contact information, validate emails, classify businesses using AI, and conduct email outreach campaigns.

- **Current Status:** **Phase 1 Complete** (Foundation, Auth, Health, Celery Jobs & AppShell). **Phase 2 (Leads Management & Business Discovery)** is next.

---

## 1. Technology Stack

### Frontend (`frontend/`)
- React 18
- Vite 6
- TypeScript 5 (`strict: true`)
- Tailwind CSS v4 (`@tailwindcss/vite`, CSS-first config in `src/index.css`; do not introduce `tailwind.config.*` or `postcss.config.js`)
- shadcn/ui primitives (New York style, `components.json`)
- Zustand 5
- TanStack Query v5
- Axios
- React Router v7

### Backend (`backend/`)
- Python 3.12
- FastAPI (`uvicorn app.main:create_app --factory`)
- Pydantic v2 & `pydantic-settings`
- SQLAlchemy 2.0 (async `asyncpg` for FastAPI, sync `psycopg` for Celery/Alembic)
- Alembic

### Infrastructure (`infrastructure/`, `docker-compose.yml`)
- PostgreSQL 16 (`postgres:16-alpine`)
- Redis 7 (`redis:7-alpine`)
- Celery 5 + Beat (`celery[redis]`)
- Docker Compose V2 (normal bridge network `capturegrid_net` + one-shot `migrate` service)

### Planned External Integrations (Phases 2–5)
- **Google Places API** for business discovery.
- **HTTPX** and **BeautifulSoup** for permitted company website extraction.
- **Google Gemini API** for business classification.
- **Gmail API with OAuth 2.0** for email outreach.

---

## 2. Repository & Module Layout

```text
capture-grid/
├── AGENTS.md
├── README.md
├── .env.example
├── docker-compose.yml
├── infrastructure/
│   ├── backend.Dockerfile
│   └── frontend.Dockerfile
├── backend/
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/versions/            # 0001_phase1_core_tables.py
│   ├── app/
│   │   ├── main.py                  # create_app() factory, lifespan, CORS, X-Request-ID
│   │   ├── core/                    # config, database, exceptions, logging, redis, security
│   │   ├── modules/                 # vertical modules: health, auth, jobs, settings (models only)
│   │   └── workers/                 # celery_app.py + tasks/system.py
│   └── tests/                       # unit/ and integration/
├── frontend/
│   ├── vite.config.ts
│   ├── tsconfig.json
│   └── src/                         # components, hooks, layouts, lib, pages, stores, types, tests
└── docs/                            # PROJECT_OVERVIEW, ARCHITECTURE, DATABASE_DESIGN, API_DESIGN, DEVELOPMENT_LOG
```

---

## 3. Architectural Principles

- Use a **modular monolithic** architecture with clear separation between `frontend`, `backend`, `infrastructure`, and `docs`.
- Follow separation of concerns and dependency inversion (`Router -> Service -> Repository` + `Protocol`-based providers).
- Keep business logic out of API route handlers and Celery task wrappers.
- Use FastAPI `Depends()` for async services and explicit `sync_session_scope` / `SyncJobRepository` in Celery tasks.
- Use background jobs (`BackgroundJob` + two-phase DB-first dispatch + atomic SQL claiming `pending -> running`) for long-running operations.
- Avoid unnecessary abstractions and overengineering.

---

## 4. Project Constraints & Security Rules

- **Single-user only:** Do not implement multi-tenancy, RBAC, or public user registration.
- **Auth modes:** Default to `AUTH_MODE=single_user`; `AUTH_MODE=disabled` is permitted only for local development and rejected when `APP_ENV=production`.
- **Passwords & tokens:** Store `ADMIN_PASSWORD_HASH` (Argon2/bcrypt via `pwdlib`), wrap hashes in single quotes in `.env` for Docker Compose compatibility, and encrypt OAuth tokens at rest (`TOKEN_ENCRYPTION_KEY`) when added in Phase 4/5.
- **Cookies, CSRF & CORS:** Issue `HttpOnly` JWT cookies (`SameSite=Lax`, `Secure` configurable via `COOKIE_SECURE=true` in production), enforce Redis-backed `jti` revocation (`revoked_jti:{jti}`) failing closed on Redis error, enforce Double-Submit CSRF (`csrf_token` cookie + `X-CSRF-Token` header on `POST`/`PUT`/`PATCH`/`DELETE`), and require explicit `CORS_ORIGINS` (no `*` with credentials).
- **Platform boundaries:** Do not introduce microservices or MongoDB. Do not perform unauthorized scraping of Google Maps, LinkedIn, or restricted sites; respect `robots.txt` and rate/resource limits.
- **Secrets:** Never hardcode API keys, OAuth secrets, passwords, or tokens, and never commit `.env`.
- **Email validation & send safety:** Never claim or imply that `mx_valid` or `smtp_verified` guarantees future deliverability (`SMTP_CHECK_ENABLED=false` default). Never auto-retry ambiguous Gmail `delivery_unknown` submissions; require manual reconciliation and PostgreSQL-backed `Idempotency-Key` protection on campaign sends.

---

## 5. Development & Verification Commands

### Running Locally via Docker Compose
```bash
docker compose up -d                 # Start postgres, redis, migrate, api (:8000), worker, beat, frontend (:5173)
docker compose ps                    # Check service health (migrate exits 0)
docker compose logs -f api worker beat
docker compose down                  # Stop stack cleanly (preserve DB/Redis volumes)
```

### Database Migrations (Alembic)
```bash
docker compose exec api alembic current
docker compose exec api alembic upgrade head
# Author new migrations for every schema change inside backend/alembic/versions/
```

### Backend Checks (`backend/.venv` — Python 3.12)
```bash
cd backend
.venv/bin/pytest -v
.venv/bin/ruff check app tests alembic
.venv/bin/mypy app tests
```

### Frontend Checks (`frontend/`)
```bash
cd frontend
npm run typecheck    # tsc --noEmit && tsc -p tsconfig.node.json --noEmit
npm run build        # strict typecheck + vite build
npm test             # vitest run
```

---

## 6. Development Guidelines & Agent Workflow

- Use TypeScript strict mode (`noUnusedLocals`, `noUnusedParameters`, strict types).
- Use `mypy --strict` and Ruff on Python code; Pydantic v2 for API schemas; Alembic for all schema changes.
- Register static FastAPI routes before dynamic parameterized routes (`/resource/{id}` with `UUID` parameter annotations).
- Never delete volumes containing user data to simulate fresh installs unless explicitly authorized.
- Work strictly in approved, incremental phases and units (`inspect → implement → test → self-review → report → wait for approval → commit`):
  1. Read `AGENTS.md` and `docs/DEVELOPMENT_LOG.md` (including the current Phase handoff section) before starting a new phase.
  2. Present an implementation plan identifying files to create/modify before coding.
  3. Implement only the requested phase/unit; never implement future phases prematurely.
  4. Run tests and linters after edits and report exact observed outcomes without committing automatically unless approved.

---

## 7. Documentation

Maintain these documents whenever architecture or implementations change:
- `README.md`
- `docs/PROJECT_OVERVIEW.md`
- `docs/ARCHITECTURE.md`
- `docs/DATABASE_DESIGN.md`
- `docs/API_DESIGN.md`
- `docs/DEVELOPMENT_LOG.md`
