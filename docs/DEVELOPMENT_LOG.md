# CaptureGrid — Development Roadmap & Log

> **Document Status:** Phase 0: **COMPLETE — FROZEN** | Phase 1: **COMPLETE** | Next Authorized Phase: **Phase 2**  
> **Workflow Rule:** Each phase must be planned, approved, implemented, tested, and reviewed before proceeding to the next phase.

---

## 1. Development Roadmap (Independently Verifiable Phases)

```mermaid
flowchart LR
    P0["Phase 0<br/>Architecture & Spec"] --> P1["Phase 1<br/>Foundation & Auth"]
    P1 --> P2["Phase 2<br/>Leads & Discovery"]
    P2 --> P3["Phase 3<br/>Website Extraction &<br/>Email Validation"]
    P3 --> P4["Phase 4<br/>Gemini AI<br/>Classification"]
    P4 --> P5["Phase 5<br/>Templates, Campaigns<br/>& Gmail OAuth"]
    P5 --> P6["Phase 6<br/>Reporting, Settings<br/>& Hardening"]
```

---

### Phase 1: Foundation, Infrastructure, Core Backend, Database & Frontend Shell *(Complete)*
- **Scope:** Establish Docker Compose stack (PostgreSQL, Redis, FastAPI, Celery worker/beat, React Vite), rename `intrastructure/` to `infrastructure/`, configure `.env.example` (`AUTH_MODE=single_user` and `SMTP_CHECK_ENABLED=false` defaults) and `.gitignore`, implement core FastAPI scaffolding (config, structured logging, error envelope, async/sync SQLAlchemy 2.0, Alembic setup), initial database migration (`app_settings`, `background_jobs` with `dispatched_at`, pre-assigned `celery_task_id`, and 5 canonical statuses: `pending`, `running`, `completed`, `failed`, `cancelled`), single-user authentication (`AUTH_MODE=single_user` default; `disabled` rejected in production, HTTP-only JWT cookies with `Secure` in prod, Redis `jti` logout revocation, Double-Submit CSRF protection, explicit CORS origins with credentials), liveness/readiness health endpoints, Celery Beat undispatched-job recovery sweep, and React + TypeScript + Tailwind + shadcn/ui AppShell with routing.
- **Dependencies:** Phase 0 freeze (complete).
- **Expected Deliverables:**
  - Working `docker compose up` environment.
  - FastAPI `/api/v1/health/live`, `/api/v1/health/ready`, `/api/v1/auth/*`, `/api/v1/jobs/*`.
  - Alembic initial migration and database connectivity verified.
  - Frontend AppShell with navigation sidebar, login page (`single_user` default), and placeholder pages.
- **Files / Modules Affected:**
  - `infrastructure/` (standardize `intrastructure/`), `docker-compose.yml`, `.env.example`, `.gitignore`
  - `backend/pyproject.toml`, `backend/alembic/`, `backend/app/core/`, `backend/app/modules/auth/`, `backend/app/workers/celery_app.py`
  - `frontend/package.json`, `frontend/tsconfig.json`, `frontend/src/lib/api.ts`, `frontend/src/layouts/AppShell.tsx`
- **Acceptance Criteria:**
  - `GET /api/v1/health/live` returns `200 OK` even if DB/Redis is temporarily unreachable; `GET /api/v1/health/ready` returns `200 OK` when healthy and `503` when DB or Redis is down.
  - Alembic `upgrade head` and `downgrade base` succeed cleanly.
  - Startup fails fast if `APP_ENV=production` and `AUTH_MODE=disabled`.
  - Single-user login/logout works with HTTP-only JWT cookie, Redis `jti` token revocation on logout, and CSRF validation on mutating requests.
  - Celery worker connects to Redis and executes a health ping task, honoring cooperative cancellation and terminal job state rules.
  - Frontend builds with `tsc --noEmit` (strict mode) and renders AppShell cleanly.
- **Testing Strategy:**
  - Backend pytest unit tests for config validation (`AUTH_MODE=disabled` rejection in prod), security/JWT/`jti` revocation, CSRF validation, error handler, and auth service.
  - FastAPI `TestClient` integration tests for `/health/live`, `/health/ready` (healthy & degraded `503`), and `/auth/*`.
  - Frontend TypeScript typecheck + Vitest smoke render test.

---

### Phase 2: Lead Management, Deduplication & Business Discovery (Google Places + CSV) *(Next Authorized Phase)*
- **Scope:** Implement `companies`, `contacts`, `company_sources`, and `discovery_jobs` models & Alembic migration; Lead CRUD, search, filtering, pagination, status management, archival (`POST /leads/{id}/archive`) vs. guarded permanent deletion (`DELETE /leads/{id}?confirm=true`), duplicate detection & manual merge with conflict resolution (`google_place_id` strong match; `root_domain` and `(normalized_name, city, country)` potential duplicates without auto-merging solely on `root_domain`); `PlacesProvider` interface + `GooglePlacesProvider`; CSV import parser with resource limits (`5 MB`, `5,000` rows, UTF-8/fallback decoding, row-level errors) & background job execution; Frontend **Leads**, **Lead Details** (core view), and **Business Discovery** (Places + CSV) pages. Ensure static routes precede dynamic UUID routes.
- **Dependencies:** Phase 1.
- **Expected Deliverables:**
  - Full Lead management API (`/api/v1/leads/*`, `/api/v1/contacts/*`) with static routes (`/duplicates`, `/merge`) ordered before `/{company_id}` (`company_id: UUID`).
  - Async Google Places search & CSV import jobs (`/api/v1/discovery/places`, `/api/v1/discovery/csv`).
  - Candidate duplicate review queue and relationship-preserving manual merge.
  - Frontend Discovery and Leads pages with live Celery job progress polling.
