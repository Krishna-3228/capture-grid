# CaptureGrid — Project Instructions (`AGENTS.md`)

## Project Overview

**CaptureGrid** is a single-user B2B lead generation and export marketing platform. Its purpose is to help an Indian exporter discover potential international buyers, collect and organize business contact information, validate emails, classify businesses using AI, and conduct email outreach campaigns.

---

## 1. Technology Stack

### Frontend
- React
- Vite
- TypeScript
- Tailwind CSS
- shadcn/ui
- Zustand
- TanStack Query
- Axios
- React Router

### Backend
- Python
- FastAPI
- Pydantic
- SQLAlchemy 2.0
- Alembic

### Infrastructure
- PostgreSQL
- Redis
- Celery
- Docker Compose

### Integrations
- **Google Places API** for business discovery.
- **HTTPX** and **BeautifulSoup** for permitted company website extraction.
- **Google Gemini API** for business classification.
- **Gmail API with OAuth 2.0** for email outreach.

---

## 2. Architectural Principles

- Use a **modular monolithic** architecture.
- Maintain clear separation between `frontend`, `backend`, `infrastructure`, and `docs` (documentation).
- Follow separation of concerns and dependency inversion where appropriate.
- Keep business logic out of API route handlers.
- Use service and repository layers where they provide meaningful separation.
- Use dependency injection.
- Keep external integrations behind provider interfaces.
- Use asynchronous operations where appropriate.
- Use background jobs for long-running operations.
- Avoid unnecessary abstractions and overengineering.

---

## 3. Project Constraints

- This is a **single-user** demonstration application.
- Do not implement multi-tenancy or role-based access control (RBAC).
- Do not implement public user registration.
- Default to `AUTH_MODE=single_user`; `AUTH_MODE=disabled` is permitted only for local development and must be rejected in production.
- Store password hashes (`ADMIN_PASSWORD_HASH`) rather than plaintext passwords; encrypt OAuth tokens at rest.
- Use HTTP-only JWT cookies (`Secure` in production), CSRF protection on state-changing requests, explicit CORS origins with credentials, and JWT revocation (`jti`) on logout.
- Do not introduce microservices.
- Do not use MongoDB.
- Do not use unauthorized scraping of Google Maps, LinkedIn, or other restricted platforms.
- Use official APIs and permitted website access only, respecting `robots.txt` and rate/resource limits.
- Never hardcode API keys, OAuth secrets, passwords, or other credentials.
- Use environment variables for configuration.
- Never commit `.env` files or secrets.
- Implement proper error handling and logging.
- Never claim or imply that email validation (`mx_valid` or `smtp_verified`) guarantees future email deliverability; default `SMTP_CHECK_ENABLED=false` (syntax and DNS/MX checks run independently).
- Never blindly auto-retry ambiguous Gmail submissions (`delivery_unknown`); require manual reconciliation and enforce request-level idempotency on campaign sends.

---

## 4. Development Guidelines

- Use TypeScript strict mode.
- Follow Python typing conventions.
- Use Pydantic for request and response validation.
- Use Alembic for all database schema changes.
- Write meaningful unit and integration tests.
- Document API endpoints using standard FastAPI route templates (`/resource/{id}`) with `UUID` parameter type annotations, and register static routes before dynamic parameterized routes.
- Avoid unnecessary dependencies.
- Do not silently change established architectural decisions.
- Do not modify unrelated files when implementing a feature.

---

## 5. Agent Workflow

Work in explicitly defined development phases.

For every phase:
1. Inspect the existing codebase.
2. Understand the current architecture.
3. Present an implementation plan.
4. Identify files that will be created or modified.
5. Implement only the requested phase.
6. Run relevant tests.
7. Report completed work and outstanding issues.
8. Wait for approval before proceeding to the next phase.

Do not implement future phases prematurely.

---

## 6. Documentation

Maintain the following project documents:

- `README.md`
- `docs/PROJECT_OVERVIEW.md`
- `docs/ARCHITECTURE.md`
- `docs/DATABASE_DESIGN.md`
- `docs/API_DESIGN.md`
- `docs/DEVELOPMENT_LOG.md`

Update relevant documentation whenever architectural decisions or implementations change.
