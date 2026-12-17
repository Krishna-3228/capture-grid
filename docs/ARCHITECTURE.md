# CaptureGrid — System Architecture

> **Document Status:** Phase 0 Specification (Frozen) | **Phase 1 Implementation Status:** **Complete**  
> **Scope:** Modular monolithic design, backend & frontend architecture, external provider abstractions, background processing (Celery + Redis), authentication, Gmail OAuth lifecycle, error handling, and configuration management.

---

## 1. High-Level System Architecture

CaptureGrid uses a **modular monolithic architecture** organized into four top-level directories:
- `frontend/` — React + TypeScript SPA
- `backend/` — FastAPI modular monolith + Celery worker/beat entrypoints
- `infrastructure/` — Container definitions (`backend.Dockerfile`, `frontend.Dockerfile`) orchestrated by root `docker-compose.yml` (`postgres`, `redis`, one-shot `migrate`, `api`, `worker`, `beat`, `frontend` on user-defined bridge network `capturegrid_net`)
- `docs/` — Architecture, database, API, and development log documentation

```mermaid
flowchart TB
    subgraph Client["Frontend (React + Vite + TS)"]
        UI["Pages & shadcn/ui Components"]
        State["Zustand (UI/Session State) + TanStack Query (Server State)"]
        HTTP["Axios API Client"]
        UI --> State --> HTTP
    end

    subgraph Backend["Backend (FastAPI Modular Monolith)"]
        API["FastAPI Routers (/api/v1/*)"]
        Services["Domain Services"]
        Repos["SQLAlchemy 2.0 Repositories"]
        Providers["Provider Interfaces (Protocols)"]
        API --> Services
        Services --> Repos
        Services --> Providers
    end

    subgraph Workers["Background Processing"]
        Redis[("Redis<br/>(Broker & Result Backend)")]
        CeleryW["Celery Workers<br/>(discovery, enrichment, outreach)"]
        CeleryB["Celery Beat<br/>(Periodic Reply/Bounce Sync)"]
        Redis --> CeleryW
        CeleryB --> Redis
        CeleryW --> Services
    end

    subgraph Storage["Persistence"]
        PG[("PostgreSQL 16")]
        Files["Local Volume / Attachments<br/>(PDFs, CSV uploads)"]
    end

    subgraph External["External Services"]
        Places["Google Places API"]
        Web["Public Company Websites<br/>(HTTPX + BeautifulSoup)"]
        Gemini["Google Gemini API"]
        Gmail["Gmail API (OAuth 2.0)"]
    end

    HTTP -->|"REST JSON + Cookies"| API
    Services -->|"Enqueue Tasks"| Redis
    Repos --> PG
    Services --> Files
    Providers --> Places
    Providers --> Web
    Providers --> Gemini
    Providers --> Gmail
```

---

## 2. Backend Architecture

### 2.1 Modular Monolith Layout

Inside `backend/app/`, code is partitioned by technical core and vertical domain modules:

```text
backend/
├── alembic/
│   ├── versions/
│   └── env.py
├── app/
│   ├── main.py                  # FastAPI app factory (create_app), lifespan, CORS, X-Request-ID, handlers
│   ├── core/
│   │   ├── config.py            # Pydantic BaseSettings + startup AUTH_MODE/CORS validation
│   │   ├── logging.py           # Structured JSON/pretty logging + request_id/task_id + redaction
│   │   ├── redis.py             # Async & sync Redis client lifecycle helpers
│   │   ├── security.py          # Password verify (pwdlib Argon2/bcrypt), JWT (jti/exp), CSRF helpers
│   │   ├── exceptions.py        # Domain exception hierarchy -> canonical JSON error envelopes
│   │   └── database.py          # SQLAlchemy 2.0 async (FastAPI) & sync (Celery) engines
│   ├── providers/               # (Phases 2–5) External integration interfaces & concrete adapters
│   │   ├── interfaces.py        # Protocol definitions
│   │   ├── google_places.py
│   │   ├── website_extractor.py
│   │   ├── email_verifier.py
│   │   ├── gemini_classifier.py
│   │   └── gmail_client.py
│   ├── modules/
│   │   ├── health/              # [Phase 1] GET /api/v1/health/live & /ready
│   │   ├── auth/                # [Phase 1] Single-user login/logout/me, CSRF & JWT jti revocation
│   │   ├── jobs/                # [Phase 1] BackgroundJob two-phase dispatch, atomic claim & /jobs API
│   │   ├── settings/            # [Phase 1 ORM model; Phase 6 REST API] Single-user AppSetting
│   │   ├── discovery/           # [Phase 2] Google Places search, CSV import, DiscoveryJob
│   │   ├── leads/               # [Phase 2] Companies, Contacts, Sources, Deduplication, Suppressions
│   │   ├── enrichment/          # [Phase 3] Website extraction orchestration
│   │   ├── validation/          # [Phase 3] Email verification orchestration & history
│   │   ├── classification/      # [Phase 4] Gemini classification & evidence management
│   │   ├── templates/           # [Phase 5] Email templates & placeholder rendering
│   │   ├── campaigns/           # [Phase 5] Campaigns, PDF attachments, review gate, EmailLog
│   │   ├── integrations/        # [Phase 5] Gmail OAuth lifecycle & sync triggers
│   │   └── reporting/           # [Phase 6] Aggregated dashboard & funnel metrics
│   └── workers/
│       ├── celery_app.py        # Celery app, 4 queues, Beat 60s recovery schedule, signal hooks
│       └── tasks/               # Thin Celery task wrappers (Phase 1: system.py)
└── tests/
    ├── unit/
    └── integration/
```

### 2.2 Layer Responsibilities & Dependency Boundaries

1. **Router Layer (`router.py`)**
   - Handles HTTP routing, request parsing via Pydantic v2 schemas, authentication dependency, and response serialization.
   - Contains **zero business logic** and no direct SQLAlchemy queries.
2. **Service Layer (`service.py`)**
   - Owns business rules, cross-repository orchestration, transaction boundaries (`commit`/`rollback`), duplicate matching, and background job enqueuing.
   - Receives repository and provider abstractions via FastAPI `Depends()` or explicit factory wiring for Celery tasks.
3. **Repository Layer (`repository.py`)**
   - Encapsulates SQLAlchemy 2.0 `select()` / `insert()` / `update()` statements, pagination, and dynamic filtering.
   - Returns ORM entities or typed DTOs; does not invoke external APIs.
4. **Provider Layer (`providers/`)**
   - Wraps all third-party HTTP/SDK/network calls behind Python `typing.Protocol` interfaces so services depend on abstractions rather than vendor SDKs, enabling deterministic unit/integration testing with fakes.

### 2.3 SQLAlchemy 2.0 Async vs. Sync Strategy

- **FastAPI Request Lifecycle:** Uses `AsyncSession` (`postgresql+asyncpg://` or `postgresql+psycopg://`) for non-blocking I/O on REST queries.
- **Celery Worker Tasks:** Celery prefork/solo workers run synchronously per task execution. Rather than spinning up nested asyncio event loops inside Celery tasks, workers use a dedicated synchronous SQLAlchemy `Session` (`postgresql+psycopg://`) sharing the exact same declarative ORM models.
- **Shared Logic:** Pure domain logic (placeholder rendering, normalization, deduplication scoring, schema validation) lives in stateless functions shared by both async FastAPI services and sync Celery task handlers.

---

## 3. External Provider Abstractions

Each external dependency implements a `Protocol` defined in `app/providers/interfaces.py`:

| Interface | Concrete Implementation | Key Methods | Failure & Rate-Limit Strategy |
| :--- | :--- | :--- | :--- |
| `PlacesProvider` | `GooglePlacesProvider` | `search_businesses(query, country, region, city, page_token)`<br/>`get_place_details(place_id)` | Retries on `429`/`5xx` with exponential backoff; strict `FieldMask` selection to minimize API cost; caps max pages per job. |
| `WebsiteExtractor` | `HttpxSoupExtractor` | `extract_company_info(url)` | Checks `/robots.txt` via `urllib.robotparser` and skips disallowed paths; enforces `10s` request timeout, `2 MB` max response size, `1.5s` per-domain rate-limit delay, and bounded crawl of max `5` pages/company (`/`, `/contact`, `/contact-us`, `/about`, `/about-us`). |
| `EmailVerifier` | `DnsSmtpEmailVerifier` | `verify(email, check_smtp=False)` | Runs independent RFC syntax check + DNS MX/A lookup (`dnspython`, 5s timeout), plus optional SMTP `RCPT TO` probe (`SMTP_CHECK_ENABLED=false` by default). Produces detailed status (`invalid_syntax`, `invalid_domain`, `no_mx`, `mx_valid`, `smtp_verified`, `smtp_inconclusive`) mapped to normalized UI status (`invalid`, `valid`, `inconclusive`); SMTP results are never presented as definitive proof of mailbox existence or future deliverability. |
| `AIClassifier` | `GeminiClassifierProvider` | `classify_business(payload)` | Sends structured prompt with truncated website text + metadata; enforces JSON schema output; validates response with Pydantic; retries transient `429`/`503` errors. |
| `EmailSenderProvider` | `GmailApiProvider` | `get_auth_url(state)`<br/>`exchange_code(code)`<br/>`refresh_credentials(token)`<br/>`send_email(msg)`<br/>`poll_thread_updates(since)` | Automatic OAuth access token refresh; handles `401` refresh failure by marking connection `reauth_required`; respects per-minute and daily send quotas. |

---

## 4. Background Job Architecture (Celery + Redis)

### 4.1 Synchronous vs. Asynchronous Split

| Operation | Execution Mode | Rationale |
| :--- | :--- | :--- |
| Lead CRUD, filtering, status updates, manual review approval, template CRUD, dashboard queries | **Synchronous (FastAPI)** | Sub-second database queries; immediate UI feedback required. |
| Single-email syntax + quick DNS validation (optional UI test) | **Synchronous or Async** | Syntax/DNS takes `<1s`, while SMTP probes or batch validation can take minutes. Batch always runs async. |
| Google Places discovery | **Asynchronous (Celery)** | Multi-page API calls + Place Details fan-out + deduplication can take 10s–120s. |
| CSV import parsing | **Asynchronous (Celery)** | Validates `.csv` file type, max upload size (`5 MB` default), max row cap (`5,000`), and UTF-8 / fallback (`cp1252`, `latin-1`) decoding; records row-level validation errors in job details without failing valid rows. |
| Company website extraction | **Asynchronous (Celery)** | Polite crawling across multiple URLs/domains with timeouts takes seconds per company. |
| Batch email validation | **Asynchronous (Celery)** | DNS/SMTP checks across many contacts require rate-limited background execution. |
| AI classification (single batch or bulk) | **Asynchronous (Celery)** | Gemini API latency and RPM limits require queued execution and retry handling. |
| Campaign email sending | **Asynchronous (Celery)** | Throttled sending (e.g., 1 email every 5–15 seconds) prevents Gmail rate-limit errors and allows pause/cancel. |
| Gmail reply & bounce polling | **Periodic (Celery Beat)** | Polls Gmail threads/inbox every 15 minutes when Gmail read scope is connected. |

### 4.2 Queues & Worker Topology

- **Broker & Result Backend:** Redis (`redis://redis:6379/0` broker, `/1` result backend).
- **Dedicated Queues:**
  - `discovery` — Google Places searches and CSV ingestion.
  - `enrichment` — Website extraction, email validation, Gemini classification.
  - `outreach` — Campaign email dispatch and Gmail reply/bounce polling.
  - `default` — General maintenance tasks (including periodic 60s recovery sweep for undispatched `pending` jobs where `dispatched_at IS NULL`).

### 4.3 Job Lifecycle & Progress Tracking

Every asynchronous batch operation creates a `BackgroundJob` (or `DiscoveryJob` linked 1:1 to `BackgroundJob`) record in PostgreSQL before enqueuing the Celery task, ensuring job state survives Redis restarts. The job lifecycle uses five canonical states (`pending`, `running`, `completed`, `failed`, `cancelled`):

```mermaid
stateDiagram-v2
    [*] --> pending : "Job created in DB & queued"
    pending --> running : "Worker picks up task"
    pending --> cancelled : "User cancels before start"
    running --> running : "Update processed/succeeded/failed counts"
    running --> completed : "Batch finished (failed_items >= 0)"
    running --> failed : "Fatal error / retries exhausted"
    running --> cancelled : "Worker honors cancel_requested flag"
```