- **Files / Modules Affected:**
  - `backend/alembic/versions/` (leads & discovery migration)
  - `backend/app/providers/google_places.py`
  - `backend/app/modules/leads/`, `backend/app/modules/discovery/`, `backend/app/workers/tasks/discovery.py`
  - `frontend/src/pages/DiscoveryPage.tsx`, `frontend/src/pages/LeadsPage.tsx`, `frontend/src/pages/LeadDetailPage.tsx`
- **Acceptance Criteria:**
  - Google Places search creates `DiscoveryJob`, matches strong `google_place_id` duplicates, stores `CompanySource` provenance, and updates job counters.
  - Companies sharing a `root_domain` are never auto-merged; they surface in `GET /api/v1/leads/duplicates` for manual merge.
  - CSV upload enforces upload/row/encoding limits and records per-row validation errors in `BackgroundJob.error_details` without crashing valid rows.
  - Normal lead removal archives the company; `DELETE` without `confirm=true` fails and deletion of companies with outreach history returns `409 Conflict`.
- **Testing Strategy:**
  - Unit tests for domain/name normalization, multi-signal duplicate scoring, and merge conflict resolution.
  - Mocked `PlacesProvider` integration tests verifying pagination, field mapping, and strong `place_id` matching.
  - CSV parser unit & integration tests (upload limit, encoding fallback, malformed rows, duplicate entries) and route ordering tests (`/leads/duplicates` vs `/leads/{company_id}`).

---

### Phase 3: Permitted Website Extraction & Email Validation Pipeline
- **Scope:** Implement `email_verifications` model & migration; `HttpxSoupExtractor` respecting `robots.txt`, max `5` pages/company, `10s` timeout, `2 MB` max response size, and `1.5s` per-domain rate limit to extract public emails, phones, descriptions, contact persons, and clean website text; `DnsSmtpEmailVerifier` running independent RFC syntax + DNS/MX checks with optional SMTP probing (`SMTP_CHECK_ENABLED=false` by default) and producing detailed results (`invalid_syntax`, `invalid_domain`, `no_mx`, `mx_valid`, `smtp_verified`, `smtp_inconclusive`) mapped to normalized contact/UI statuses (`invalid`, `valid`, `inconclusive`, plus `unverified`); async batch jobs and UI triggers in Leads & Lead Details.
- **Dependencies:** Phase 2.
- **Expected Deliverables:**
  - `POST /api/v1/discovery/websites` async extraction pipeline with resource guardrails.
  - `POST /api/v1/validation/batch` and `POST /api/v1/validation/contacts/{contact_id}` (`contact_id: UUID`, batch registered before dynamic contact ID).
  - Verification history timeline and extraction evidence in Lead Details UI with explicit non-guarantee disclaimers.
- **Files / Modules Affected:**
  - `backend/alembic/versions/` (`email_verifications` migration)
  - `backend/app/providers/website_extractor.py`, `backend/app/providers/email_verifier.py`
  - `backend/app/modules/enrichment/`, `backend/app/modules/validation/`, `backend/app/workers/tasks/enrichment.py`
  - `frontend/src/pages/LeadDetailPage.tsx`, `frontend/src/pages/LeadsPage.tsx` (bulk actions & normalized `email_status` filter)
- **Acceptance Criteria:**
  - Website extractor honors `robots.txt` disallow rules, enforces page/size/timeout/rate limits, extracts `mailto:` and visible emails, and updates `website_extracted_text` and `CompanySource`.
  - Email validator accurately maps detailed statuses to normalized statuses (`valid`, `invalid`, `inconclusive`, `unverified`) with timestamps.
  - UI never claims or implies that `mx_valid` or `smtp_verified` guarantees future email deliverability, nor presents SMTP results as definitive proof of mailbox existence.
- **Testing Strategy:**
  - Unit tests for HTML parsing (`mailto:`, JSON-LD, obfuscation edge cases, `robots.txt` refusal, max-response-size truncation, timeout handling) using saved HTML fixtures + `respx`/`httpx.MockTransport`.
  - Unit tests for `DnsSmtpEmailVerifier` with mocked DNS resolver and SMTP responses (accepted, rejected, timeout/greylist inconclusive) verifying detailed-to-normalized mapping.

---

### Phase 4: Google Gemini AI Business Classification
- **Scope:** Implement `classifications` model & migration; `GeminiClassifierProvider` using structured JSON output grounded on company metadata + extracted website text + exporter product profile (`app_settings`); batch classification Celery task; manual override endpoint; UI filters on Leads page and Classification Evidence card on Lead Details page.
- **Dependencies:** Phase 3 (website extraction provides rich grounding text, though classification can also fall back to Google Places/CSV descriptions).
- **Expected Deliverables:**
  - `POST /api/v1/classification/companies/{id}`, `POST /api/v1/classification/batch`, `PATCH /api/v1/classification/companies/{id}`.
  - Stored business type, product relevance, buyer potential, rationale, and verbatim `supporting_evidence`.
  - Lead filtering by AI classification dimensions.
- **Files / Modules Affected:**
  - `backend/alembic/versions/` (`classifications` migration)
  - `backend/app/providers/gemini_classifier.py`
  - `backend/app/modules/classification/`, `backend/app/workers/tasks/classification.py`
  - `frontend/src/pages/LeadsPage.tsx`, `frontend/src/pages/LeadDetailPage.tsx`
- **Acceptance Criteria:**
  - Gemini responses are strictly validated against Pydantic enums (`Importer`, `Wholesaler`, etc.; `High`/`Medium`/`Low`; `Potential Buyer`/`Uncertain`/`Not Relevant`).
  - Re-classifying preserves historical records while maintaining exactly one `is_current = true` classification per company.
  - Operator can manually override AI classification and filter leads by classification results.
- **Testing Strategy:**
  - Unit tests for prompt construction, text truncation, and Pydantic schema parsing/rejection of malformed LLM JSON.
  - Mocked `GeminiClassifierProvider` integration tests verifying batch retries and `is_current` uniqueness.

---

### Phase 5: Email Templates, Campaigns, Suppressions, PDF Attachments & Gmail OAuth 2.0 Outreach
- **Scope:** Implement `email_templates`, `campaigns`, `campaign_attachments`, `campaign_recipients` (`ON DELETE SET NULL` FKs + `company_name`/`recipient_email`/`outbound_rfc_message_id` snapshots + `attempt_count`/`max_attempts`/`retry_eligible`), `email_logs`, `email_suppressions`, `idempotency_keys`, and `oauth_connections` models & migration; template CRUD + placeholder rendering/preview; global email suppression management (`manual`, `hard_bounce`, `unsubscribe`); campaign creation with PDF upload (`10 MB` limit) and **mandatory manual review queue**; `GmailApiProvider` (OAuth 2.0 connect/callback/refresh/disconnect, MIME sending with PDF attachments, Celery Beat reply/bounce polling + auto hard-bounce suppression); crash-safe `Idempotency-Key` persistence & recovery (`in_progress` 30s lease + Beat sweep + worker atomic job claim), `delivery_unknown` handling for ambiguous timeouts, retry-eligible vs. exhausted failure distinction, and manual reconciliation endpoints; Frontend **Email Templates**, **Campaigns**, **Campaign Review**, and **Integrations** pages.
- **Dependencies:** Phase 2 & Phase 4 (can select qualified/validated non-suppressed leads).
- **Expected Deliverables:**
  - Full template, suppression, & campaign lifecycle APIs (`/api/v1/templates/*`, `/api/v1/leads/suppressions/*`, `/api/v1/campaigns/*`).
  - Gmail OAuth 2.0 flow with Fernet-encrypted token storage (`/api/v1/integrations/gmail/*`).
  - Request-level `Idempotency-Key` enforcement on `POST /api/v1/campaigns/{campaign_id}/send` backed by PostgreSQL `idempotency_keys`.
  - Throttled Celery campaign sender enforcing manual `approved` status, atomic job claim (blocking duplicate Celery messages), row-locked recipient dispatch, immediate pre-send suppression checks, daily send limits, OAuth failure pausing, clean pause/resume (`pending`, `queued`, and `retry_eligible=true` failures), and `delivery_unknown` flagging (never auto-retrying ambiguous sends).
  - Manual reconciliation endpoints (`/check-gmail`, `/reconcile` setting `retry_eligible=true` on `allow_retry`) and periodic Gmail thread polling updating `bounced` / `replied` statuses, `email_logs`, and `email_suppressions`.
- **Files / Modules Affected:**
  - `backend/alembic/versions/` (outreach, suppression, idempotency & OAuth migration)
  - `backend/app/providers/gmail_client.py`
  - `backend/app/modules/templates/`, `backend/app/modules/campaigns/`, `backend/app/modules/leads/` (suppressions), `backend/app/modules/integrations/`, `backend/app/workers/tasks/outreach.py`
  - `frontend/src/pages/TemplatesPage.tsx`, `frontend/src/pages/CampaignsPage.tsx`, `frontend/src/pages/CampaignDetailPage.tsx`, `frontend/src/pages/IntegrationsPage.tsx`