- **Terminal-State Behavior:** `completed`, `failed`, and `cancelled` are immutable terminal states (`completed_at` is set, no further transitions or progress mutations occur, and cancel requests return `409 Conflict`).
- **Progress & Failure Tracking:** Workers commit `processed_items`, `succeeded_items`, `failed_items`, `current_stage`, and bounded per-item error entries (`error_details` JSONB) in small increments (every 1–5 items). If a batch finishes with isolated per-item failures, it still transitions to `completed` with `failed_items > 0` and `error_summary` populated; if a systemic/unrecoverable error prevents execution, it transitions to `failed`.
- **Retry Behavior:** Celery tasks retry transient external failures (network timeouts, HTTP `429`/`5xx`) with exponential backoff and jitter (`max_retries=3`), keeping `status='running'` and incrementing `retry_count` until recovery or transition to `failed`.
- **Cooperative Cancellation:** `POST /api/v1/jobs/{job_id}/cancel` sets `cancel_requested = true` (or marks `cancelled` immediately if still `pending`). Running workers check `cancel_requested` between items, commit processed items, and exit cleanly with `status='cancelled'`.

### 4.4 Campaign Sending Safety, Delivery Ambiguity & Idempotency

> **Exactly-Once Delivery Limitation:** CaptureGrid cannot guarantee exactly-once email delivery across its PostgreSQL database and the external Gmail API. The system prioritizes avoiding accidental duplicate sends; ambiguous delivery outcomes are held for manual reconciliation rather than automatically retried.

Outbound email dispatch enforces strict safety guards across the HTTP boundary and `outreach` Celery worker:

1. **Request-Level Send Idempotency & Crash Recovery (`Idempotency-Key`):** `POST /api/v1/campaigns/{campaign_id}/send` requires a client-supplied `Idempotency-Key` header persisted in PostgreSQL (`idempotency_keys` table, unique on `(operation, idempotency_key)`):
   - **Pre-Dispatch Atomic Persistence (Transaction 1):** After verifying preconditions (Gmail connected, daily limit not reached, >=1 eligible recipient), the API inserts `idempotency_keys` (`status='in_progress'`), transitions eligible recipients to `send_status='queued'` (`retry_eligible=false`), sets `campaigns.status='sending'`, creates `BackgroundJob` (`status='pending'`, pre-assigned `celery_task_id=uuid4()`, `dispatched_at=NULL`), links `idempotency_keys.background_job_id = job.id`, and commits before touching Redis/Celery. If preconditions fail (`400`/`409`), Transaction 1 rolls back cleanly with no wedged `in_progress` row.
   - **Broker Dispatch & Finalization (Step 2 + Transaction 2):** API calls `celery_app.send_task(..., task_id=job.celery_task_id)`. On success, Transaction 2 sets `BackgroundJob.dispatched_at = now()` and updates `IdempotencyKey` (`status='completed'`, `response_status_code=202`, `response_body`), returning `202 Accepted`.
   - **Repeated Identical Request (`completed`):** Returns the cached `202` response and existing `job_id` without creating another job (survives API/worker restarts).
   - **Mismatched Payload / Campaign:** Reusing the same key with a different `campaign_id` or `request_hash` is rejected with `409 Conflict` (`IDEMPOTENCY_KEY_CONFLICT`).
   - **Concurrent Requests & Crash Recovery (`in_progress`):**
     - Within the `IDEMPOTENCY_DISPATCH_LEASE_SECONDS` (`30s`) window, a concurrent duplicate receives `409 Conflict` (`IDEMPOTENCY_REQUEST_IN_PROGRESS`, `Retry-After: 5`).
     - **Case A (API crashed before Celery received the task):** Once `30s` has elapsed (`BackgroundJob.status == 'pending'` and `dispatched_at IS NULL`), either a repeated HTTP request with the same `Idempotency-Key` (under `SELECT ... FOR UPDATE`) or Celery Beat's periodic 60s recovery sweep re-dispatches `send_task(..., task_id=job.celery_task_id)`, sets `dispatched_at = now()`, and finalizes `IdempotencyKey.status = 'completed'`, returning the existing `202` result.
     - **Case B (Celery received the task, API crashed before Transaction 2):** When the worker starts, its atomic job claim updates `BackgroundJob` (`pending` -> `running`), sets `dispatched_at = coalesce(dispatched_at, now())`, and finalizes any linked `in_progress` `idempotency_keys` row to `completed`. If a client retries before Beat or worker pickup finishes and sees `BackgroundJob.status != 'pending'`, the API immediately finalizes `IdempotencyKey` to `completed` and returns the existing `202` result without re-dispatching.