- **Acceptance Criteria:**
  - Suppressed emails are blocked from recipient creation and skipped if suppressed between approval and send.
  - Attempting `POST /api/v1/campaigns/{campaign_id}/send` without `Idempotency-Key`, approved recipients, or connected Gmail returns a clear `400`/`409` error; repeating the same `Idempotency-Key` returns the cached `202` result without creating a second job, and mismatched reuse returns `409`.
  - PDF uploads validate MIME type, `%PDF-` header, and `10 MB` limit; outbound MIME messages include the PDF attachment.
  - OAuth tokens are encrypted at rest and never returned in API responses or logs; OAuth refresh failures mark `reauth_required` and pause the active campaign.
  - Ambiguous post-submit timeouts transition recipients to `delivery_unknown` (`retry_eligible=false`) without auto-retry; manual reconciliation (`allow_retry`) transitions to `failed` with `retry_eligible=true` so the recipient is queued on the next send, preserving `reconciled_sent`/`reconciled_not_sent` audit logs.
  - Exhausted failures (`retry_eligible=false`), `sent`, `bounced`, `replied`, `skipped`, and `delivery_unknown` recipients are never re-queued on send/resume; duplicate Celery messages and mid-dispatch API crashes resolve cleanly without duplicate sends or wedged `in_progress` idempotency records.
- **Testing Strategy:**
  - Unit tests for placeholder substitution, MIME message construction with PDFs, and Fernet encryption/decryption.
  - Integration tests using mocked `GmailApiProvider` covering OAuth state verification, token refresh failure (`reauth_required`), manual review gate enforcement, suppression filtering & pre-send recheck, `Idempotency-Key` replay/conflict/concurrency & crash recovery (API crash before dispatch, API crash after Celery enqueue, duplicate Celery task message), `delivery_unknown` on simulated network timeout + manual reconciliation (`confirm_sent` and `allow_retry` re-send), retry exhaustion (`retry_eligible=false`), daily limit pausing, and DSN bounce/reply parsing + auto-suppression.

---

### Phase 6: Reporting Dashboard, Settings Management & End-to-End Hardening
- **Scope:** Implement `/api/v1/reporting/summary` and `/api/v1/settings` endpoints; complete Frontend **Dashboard** (KPIs, pipeline funnel, classification distribution, recent campaigns) and **Settings** page (exporter defaults, product profile, send rate limits, SMTP check toggle); comprehensive E2E smoke tests, documentation review, and `README.md` setup guide.
- **Dependencies:** Phases 1–5.
- **Expected Deliverables:**
  - Dashboard reporting API & UI visualizations.
  - Settings persistence & live integration with AI context and campaign rate limiting.
  - Updated `README.md` with local/Docker setup, Google Cloud Console OAuth & Places setup, and test instructions.
- **Files / Modules Affected:**
  - `backend/app/modules/reporting/`, `backend/app/modules/settings/`
  - `frontend/src/pages/DashboardPage.tsx`, `frontend/src/pages/SettingsPage.tsx`
  - `README.md`, `docs/*`
- **Acceptance Criteria:**
  - All 8 required reporting metrics accurately match database state.
  - Updating `AppSetting` reflects immediately in Gemini classification product context and campaign send throttling.
  - Full backend pytest suite and frontend TypeScript/build/tests pass cleanly.
- **Testing Strategy:**
  - Reporting SQL aggregation integration tests against seeded data covering edge cases (merged duplicates, failed/bounced sends).
  - Full CI-style verification run (`pytest`, `ruff`/`mypy` if configured, `tsc --noEmit`, `npm run build`).

---

## 2. Development Log

### 2026-12-17 — Project Initialization & Phase 0 Specification
- **Completed:**
  - Established persistent project instructions in `AGENTS.md`.
  - Analyzed functional, non-functional, integration, and architectural requirements for CaptureGrid.
  - Authored `docs/PROJECT_OVERVIEW.md`, `docs/ARCHITECTURE.md`, `docs/DATABASE_DESIGN.md`, `docs/API_DESIGN.md`, and `docs/DEVELOPMENT_LOG.md`.
- **Key Architectural Decisions Recorded:**
  - Adopted a modular monolithic FastAPI + Celery + React architecture with `Protocol`-based provider abstractions.
  - Replaced multi-tenant `User` with env-based single-user session auth + `AppSetting` + `OAuthConnection`.
  - Replaced static `DataSource` with `CompanySource` provenance records and generalized async job tracking into `BackgroundJob` + `DiscoveryJob`.
  - Added `CampaignAttachment` for PDF catalogs and enforced a mandatory `review_status='approved'` manual review gate before campaign dispatch.
- **Open Items / Observations for Phase 1 Approval *(Historical — resolved in Final Phase 0 Freeze below)*:**
  - Existing root directory `intrastructure/` contains a typo and is empty; proposed to rename to `infrastructure/` at the start of Phase 1 *(Approved)*.
  - Confirm preferred default `AUTH_MODE` (`single_user` login vs. `disabled` in local dev) before Phase 1 implementation *(Settled: `AUTH_MODE=single_user`)*.

---

### 2026-12-17 — Phase 0 Specification Refinement
- **Issues Identified During Review:**
  1. **Auth & Security Gaps:** `AUTH_MODE` default and production restrictions were ambiguous; stateless JWT logout did not invalidate existing tokens; CSRF protection, `Secure` cookies, and explicit CORS-with-credentials rules needed explicit specification.
  2. **Overly Strict Domain Uniqueness & Deduplication:** Unconditional partial uniqueness on `companies.root_domain` conflicted with avoiding auto-merges solely on root-domain matches; merge conflict resolution needed definition.
  3. **Missing Email Suppression:** No mechanism existed to globally suppress manually blocked, hard-bounced, or opted-out addresses across campaigns.
  4. **Route Ordering & Path Validation:** Dynamic `/leads/{company_id}` was documented ahead of static `/leads/duplicates` and `/leads/merge`, and `/validation/contacts/{id}` ahead of `/validation/batch`, risking FastAPI route shadowing.
  5. **Verification Status Ambiguity:** Detailed check results (`mx_valid`, `smtp_verified`, etc.) and normalized UI statuses (`valid`, `invalid`, `inconclusive`, `unverified`) needed an explicit canonical mapping and clear non-deliverability disclaimer.
  6. **Destructive Deletion Cascade Risk:** `ON DELETE CASCADE` on `campaign_recipients` risked silently destroying outreach history upon company/contact deletion.
  7. **Health Check Coupling:** A single `/health` endpoint coupled process liveness to DB/Redis readiness.
  8. **Background Job Status Mismatch:** `partially_completed` introduced an extra terminal state outside the canonical 5-state lifecycle (`pending`, `running`, `completed`, `failed`, `cancelled`).
  9. **Outreach Safety & Resource Limits:** Idempotency on post-submit timeouts, pre-send suppression rechecks, OAuth failure pausing, CSV upload limits, and website crawl limits needed explicit defaults.
- **Decisions Made to Resolve Them:**
  - Locked `AUTH_MODE=single_user` as default (rejecting `disabled` when `APP_ENV=production`), added Redis `jti` blocklist for logout, Double-Submit `csrf_token` + `X-CSRF-Token` validation, `Secure` cookies in production, explicit `CORS_ORIGINS`, and `ADMIN_PASSWORD_HASH`.
  - Removed unique index on `companies.root_domain` (converted to non-unique index), kept partial unique index on `google_place_id`, and defined multi-signal candidate detection + manual merge conflict rules (`primary` wins -> backfill blanks -> explicit `field_overrides`).
  - Added `email_suppressions` table (`manual`, `hard_bounce`, `unsubscribe`) with global pre-selection and immediate pre-send enforcement.
  - Standardized FastAPI static-before-dynamic route ordering and strict `uuid.UUID` path typing across all endpoints.
  - Aligned `email_verifications.status` (6 detailed results) to `contacts.latest_verification_status` (4 normalized statuses including `unverified`).
  - Adopted `POST /leads/{id}/archive` for normal removal, guarded `DELETE /leads/{id}?confirm=true` (`409 Conflict` if outreach history exists), and changed `campaign_recipients` FKs to `ON DELETE SET NULL` with `company_name`/`recipient_email` snapshots.
  - Split health checks into `GET /api/v1/health/live` (process only) and `GET /api/v1/health/ready` (Postgres + Redis, `503` if degraded).
  - Standardized `background_jobs.status` to the 5 canonical states (`pending`, `running`, `completed`, `failed`, `cancelled`) with `error_details` JSONB for isolated per-item failures.
  - Documented idempotent send locking (`queued` -> `sending` -> `sent`), daily send caps, send delays, OAuth expiry pausing, CSV limits (`5 MB`, `5,000` rows, UTF-8/fallback), and crawl limits (`5` pages, `10s` timeout, `2 MB` response, `1.5s`/domain delay, `robots.txt`).
- **Documents Modified:**
  - `AGENTS.md`, `docs/PROJECT_OVERVIEW.md`, `docs/ARCHITECTURE.md`, `docs/DATABASE_DESIGN.md`, `docs/API_DESIGN.md`, `docs/DEVELOPMENT_LOG.md`.
- **Remaining Open Questions *(Historical — resolved in Final Phase 0 Freeze below)*:**
  - **Directory Rename:** Confirm approval to rename the empty root `intrastructure/` directory to `infrastructure/` in Phase 1 *(Approved)*.
  - **SMTP Probe Default in Docker:** Confirm keeping `SMTP_CHECK_ENABLED=false` as the initial Docker Compose default *(Settled: `SMTP_CHECK_ENABLED=false`)*.

---