2. **Mandatory Approval & Recipient Send Eligibility:** `POST /api/v1/campaigns/{campaign_id}/send` queues recipients where `review_status='approved'` AND (`send_status IN ('pending', 'queued')` OR (`send_status='failed'` AND `retry_eligible=true`)). Recipients in `pending_review`, `excluded`, `sent`, `bounced`, `replied`, `skipped`, `sending`, `delivery_unknown`, or exhausted `failed` (`retry_eligible=false`) are never queued.
3. **Worker Job Claim, Concurrency Guard & Ambiguous Delivery (`delivery_unknown`):**
   - **Duplicate Celery Message Guard:** At task start, the worker locks `background_jobs` (`SELECT ... FOR UPDATE`). If `job.status` is already `running` or terminal (`completed`, `failed`, `cancelled`), or if another `campaign_send` job is already `running` for the same `campaign_id`, the duplicate task exits immediately without executing.
   - **Per-Recipient Dispatch:** Before calling `GmailApiProvider.send_email()`, the worker locks the recipient (`SELECT ... FOR UPDATE`, transitioning `queued` -> `sending` and incrementing `attempt_count`), verifies no `EmailLog(event_type='sent')` exists for that `campaign_recipient_id`, attaches a deterministic correlation header (`X-CaptureGrid-Recipient-ID`) / `outbound_rfc_message_id`, and records `send_attempt` in `email_logs`:
     - **Confirmed Delivery:** Gmail returns `200` with `message_id`/`thread_id` -> transition to `sent` (`retry_eligible=false`), record `EmailLog(event_type='sent')`.
     - **Definitive Pre-Acceptance Failure:** Validation error or explicit Gmail rejection before acceptance (e.g., invalid recipient `400`, pre-request connection error) -> transition to `failed`, record `EmailLog(event_type='send_failed')`. If the error is transient AND `attempt_count < max_attempts`, set `retry_eligible=true` (retried cleanly up to `max_attempts`); if permanent or `attempt_count >= max_attempts` (retry policy exhausted), set `retry_eligible=false`.
     - **Ambiguous Delivery (`delivery_unknown`):** Request was transmitted to Gmail, but the response is lost (network/read timeout or dropped socket) so Gmail's acceptance cannot be verified -> transition to `delivery_unknown` (`retry_eligible=false`), record `EmailLog(event_type='delivery_unknown')` with submission metadata and error detail, **never auto-retry**, and require manual reconciliation.
4. **Manual Reconciliation of `delivery_unknown`:** Operators inspect the recipient, `email_logs`, and optional Gmail Sent/Threads lookup by recipient/subject/correlation metadata (noting Gmail history checks cannot always conclusively establish delivery). Reconciliation (`POST /api/v1/campaigns/{campaign_id}/recipients/{recipient_id}/reconcile`) either:
   - Confirms delivery (`confirm_sent`) -> marks `sent` (`retry_eligible=false`) and appends `EmailLog(event_type='reconciled_sent')`, or
   - Explicitly clears for another attempt (`allow_retry`) -> marks `send_status='failed'`, sets `retry_eligible=true`, bumps `max_attempts = attempt_count + 1` if `attempt_count >= max_attempts` (preserving historical `attempt_count`), and appends `EmailLog(event_type='reconciled_not_sent')` so the recipient is eligible for the next `POST /send`.