### 2026-12-17 — Final Phase 0 Corrections and Formal Freeze (`COMPLETE — FROZEN`)
- **Final Corrections Applied:**
  1. **FastAPI UUID Route Notation:** Removed non-standard `: UUID` type annotations from all route path templates (e.g., `/api/v1/leads/{company_id}`) in `docs/API_DESIGN.md` and `docs/DEVELOPMENT_LOG.md`, keeping `UUID` annotations explicitly on Python handler parameters while preserving static-before-dynamic route ordering.
  2. **Ambiguous Campaign Delivery (`delivery_unknown`) & Manual Reconciliation:** Added `delivery_unknown` to `CampaignRecipient.send_status`, added `outbound_rfc_message_id` and `delivery_unknown_count`, expanded `EmailLog.event_type` (`delivery_unknown`, `reconciled_sent`, `reconciled_not_sent`), added `/check-gmail` and `/reconcile` endpoints, and documented the explicit limitation that CaptureGrid cannot guarantee exactly-once delivery across PostgreSQL and Gmail API—prioritizing duplicate prevention over automatic retries on ambiguous timeouts.
  3. **Request-Level Campaign Send Idempotency:** Added PostgreSQL `idempotency_keys` table and required `Idempotency-Key` header handling on `POST /api/v1/campaigns/{campaign_id}/send` (replaying cached `202` responses across restarts, rejecting mismatched payload/campaign reuse with `409`, and rejecting concurrent `in_progress` duplicates with `409`).
  4. **SMTP Default Finalized:** Locked `SMTP_CHECK_ENABLED=false` as the initial default; documented that syntax and DNS/MX checks run independently and SMTP results never serve as definitive proof of mailbox existence or future deliverability.
  5. **Resolved Previously Open Decisions:** Closed out `AUTH_MODE=single_user` default (with `disabled` rejected in production), `intrastructure/` -> `infrastructure/` rename in Phase 1, and `SMTP_CHECK_ENABLED=false` default.
- **Implementation-Time Considerations (Not Blocking Phase 0 Freeze):**
  - Google OAuth consent screen mode in Google Cloud Console: if left in "Testing" status during demos, refresh tokens expire after 7 days (handled via `reauth_required` state and reconnect UI).
  - Operator choice of granting `gmail.readonly` / `gmail.metadata` alongside `gmail.send` determines whether automated bounce/reply polling and `/check-gmail` Sent lookup are available.
- **Phase 0 Freeze Status:**
  - **Phase 0 is COMPLETE — FROZEN.**
  - Architecture, technology stack, database schema, REST API specification, and security rules are frozen as the implementation specification.
  - **Phase 1 is the next authorized development phase.**

---

### 2026-12-17 — Final Phase 0 Freeze Amendment (Retry Eligibility & Idempotency Crash Recovery)
- **Consistency Issues Resolved:**
  1. **Campaign Retry Eligibility:** Resolved the mismatch where `reconcile(allow_retry)` set `send_status='failed'` while campaign send/resume only queued `pending`/`queued`. Added `attempt_count`, `max_attempts`, and `retry_eligible` to `campaign_recipients` (`DATABASE_DESIGN.md`), distinguishing transient pre-acceptance failures below `max_attempts` and operator-approved `allow_retry` (`retry_eligible=true`) from exhausted/permanent failures and `delivery_unknown` (`retry_eligible=false`). Updated `POST /api/v1/campaigns/{campaign_id}/send` to queue `approved` recipients in `pending`, `queued`, or `(failed AND retry_eligible=true)`, never touching `sent`, `bounced`, `replied`, `skipped`, `sending`, `delivery_unknown`, or exhausted `failed` recipients.
  2. **Idempotency Crash Recovery:** Resolved crash windows between PostgreSQL persistence (`idempotency_keys` + `background_jobs`) and Celery/Redis dispatch. Added `dispatched_at` and pre-assigned deterministic `celery_task_id` on `background_jobs`, plus a `30s` `IDEMPOTENCY_DISPATCH_LEASE_SECONDS` window. Pre-dispatch crashes recover via stale-lease retry on repeated `Idempotency-Key` requests or Celery Beat's 60s recovery sweep (`dispatched_at IS NULL`); post-enqueue API crashes recover automatically when the worker's atomic `pending -> running` claim (or client retry observing `BackgroundJob.status != 'pending'`) finalizes `IdempotencyKey` to `completed`; duplicate Celery messages exit immediately under `SELECT ... FOR UPDATE` job/campaign locks.
- **Documents Updated:** `docs/ARCHITECTURE.md`, `docs/DATABASE_DESIGN.md`, `docs/API_DESIGN.md`, `docs/DEVELOPMENT_LOG.md`.
- **Formal Status:** **PHASE 0 COMPLETE — FROZEN — READY FOR PHASE 1**

---

### 2026-12-17 — Phase 1 Implementation & Closure Audit (`COMPLETE`)
- **Completion Date:** 2026-12-17
- **Commit References (Committed Phase 1 Units):**
  - `4d5981f` — Unit 1: `chore: establish repository foundation` (`intrastructure/` -> `infrastructure/`, `.gitignore`, `.env.example`)
  - `b280eab` — Unit 2: `feat(backend): add core infrastructure, database engines, and initial migration`
  - `244303c` — Unit 3: `feat(backend): add health endpoints and single-user cookie JWT auth with CSRF and jti revocation`
  - `1ad2497` — Unit 4: `feat(backend): add Celery worker, recovery sweep, and /api/v1/jobs endpoints`
  - `7635edb` — Unit 5: `feat(frontend): initialize React, Vite, Tailwind v4, auth routing, and minimal AppShell`
  - `ab82097` — Unit 6: `build(docker): add Dockerfiles, Compose stack with one-shot migrations, and fix Celery/redis runtime deps`
- **Scope Implemented:**
  - Repository foundation, environment template, and `.gitignore` protections.
  - Core FastAPI factory (`uvicorn app.main:create_app --factory`), Pydantic settings validation, structured JSON/pretty logging with secret redaction, canonical JSON error envelope, and async/sync SQLAlchemy 2.0 engines.
  - Initial Alembic revision `0001_phase1_core_tables` (`app_settings` singleton + `background_jobs`).
  - Public liveness/readiness health endpoints, single-user cookie JWT authentication with Redis `jti` revocation and Double-Submit CSRF protection, explicit CORS with credentials, and `/api/v1/jobs/*` endpoints.
  - Celery worker (4 queues: `default`, `discovery`, `enrichment`, `outreach`), Beat 60s `system.recover_undispatched_jobs` sweep, internal two-phase DB-first job dispatch, atomic `pending -> running` row claiming, terminal-state immutability, and cooperative cancellation.
  - Minimal React 18 + Vite 6 + TypeScript (`strict: true`) + Tailwind CSS v4 (`@tailwindcss/vite`) frontend shell (`LoginPage`, `ProtectedRoute`, `AppShell`, `DashboardPage`, `PlaceholderPage`).
  - Complete Docker Compose environment (`postgres`, `redis`, one-shot `migrate`, `api`, `worker`, `beat`, `frontend`) on user-defined bridge network `capturegrid_net` (`driver: bridge`).
- **Database Migrations Applied:**
  - `0001_phase1_core_tables`: creates `app_settings` (with `ck_app_settings_singleton_id` and seeded row `id = 1`) and `background_jobs` (with `ck_background_jobs_valid_status` and 3 indexes including partial undispatched index).
- **API Endpoints Implemented:**
  - `GET /api/v1/health/live` (public, no DB/Redis dependencies)
  - `GET /api/v1/health/ready` (public, verifies PostgreSQL `SELECT 1` & Redis `PING`, returns `503` if degraded)
  - `POST /api/v1/auth/login` (public, CSRF-exempt)
  - `POST /api/v1/auth/logout` (session + CSRF protected, writes `revoked_jti:{jti}` to Redis with remaining TTL)
  - `GET /api/v1/auth/me` (public session inspection + `csrf_token` cookie refresh)
  - `GET /api/v1/jobs`, `GET /api/v1/jobs/{job_id}`, `POST /api/v1/jobs/{job_id}/cancel` (session + CSRF protected, `UUID` path validation, `409 Conflict` on terminal cancel)
- **Automated Tests & Checks Executed:**
  - Backend: `.venv/bin/pytest -v` (**30 passed** across unit & integration suites), `.venv/bin/ruff check app tests alembic` (clean), `.venv/bin/mypy app tests` (strict mode clean across 41 source files).
  - Frontend: `npm run typecheck` (`tsc --noEmit && tsc -p tsconfig.node.json --noEmit`, 0 errors), `npm run build` (`vite build` clean), `npm test` (`vitest run`, **6 passed** including unauthenticated redirect, AppShell active jobs badge, Axios `X-CSRF-Token`/error normalization, login error alert & logout flow, 5xx/network vs `401` session state distinction + retry, and active-session preservation on background outage).
- **Live Docker Compose Verification Results:**
  - `migrate` runs `alembic upgrade head` cleanly (`0001_phase1_core_tables (head)`); `alembic downgrade base` & `upgrade head` round-trip verified against PostgreSQL 16.
  - All services (`postgres`, `redis`, `api`, `worker`, `beat`, `frontend`) reach `healthy`; `capture-grid_capturegrid_net` verified as `Driver=bridge Internal=false` with outbound DNS resolution working.
  - Verified `/api/v1/health/live` (`200`), `/api/v1/health/ready` (`200` healthy / `503` when Redis stopped), `frontend` serving `http://localhost:5173` (`200`), live `single_user` login/CSRF/`jti` revocation, Celery `system.health_ping` completion, cooperative cancellation, terminal `409 Conflict`, and undispatched job recovery sweep (`beat` firing every 60s).
- **Browser Console `file:///` Security Error Investigation:**
  - Investigated `Security Error: Content at http://localhost:5173/ may not load or link to file:///`: verified zero `file://` references exist in CaptureGrid source code, `vite.config.ts`, `index.html`, built `frontend/dist/`, or Vite inline/dependency source maps (`sourceRoot=""`, relative paths). The warning originates externally from the browser environment (e.g., Firefox extension/DevTools) rather than CaptureGrid.
- **Known Limitations & Deferred Technical Debt:**
  - **Minor:** Offline `pytest` job integration tests run against in-memory repository doubles rather than an ephemeral test PostgreSQL/Redis instance (covered via live Docker Compose E2E checks).
  - **Informational (Configurable Production Setting):** `COOKIE_SECURE` defaults to `false` for local HTTP development in `.env.example`; operators must set `COOKIE_SECURE=true` in production HTTPS deployments.
  - **Phase 2–6 Scope Excluded:** No business entities (`companies`, `contacts`, `discovery_jobs`, etc.) or future-phase integrations are implemented yet.