5. **Immediate Pre-Send Suppression Check:** Right before rendering/sending each message, the worker queries `email_suppressions` for `lower(recipient_email)`. If suppressed, the worker skips the Gmail API call, marks `send_status='skipped'` (`retry_eligible=false`), records `suppressed_skipped` in `email_logs`, and continues.
6. **Daily Send Limits & Configurable Delays:** Before each email, the worker checks `AppSetting.daily_send_limit` (default `100`) against trailing 24-hour `sent` logs and pauses the campaign if reached; between sends, it enforces `AppSetting.send_delay_seconds` (default `10s`).
7. **Gmail OAuth Expiry / Refresh Failure Handling:** If access token refresh fails (`invalid_grant`, revoked consent, or 7-day OAuth Testing expiry), the worker marks `oauth_connections.status='reauth_required'`, transitions the campaign to `paused`, records the error, and halts remaining queued sends.
8. **Campaign Pause & Resume Behavior:** `POST /api/v1/campaigns/{campaign_id}/pause` sets `campaigns.status='paused'` and sets `cancel_requested=true` on the active send job. The worker checks campaign status before each recipient and halts cleanly while preserving `sent`, `failed`, and `delivery_unknown` records. Resuming (`POST /api/v1/campaigns/{campaign_id}/send` with a new `Idempotency-Key`) re-queues `approved` recipients in `pending`, `queued`, or `failed` with `retry_eligible=true` (never re-sending `sent`, `bounced`, `replied`, `skipped`, `delivery_unknown`, or exhausted `failed` recipients).

---

## 5. Authentication & Gmail OAuth 2.0 Lifecycle

### 5.1 Single-User Application Authentication & Security Controls

- **Requirement:** Single-user demonstration app; no multi-tenancy, RBAC, or public registration.
- **Authentication Mode Rules:**
  - `AUTH_MODE=single_user` is the **default**.
  - `AUTH_MODE=disabled` is permitted **only** when `APP_ENV` is local/development (`local` or `development`). Application startup validation **must reject** `AUTH_MODE=disabled` when `APP_ENV=production`.
- **Session, Cookie & Password Security:**
  - Operator credentials are configured via `ADMIN_USERNAME` and `ADMIN_PASSWORD_HASH` (Argon2/bcrypt hash; plaintext passwords are never stored).
  - Login issues a signed JWT (default TTL `JWT_EXPIRE_MINUTES=480`) stored in an `HttpOnly`, `SameSite=Lax` cookie (`Secure=True` in production, configurable via `COOKIE_SECURE`).
- **Stateless JWT Logout Invalidation:**
  - Because clearing a cookie alone does not invalidate an intercepted stateless JWT, each issued JWT includes a unique `jti` (JWT ID) claim.
  - `POST /api/v1/auth/logout` extracts `jti` and stores `revoked_jti:{jti}` in Redis with a TTL equal to the token's remaining lifetime (`exp - now`), and clears the auth cookie.
  - Every authenticated request checks Redis for `revoked_jti:{jti}` and rejects revoked tokens with `401 Unauthorized`.
- **CSRF & CORS Protection:**
  - State-changing requests (`POST`, `PUT`, `PATCH`, `DELETE`) when `AUTH_MODE=single_user` are protected via the **Double-Submit Cookie** pattern: login/session issues a readable `csrf_token` cookie (`SameSite=Lax`, `Secure` in prod), and the frontend sends a matching `X-CSRF-Token` header on unsafe methods (exempting `POST /api/v1/auth/login`).
  - CORS middleware requires explicit `CORS_ORIGINS` (e.g., `http://localhost:5173`) with `allow_credentials=True`; wildcard `*` origins are forbidden.

### 5.2 Gmail OAuth 2.0 Lifecycle

```mermaid
sequenceDiagram
    actor User
    participant FE as "Frontend (Integrations Page)"
    participant API as "FastAPI Backend"
    participant Google as "Google OAuth & Gmail API"
    participant DB as "PostgreSQL (OAuthConnection)"

    User->>FE: Click "Connect Gmail"
    FE->>API: GET /api/v1/integrations/gmail/connect
    API->>API: Generate signed CSRF state (stored in Redis TTL 10m)
    API-->>FE: Return Google Authorization URL
    FE->>Google: Redirect user to Google Consent Screen
    User->>Google: Grant scopes (gmail.send, openid/email, optional gmail.readonly)
    Google-->>API: GET /api/v1/integrations/gmail/callback?code=...&state=...
    API->>API: Validate CSRF state from Redis
    API->>Google: Exchange authorization code for access + refresh tokens
    Google-->>API: Return tokens + connected email address
    API->>API: Encrypt tokens with Fernet (TOKEN_ENCRYPTION_KEY)
    API->>DB: Upsert OAuthConnection (status='connected')
    API-->>FE: Redirect to /integrations?status=connected

    Note over API,Google: During Campaign Send or Sync
    API->>DB: Load & decrypt tokens
    alt Access token expired
        API->>Google: Refresh access token using refresh_token
        alt Refresh succeeds
            API->>DB: Store new encrypted access_token & expires_at
        else Refresh revoked / expired (e.g. 7-day Testing app limit)
            API->>DB: Mark OAuthConnection status='reauth_required'
        end
    end
```