- **Formal Status:** **PHASE 1 COMPLETE — READY FOR PHASE 2**

---

## 2. Phase 2 Handoff (Leads Management & Business Discovery)

1. **Current Repository State:**
   - Phase 0 specs frozen; Phase 1 (`Units 1–7`) implemented, audited, and verified cleanly on `master` (`ab82097` + Phase 1 closure docs/test updates).
2. **Completed Phase 1 Functionality:**
   - FastAPI factory + settings/logging/error envelope, PostgreSQL/Redis connections, Alembic `0001_phase1_core_tables` (`app_settings`, `background_jobs`), `/api/v1/health/*`, single-user JWT cookie auth + Redis `jti` revocation + Double-Submit CSRF, Celery 4-queue worker + 60s Beat recovery sweep + two-phase DB dispatch + atomic claim, `/api/v1/jobs/*`, React/Vite/Tailwind v4 `AppShell`, and full Docker Compose stack.
3. **Relevant Architectural Decisions:**
   - `uvicorn app.main:create_app --factory` (no module-level FastAPI `app` singleton).
   - Two-phase DB-first dispatch via `BackgroundJobService.create_and_dispatch_job` (`JOB_TASK_ROUTES` in `app/modules/jobs/dispatch.py`); no public `POST /api/v1/jobs` endpoint.
   - Celery tasks use synchronous SQLAlchemy sessions (`sync_session_scope`, `SyncJobRepository`) and atomic SQL `pending -> running` claim (`claim_pending_job`).
   - Static FastAPI routes must be registered before dynamic `/resource/{id}` (`UUID` typed) routes.
   - Frontend uses Tailwind CSS v4 via `@tailwindcss/vite` + `src/index.css` only (no v3 config).
4. **Important File Locations:**
   - Backend entrypoint & core: `backend/app/main.py`, `backend/app/core/{config,database,exceptions,logging,redis,security}.py`
   - Jobs & workers: `backend/app/modules/jobs/{models,schemas,dispatch,repository,service,router}.py`, `backend/app/workers/{celery_app.py,tasks/system.py}`
   - Frontend shell & API client: `frontend/src/lib/api.ts`, `frontend/src/stores/authStore.ts`, `frontend/src/hooks/{useAuth,useJobs}.ts`, `frontend/src/layouts/AppShell.tsx`, `frontend/src/App.tsx`
   - Orchestration: `docker-compose.yml`, `infrastructure/{backend,frontend}.Dockerfile`, `.env.example`
5. **Existing Database Schema & Migration Revision:**
   - Current Alembic head: `0001_phase1_core_tables` (`app_settings` with seeded `id=1`, `background_jobs`). Next Phase 2 migration must set `down_revision = "0001_phase1_core_tables"`.
6. **Starting the Development Environment:**
   - `docker compose up -d` (auto-runs `migrate`, starts `postgres`, `redis`, `api` on `:8000`, `worker`, `beat`, `frontend` on `:5173`).
7. **Running Verification Suites:**
   - Backend: `cd backend && .venv/bin/pytest -v && .venv/bin/ruff check app tests alembic && .venv/bin/mypy app tests`
   - Frontend: `cd frontend && npm run typecheck && npm run build && npm test`
8. **Known Limitations & Technical Debt:**
   - Offline pytest uses fake DB/Redis doubles for fast isolated runs; Docker Compose runs against real PostgreSQL 16 and Redis 7.
   - In `.env`, wrap Argon2/bcrypt hashes (`ADMIN_PASSWORD_HASH`) in single quotes `'...'` for Docker Compose interpolation safety.
9. **Phase 2 Scope & Dependencies:**
   - **Dependencies:** Phase 1 core (`BackgroundJob`, `JOB_TASK_ROUTES`, Celery `discovery` queue, `AppShell`, Axios CSRF client).
   - **Scope:** `companies`, `contacts`, `company_sources`, and `discovery_jobs` models & Alembic migration; Leads CRUD/search/filtering/pagination, archival vs guarded permanent delete (`409` on outreach history); deduplication (`google_place_id` strong match, candidate pairs on `root_domain` / `(normalized_name, city, country)` without auto-merge solely on `root_domain`) & manual merge; `PlacesProvider` (`GooglePlacesProvider`); CSV import parser (`5 MB`, `5,000` rows, UTF-8/fallback, per-row errors in `BackgroundJob.error_details`); Celery `discovery` tasks; and Frontend **Business Discovery**, **Leads**, and **Lead Details** pages replacing placeholders.
10. **Recommended First Step for Phase 2:**
    - Inspect `AGENTS.md`, `docs/DATABASE_DESIGN.md` (§3.2–3.5 & §4), and `docs/API_DESIGN.md` (§4.1–4.4 & §5), then design the Phase 2 database migration (`0002_leads_and_discovery`) and domain normalization utilities (domain, company name, duplicate signals) before implementing API routes and UI pages.