---

## 6. Health Checks, Error Handling & Logging

### 6.1 Liveness vs. Readiness Health Checks

- **Liveness (`GET /api/v1/health/live`):** Confirms only that the FastAPI process is running and serving HTTP requests (`200 OK`). Performs **no** PostgreSQL or Redis queries so transient dependency outages do not trigger unnecessary container restarts.
- **Readiness (`GET /api/v1/health/ready`):** Actively verifies PostgreSQL (`SELECT 1`) and Redis (`PING`) connectivity. Returns `200 OK` when all required dependencies are healthy, or `503 Service Unavailable` with per-dependency status when any dependency is unreachable.

### 6.2 Standardized Error Envelope

All non-2xx responses from FastAPI use a consistent JSON format:

```json
{
  "error": {
    "code": "CAMPAIGN_NOT_APPROVED",
    "message": "Campaign recipients must be manually reviewed and approved before sending.",
    "details": {
      "campaign_id": "8f1c...",
      "pending_review_count": 12
    },
    "request_id": "req_01J..."
  }
}
```

### 6.3 Logging Strategy

- Structured JSON logs in production/Docker (`timestamp`, `level`, `logger`, `request_id`, `task_id`, `message`, `extra`), human-readable console formatting in local dev (`LOG_FORMAT=pretty`).
- **Secret Redaction:** Custom log filter redacts `Authorization`, `Cookie`, `api_key`, `access_token`, `refresh_token`, and `client_secret` fields.

---

## 7. Configuration Management

- All configuration is loaded via Pydantic `BaseSettings` (`app/core/config.py`) from environment variables / `.env` (never committed; `.env.example` committed with placeholders).
- Required configuration groups:
  - **App & Security:** `APP_ENV`, `APP_SECRET_KEY`, `AUTH_MODE` (default `single_user`), `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH`, `JWT_EXPIRE_MINUTES`, `COOKIE_SECURE`, `CORS_ORIGINS`
  - **Database & Redis:** `DATABASE_URL`, `SYNC_DATABASE_URL`, `REDIS_URL`
  - **Encryption & Storage:** `TOKEN_ENCRYPTION_KEY`, `UPLOAD_DIR`, `CAMPAIGN_PDF_MAX_BYTES` (default `10485760`)
  - **External APIs:** `GOOGLE_PLACES_API_KEY`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI`
  - **Discovery, Validation & Outreach Limits:** `CSV_MAX_UPLOAD_BYTES` (`5242880`), `CSV_MAX_ROWS` (`5000`), `WEBSITE_CRAWL_MAX_PAGES` (`5`), `WEBSITE_REQUEST_TIMEOUT_SECONDS` (`10`), `WEBSITE_MAX_RESPONSE_BYTES` (`2097152`), `WEBSITE_DOMAIN_RATE_LIMIT_SECONDS` (`1.5`), `SMTP_CHECK_ENABLED` (`false`), `SMTP_HELO_DOMAIN`, `CAMPAIGN_SEND_DELAY_SECONDS` (`10`), `DAILY_SEND_LIMIT` (`100`), `CAMPAIGN_MAX_SEND_ATTEMPTS` (`3`), `IDEMPOTENCY_DISPATCH_LEASE_SECONDS` (`30`)

---

## 8. Frontend Architecture & Page Design

### 8.1 Frontend Stack & Data Flow

- **Routing:** React Router v6/v7 with a shared AppShell layout (sidebar navigation + top status bar showing active background jobs and Gmail connection badge).
- **Server State (TanStack Query):** Manages API fetching, caching, pagination keys, optimistic lead status updates, and automatic `3s` polling while any `BackgroundJob` is `pending` or `running`.
- **Client State (Zustand):** Manages UI-only state: selected lead IDs for bulk actions/campaign creation, table filter drawers, sidebar collapse state, and auth session metadata.
- **API Client (Axios):** Configured with `baseURL`, `withCredentials: true`, automatic `X-CSRF-Token` header attachment from the `csrf_token` cookie on mutating requests, response error interceptor normalizing backend `error` envelopes into toast notifications, and `401` redirect handling.
- **UI System:** Tailwind CSS v4 (`@tailwindcss/vite`, CSS-first tokens in `frontend/src/index.css`) + minimal `shadcn/ui` accessible primitives with TypeScript `strict: true` (`PlaceholderPage` serves unimplemented Phase 2–6 module routes alongside `LoginPage` and `DashboardPage` inside `AppShell.tsx`).

### 8.2 Application Pages & Major Components

| Page | Route | Responsibilities | Major UI Components |
| :--- | :--- | :--- | :--- |
| **Login** *(if `single_user`)* | `/login` | Authenticate single-user operator. | `LoginForm`, inline error alert. |
| **Dashboard** | `/` | Overview of lead funnel, validation health, AI classification breakdown, and outreach stats. | `KpiSummaryCards`, `FunnelBreakdownChart`, `ClassificationDistributionCard`, `RecentCampaignsTable`, `ActiveJobsBanner`. |
| **Business Discovery** | `/discovery` | Trigger Google Places searches, upload CSV lead files, trigger website extraction, monitor job progress. | `PlacesSearchForm` (keywords, country, state, city), `CsvImportWizard` (upload + column preview), `DiscoveryJobsTable` (live progress bar, errors, results link). |
| **Leads** | `/leads` | Search, filter, paginate, deduplicate, archive, and select leads for validation, classification, or campaigns. | `LeadFilterBar` (status, location, business type, relevance, buyer potential, normalized email validity: `valid`/`invalid`/`inconclusive`/`unverified`), `LeadsDataTable` (server-side pagination), `DuplicateReviewModal` (merge candidate pairs), `BulkActionToolbar` (validate emails, run AI classify, add to campaign, archive). |
| **Lead Details** | `/leads/:id` | Inspect full company profile, contacts, source provenance, email verification logs, AI evidence, suppression status, archival/explicit delete, and outreach history. | `CompanyProfileCard` (archive & guarded permanent delete actions), `ContactsList` (normalized + detailed verification badges, suppression toggle, re-verify button), `AiClassificationCard` (dimensions + verbatim evidence + manual override modal), `SourceProvenanceTimeline`, `LeadOutreachHistory`. |
| **Campaigns** | `/campaigns` & `/campaigns/:id` | Create campaigns, select non-suppressed leads, attach PDFs, **manually review & approve rendered emails**, launch/pause sending, reconcile `delivery_unknown` outcomes, inspect logs/bounces/replies, and manage suppressed emails. | `CampaignListTable`, `CampaignCreateDrawer`, `PdfAttachmentUploader`, `RecipientReviewQueue` (side-by-side preview + Approve/Exclude toggles), `CampaignSendProgress`, `DeliveryUnknownReconciliationModal`, `EmailLogsTable`, `SuppressionListDrawer`. |
| **Email Templates** | `/templates` | Create, edit, and preview outreach email templates with dynamic placeholders. | `TemplatesList`, `TemplateEditor` (subject/body + placeholder chips like `{{company_name}}`), `LivePreviewPane` (test against a real lead). |
| **Integrations** | `/integrations` | Connect/disconnect Gmail OAuth 2.0, view token/scope health, trigger manual reply/bounce sync, inspect API readiness. | `GmailConnectionCard` (Connect/Reconnect/Disconnect + daily quota indicator), `ApiHealthStatusList` (Places, Gemini configuration status without exposing keys). |
| **Settings** | `/settings` | Configure exporter defaults (origin country, default target market, product description for AI context) and sending guardrails. | `ExporterProfileForm`, `OutreachGuardrailsForm` (daily send limit, delay between emails, SMTP check toggle). |
