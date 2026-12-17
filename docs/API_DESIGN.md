# CaptureGrid — REST API Design

> **Document Status:** Phase 0 Specification (Frozen)  
> **Phase 1 Implementation Coverage:** Sections `2` (`/health/live`, `/health/ready`), `3` (`/auth/login`, `/auth/logout`, `/auth/me`), and `4.5`–`4.6` (`/jobs`, `/jobs/{job_id}`, `/jobs/{job_id}/cancel`) are **implemented**. Sections `4.1`–`4.4` and `5`–`12` are **planned for Phases 2–6**. No public `POST /api/v1/jobs` creation endpoint exists (jobs are created internally via `BackgroundJobService.create_and_dispatch_job`).  
> **Base Path:** `/api/v1`  
> **Format:** JSON (`application/json`), except file uploads (`multipart/form-data`) and OAuth redirects.

---

## 1. Conventions

### Authentication & CSRF
- **Session Protected:** Requires valid single-user HTTP-only JWT session cookie (`AUTH_MODE=single_user` default; `AUTH_MODE=disabled` allowed only in local development and rejected in production).
- **CSRF Protection:** All state-changing (`POST`, `PUT`, `PATCH`, `DELETE`) session-protected endpoints require a matching `X-CSRF-Token` header paired with the `csrf_token` cookie when `AUTH_MODE=single_user` (exempting `POST /api/v1/auth/login`).
- **Public:** Accessible without session cookie (health checks, login, `/auth/me` status check, OAuth callback validated by signed Redis CSRF `state`).

### Route Ordering & Parameter Validation
- **Static Before Dynamic:** Every FastAPI router **must** register static paths before dynamic parameterized paths (e.g., `/leads/duplicates` and `/leads/merge` before `/leads/{company_id}`; `/validation/batch` before `/validation/contacts/{contact_id}`; `/classification/batch` before `/classification/companies/{company_id}`; `/campaigns/{campaign_id}/recipients/bulk-review` before `/campaigns/{campaign_id}/recipients/{recipient_id}`).
- **UUID Validation:** Path templates use standard FastAPI placeholder syntax (e.g., `/api/v1/leads/{company_id}`), with `uuid.UUID` declared on the Python route handler parameter—never inside the URL string:
  ```python
  @router.get("/leads/{company_id}")
  async def get_lead(company_id: UUID):
      ...
  ```
  All resource identifiers (`company_id`, `contact_id`, `job_id`, `template_id`, `campaign_id`, `attachment_id`, `recipient_id`, `suppression_id`) use `UUID` parameter annotations; malformed IDs automatically return `422 Unprocessable Entity`.

### Standard Pagination Envelope
```json
{
  "items": [],
  "total": 142,
  "page": 1,
  "page_size": 25,
  "total_pages": 6
}
```

### Standard Error Envelope
```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Human-readable error description.",
    "details": {},
    "request_id": "req_01J..."
  }
}
```

---

## 2. System / Health Module

| Method | URL | Purpose | Auth |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/health/live` | **Liveness:** Confirms the API process is running (no dependency checks) | Public |
| `GET` | `/api/v1/health/ready` | **Readiness:** Verifies PostgreSQL and Redis connectivity | Public |

- **Liveness Response (`200 OK`):** `{ "status": "alive", "version": "0.1.0" }`
- **Readiness Response (`200 OK`):** `{ "status": "ready", "database": "ok", "redis": "ok" }`
- **Readiness Failure (`503 Service Unavailable`):** `{ "status": "not_ready", "database": "ok", "redis": "error" }` — prevents temporary DB/Redis outages from masquerading as an API process crash.

---

## 3. Auth Module (Single-User)

### 3.1 `POST /api/v1/auth/login`
- **Purpose:** Authenticate single-user operator against `ADMIN_USERNAME` / `ADMIN_PASSWORD_HASH` and issue HTTP-only JWT cookie (with `jti` + `exp`) plus readable `csrf_token` cookie.
- **Auth:** Public
- **Request Body:** `{ "username": "operator", "password": "..." }`
- **Response (`200 OK`):** `{ "authenticated": true, "username": "operator", "auth_mode": "single_user" }` (sets `HttpOnly`, `SameSite=Lax`, `Secure` in production auth cookie + `csrf_token` cookie)

### 3.2 `POST /api/v1/auth/logout`
- **Purpose:** Revoke current JWT (`jti` written to Redis `revoked_jti:{jti}` with remaining TTL) and clear auth/CSRF cookies.
- **Auth:** Session Protected
- **Request:** Empty body
- **Response (`200 OK`):** `{ "authenticated": false }`

### 3.3 `GET /api/v1/auth/me`
- **Purpose:** Return current operator session status, configured `auth_mode`, and refresh `csrf_token` cookie when authenticated.
- **Auth:** Public (returns `authenticated: false` if unauthenticated when `AUTH_MODE=single_user`)
- **Response (`200 OK`):** `{ "authenticated": true, "username": "operator", "auth_mode": "single_user" }`

---

## 4. Discovery & Background Jobs Module

### 4.1 `POST /api/v1/discovery/places`
- **Purpose:** Enqueue a Google Places API discovery job.
- **Auth:** Session Protected
- **Request Body:**
  ```json
  {
    "keywords": "singing bowls wholesaler",
    "target_country": "United States",
    "state_region": "California",
    "city": "Los Angeles",
    "max_results": 40
  }
  ```
- **Response (`202 Accepted`):**
  ```json
  {
    "job_id": "uuid",
    "discovery_job_id": "uuid",
    "status": "pending",
    "job_type": "places_discovery"
  }
  ```

### 4.2 `POST /api/v1/discovery/csv`
- **Purpose:** Upload a CSV file and enqueue an asynchronous CSV import + deduplication job.
- **Auth:** Session Protected
- **Limits & Validation:** `.csv` only, max `5 MB` (`CSV_MAX_UPLOAD_BYTES`), max `5,000` rows (`CSV_MAX_ROWS`), UTF-8 (`utf-8-sig`) with `cp1252`/`latin-1` fallback; row-level errors are recorded in `BackgroundJob.error_details` without aborting valid rows.
- **Request (`multipart/form-data`):** `file` (CSV), `column_mapping` (JSON string mapping CSV headers to company/contact fields), `default_country` (string)
- **Response (`202 Accepted`):** `{ "job_id": "uuid", "discovery_job_id": "uuid", "status": "pending", "job_type": "csv_import" }`

### 4.3 `POST /api/v1/discovery/websites`
- **Purpose:** Trigger permitted website extraction (`HTTPX` + `BeautifulSoup`) for selected companies or all unenriched companies with a `website_url`.
- **Auth:** Session Protected
- **Crawl Guardrails:** Respects `robots.txt`, max `5` pages/company, `10s` request timeout, `2 MB` max response size, `1.5s` per-domain delay.
- **Request Body:** `{ "company_ids": ["uuid", "..."], "only_unenriched": true }`
- **Response (`202 Accepted`):** `{ "job_id": "uuid", "status": "pending", "job_type": "website_extraction", "total_items": 25 }`

### 4.4 `GET /api/v1/discovery/jobs`
- **Purpose:** List recent discovery runs with search criteria and discovered/duplicate counts.
- **Auth:** Session Protected
- **Request Query:** `page`, `page_size`, `source_type`
- **Response (`200 OK`):** Paginated list of `DiscoveryJobSummary` including nested `BackgroundJob` status and progress.

### 4.5 `GET /api/v1/jobs` & `GET /api/v1/jobs/{job_id}`
- **Purpose:** List background jobs or inspect live progress (`status`: `pending | running | completed | failed | cancelled`, `total_items`, `processed_items`, `succeeded_items`, `failed_items`, `retry_count`, `current_stage`, `error_summary`, `error_details`).
- **Path Parameters:** `job_id: UUID`
- **Auth:** Session Protected
- **Response (`200 OK`):** `BackgroundJobDetail`

### 4.6 `POST /api/v1/jobs/{job_id}/cancel`
- **Purpose:** Request cooperative cancellation of a `pending` or `running` background job (returns `409 Conflict` if already in a terminal state: `completed`, `failed`, or `cancelled`).
- **Path Parameters:** `job_id: UUID`
- **Auth:** Session Protected
- **Request:** Empty body
- **Response (`200 OK`):** `{ "job_id": "uuid", "cancel_requested": true, "status": "running" }`

---

## 5. Leads Module (Companies, Contacts, Deduplication & Suppressions)

> **Router Registration Order:** Static paths (`/leads/duplicates`, `/leads/merge`, `/leads/suppressions`) **must** be registered before dynamic `/leads/{company_id}` routes (`company_id: UUID`).

### 5.1 `GET /api/v1/leads`
- **Purpose:** Search, filter, and paginate discovered companies with primary contact, active classification, and normalized email verification summaries.
- **Auth:** Session Protected
- **Request Query:**
  - `q` (search company name, domain, email, city)
  - `lead_status`, `country`, `state_region`, `city`
  - `business_type`, `product_relevance`, `buyer_potential`
  - `email_status` (normalized filter: `valid`, `invalid`, `inconclusive`, `unverified`)
  - `source_type` (`google_places`, `website_crawl`, `csv_import`, `manual`)
  - `include_archived` (`false` default)
  - `include_merged` (`false` default)
  - `sort_by`, `sort_dir`, `page`, `page_size`
- **Response (`200 OK`):** Paginated list of `LeadListItem` objects.

### 5.2 `POST /api/v1/leads`
- **Purpose:** Manually create a company (and optional initial contact). Exact `google_place_id` matches return `409 Conflict`; shared `root_domain` or `(normalized_name, city, country)` matches succeed and surface in the duplicate review queue (no auto-merge on root domain).
- **Auth:** Session Protected
- **Request Body:** Company fields (`name`, `website_url`, `phone`, `address_line`, `city`, `state_region`, `postal_code`, `country`, `description`) + optional `contact` (`full_name`, `role_title`, `email`, `phone`).
- **Response (`201 Created`):** `LeadDetail`

### 5.3 `GET /api/v1/leads/duplicates` *(Static — registered before `/{company_id}`)*
- **Purpose:** List candidate duplicate company clusters/pairs matching `root_domain`, `(normalized_name, city, country)`, or multiple combined signals (`confidence`: `high | medium`, `match_signals`: `string[]`).
- **Auth:** Session Protected
- **Response (`200 OK`):** `{ "candidates": [ { "companies": [...], "match_signals": ["root_domain", "name_city_country"], "confidence": "high" } ] }`

### 5.4 `POST /api/v1/leads/merge` *(Static — registered before `/{company_id}`)*
- **Purpose:** Manually merge `duplicate_company_ids` into `primary_company_id`, preserving contacts, sources, classifications, and campaign history. Primary non-empty fields win by default, blanks backfill from duplicates, and explicit `field_overrides` take top priority.
- **Auth:** Session Protected
- **Request Body:** `{ "primary_company_id": "uuid", "duplicate_company_ids": ["uuid"], "field_overrides": { "phone": "..." } }`
- **Response (`200 OK`):** `{ "merged_count": 1, "primary_company": { ... } }`

### 5.5 `GET /api/v1/leads/suppressions` & `POST /api/v1/leads/suppressions` & `DELETE /api/v1/leads/suppressions/{suppression_id}` *(Static prefix — registered before `/{company_id}`)*
- **Purpose:** List/search global email suppressions, manually add a suppressed email (`reason`: `manual | hard_bounce | unsubscribe`), or remove an entry.
- **Path Parameters:** `suppression_id: UUID` (for `DELETE`)
- **Auth:** Session Protected
- **Create Request Body:** `{ "email": "buyer@example.com", "reason": "manual", "notes": "Requested opt-out via phone" }`
- **Response (`200 OK` / `201 Created` / `204 No Content`):** `EmailSuppressionEntry` / Paginated list.

### 5.6 `GET /api/v1/leads/{company_id}`
- **Purpose:** Retrieve full lead details: company metadata, extracted website text summary, all `contacts` with normalized + detailed verification history and suppression flag, all `company_sources`, active `classification` + evidence, and campaign outreach history.
- **Path Parameters:** `company_id: UUID`
- **Auth:** Session Protected
- **Response (`200 OK`):** `LeadDetail`

### 5.7 `PATCH /api/v1/leads/{company_id}`
- **Purpose:** Update company fields, `lead_status`, or operator `notes`.
- **Path Parameters:** `company_id: UUID`
- **Auth:** Session Protected
- **Request Body:** Partial update schema (`name`, `website_url`, `phone`, `address_line`, `city`, `state_region`, `country`, `lead_status`, `notes`).
- **Response (`200 OK`):** `LeadDetail`

### 5.8 `POST /api/v1/leads/{company_id}/archive`
- **Purpose:** Normal lead removal: marks `lead_status = 'archived'` and sets `archived_at` (reversible via `PATCH`).
- **Path Parameters:** `company_id: UUID`
- **Auth:** Session Protected
- **Response (`200 OK`):** `LeadDetail`

### 5.9 `DELETE /api/v1/leads/{company_id}`
- **Purpose:** Explicit destructive permanent deletion (requires `?confirm=true` query parameter; returns `400` without confirmation). Blocked with `409 Conflict` (`COMPANY_HAS_OUTREACH_HISTORY`) if the company has any `campaign_recipients` or `email_logs` — directing the operator to archive instead. When permitted, `company_sources`, `classifications`, `contacts`, and `email_verifications` cascade delete.
- **Path Parameters:** `company_id: UUID`
- **Auth:** Session Protected
- **Request Query:** `confirm=true` (required boolean)
- **Response (`204 No Content`)**

### 5.10 `POST /api/v1/leads/{company_id}/contacts` & `PATCH /api/v1/contacts/{contact_id}` & `DELETE /api/v1/contacts/{contact_id}`
- **Purpose:** Add, update (`full_name`, `role_title`, `email`, `is_primary`), or delete a contact on a company (`DELETE` is blocked with `409 Conflict` if the contact has sent `campaign_recipients`, preserving outreach history).
- **Path Parameters:** `company_id: UUID`, `contact_id: UUID`
- **Auth:** Session Protected
- **Response (`201 Created` / `200 OK` / `204 No Content`)**

---

## 6. Email Validation Module

> **Router Registration Order:** `/validation/batch` **must** be registered before `/validation/contacts/{contact_id}` (`contact_id: UUID`).

### 6.1 `POST /api/v1/validation/batch` *(Static)*
- **Purpose:** Enqueue asynchronous batch email validation for selected `contact_ids` or `company_ids` (or all `unverified` contacts).
- **Auth:** Session Protected
- **Request Body:** `{ "contact_ids": ["uuid"], "company_ids": ["uuid"], "only_unverified": true, "run_smtp_check": false }`
- **Response (`202 Accepted`):** `{ "job_id": "uuid", "status": "pending", "job_type": "email_validation", "total_items": 50 }`

### 6.2 `POST /api/v1/validation/contacts/{contact_id}`
- **Purpose:** Run validation for a single contact. Syntax and DNS/MX checks run independently; optional SMTP probing defaults to `false` (`SMTP_CHECK_ENABLED=false`). Returns both detailed result (`status`) and normalized UI status (`normalized_status`). Results (`mx_valid`, `smtp_verified`) never serve as definitive proof of mailbox existence or guaranteed future deliverability.
- **Path Parameters:** `contact_id: UUID`
- **Auth:** Session Protected
- **Request Body:** `{ "run_smtp_check": false }`
- **Response (`200 OK`):** `EmailVerificationResult` (`status`: `invalid_syntax | invalid_domain | no_mx | mx_valid | smtp_verified | smtp_inconclusive`, `normalized_status`: `invalid | valid | inconclusive`, `syntax_valid`, `domain_valid`, `mx_found`, `mx_hosts`, `smtp_checked`, `smtp_status`, `detail`, `verified_at`).

### 6.3 `GET /api/v1/validation/contacts/{contact_id}/history`
- **Purpose:** Retrieve chronological email verification history for a contact.
- **Path Parameters:** `contact_id: UUID`
- **Auth:** Session Protected
- **Response (`200 OK`):** `{ "contact_id": "uuid", "verifications": [ ... ] }`

---

## 7. AI Classification Module (Google Gemini)

> **Router Registration Order:** `/classification/batch` **must** be registered before `/classification/companies/{company_id}` (`company_id: UUID`).

### 7.1 `POST /api/v1/classification/batch` *(Static)*
- **Purpose:** Enqueue asynchronous Gemini AI classification for a batch of companies.
- **Auth:** Session Protected
- **Request Body:** `{ "company_ids": ["uuid"], "only_unclassified": true }`
- **Response (`202 Accepted`):** `{ "job_id": "uuid", "status": "pending", "job_type": "ai_classification", "total_items": 30 }`

### 7.2 `POST /api/v1/classification/companies/{company_id}`
- **Purpose:** Classify a single company using Google Gemini (runs synchronously or returns result after validating structured response; optional `async: true` flag).
- **Path Parameters:** `company_id: UUID`
- **Auth:** Session Protected
- **Request Body:** `{ "force_reclassify": false }`
- **Response (`200 OK`):** `ClassificationDetail` (`business_type`, `product_relevance`, `buyer_potential`, `confidence_score`, `reasoning`, `supporting_evidence`, `model_name`, `classified_at`).

### 7.3 `PATCH /api/v1/classification/companies/{company_id}`
- **Purpose:** Manually override AI classification dimensions while preserving audit flag `is_manual_override: true`.
- **Path Parameters:** `company_id: UUID`
- **Auth:** Session Protected
- **Request Body:** `{ "business_type": "Wholesaler", "product_relevance": "High", "buyer_potential": "Potential Buyer", "reasoning": "Confirmed via website catalog." }`
- **Response (`200 OK`):** `ClassificationDetail`

---

## 8. Email Templates Module

### 8.1 `GET /api/v1/templates` & `POST /api/v1/templates`
- **Purpose:** List templates or create a new email template with dynamic placeholders.
- **Auth:** Session Protected
- **Create Request Body:** `{ "name": "Singing Bowls Intro", "subject_template": "...", "body_html_template": "...", "body_text_template": "..." }`
- **Response (`200 OK` / `201 Created`):** `EmailTemplateDetail`

### 8.2 `GET /api/v1/templates/{template_id}` / `PATCH /api/v1/templates/{template_id}` / `DELETE /api/v1/templates/{template_id}`
- **Purpose:** Retrieve, update, or delete an email template.
- **Path Parameters:** `template_id: UUID`
- **Auth:** Session Protected

### 8.3 `POST /api/v1/templates/{template_id}/preview`
- **Purpose:** Render a template against a specific `company_id` / `contact_id` (or sample data) to inspect placeholder substitution.
- **Path Parameters:** `template_id: UUID`
- **Auth:** Session Protected
- **Request Body:** `{ "company_id": "uuid", "contact_id": "uuid" }`
- **Response (`200 OK`):** `{ "rendered_subject": "...", "rendered_body_html": "...", "rendered_body_text": "...", "missing_placeholders": [] }`

---

## 9. Campaigns & Attachments Module

> **Router Registration Order:** `/campaigns/{campaign_id}/recipients/bulk-review` **must** be registered before `/campaigns/{campaign_id}/recipients/{recipient_id}` (`campaign_id: UUID`, `recipient_id: UUID`).

### 9.1 `GET /api/v1/campaigns` & `POST /api/v1/campaigns`
- **Purpose:** List campaigns or create a draft campaign from a template and selected contacts/companies (rendering initial per-recipient drafts with `review_status='pending_review'`). Contacts matching `email_suppressions` are automatically excluded and reported in `skipped_suppressed_count`.
- **Auth:** Session Protected
- **Create Request Body:** `{ "name": "US Singing Bowls Q1", "template_id": "uuid", "contact_ids": ["uuid"] }`
- **Response (`200 OK` / `201 Created`):** `CampaignDetail` (includes `skipped_suppressed_count` and `skipped_suppressed_emails` on creation)

### 9.2 `GET /api/v1/campaigns/{campaign_id}` & `PATCH /api/v1/campaigns/{campaign_id}` & `DELETE /api/v1/campaigns/{campaign_id}`
- **Purpose:** View campaign summary, update campaign name/draft template, or delete a `draft` campaign.
- **Path Parameters:** `campaign_id: UUID`
- **Auth:** Session Protected

### 9.3 `POST /api/v1/campaigns/{campaign_id}/attachments` & `DELETE /api/v1/campaigns/{campaign_id}/attachments/{attachment_id}`
- **Purpose:** Upload a PDF attachment (validated `application/pdf` MIME, `%PDF-` magic header, and max `10 MB` size limit) or remove an attachment prior to sending.
- **Path Parameters:** `campaign_id: UUID`, `attachment_id: UUID`
- **Auth:** Session Protected
- **Request (`multipart/form-data`):** `file` (`.pdf`)
- **Response (`201 Created`):** `{ "id": "uuid", "original_filename": "catalog.pdf", "size_bytes": 1048576 }`

### 9.4 `GET /api/v1/campaigns/{campaign_id}/recipients`
- **Purpose:** List campaign recipients with rendered subject/body previews, `review_status`, `send_status` (`pending | queued | sending | sent | failed | bounced | replied | skipped | delivery_unknown`), `attempt_count`, `max_attempts`, and `retry_eligible`.
- **Path Parameters:** `campaign_id: UUID`
- **Auth:** Session Protected
- **Request Query:** `review_status`, `send_status`, `page`, `page_size`
- **Response (`200 OK`):** Paginated list of `CampaignRecipientDetail`.

### 9.5 `POST /api/v1/campaigns/{campaign_id}/recipients/bulk-review` *(Static sub-route — registered before `/{recipient_id}`)*
- **Purpose:** Bulk approve or exclude reviewed recipients (only allowed after operator triggers review confirmation).
- **Path Parameters:** `campaign_id: UUID`
- **Auth:** Session Protected
- **Request Body:** `{ "recipient_ids": ["uuid"], "review_status": "approved" }`
- **Response (`200 OK`):** `{ "updated_count": 15 }`

### 9.6 `PATCH /api/v1/campaigns/{campaign_id}/recipients/{recipient_id}`
- **Purpose:** Manual review action: approve/exclude recipient or customize rendered subject/body before sending.
- **Path Parameters:** `campaign_id: UUID`, `recipient_id: UUID`
- **Auth:** Session Protected
- **Request Body:** `{ "review_status": "approved", "rendered_subject": "...", "rendered_body_html": "...", "rendered_body_text": "..." }`
- **Response (`200 OK`):** `CampaignRecipientDetail`

### 9.7 `POST /api/v1/campaigns/{campaign_id}/send`
- **Purpose:** Validate connected Gmail OAuth state, check daily send allowance, verify at least 1 eligible recipient (`review_status='approved'` AND (`send_status IN ('pending', 'queued')` OR (`send_status='failed'` AND `retry_eligible=true`))), transition eligible recipients to `queued` (`retry_eligible=false`), set campaign to `sending`, persist `BackgroundJob` (`pending`, `dispatched_at=NULL`) + `IdempotencyKey` (`in_progress`) before dispatch, enqueue Celery outreach job, and finalize `dispatched_at` + `IdempotencyKey` (`completed`). Recipients in `sent`, `bounced`, `replied`, `skipped`, `sending`, `delivery_unknown`, or exhausted `failed` (`retry_eligible=false`) are never queued. CaptureGrid cannot guarantee exactly-once delivery across PostgreSQL and Gmail API; ambiguous timeouts transition recipients to `delivery_unknown` rather than auto-retrying.
- **Path Parameters:** `campaign_id: UUID`
- **Request Headers:** `Idempotency-Key: <string>` (**required**; missing returns `400 Bad Request`). Persisted in PostgreSQL `idempotency_keys`:
  - Repeated request with same key and matching `campaign_id`/payload returns the cached `202` response without enqueuing a duplicate job (even across restarts).
  - Reusing the same key with a different `campaign_id` or payload returns `409 Conflict` (`IDEMPOTENCY_KEY_CONFLICT`).
  - Concurrent duplicate request while the first is `in_progress` within the `30s` dispatch lease returns `409 Conflict` (`IDEMPOTENCY_REQUEST_IN_PROGRESS`).
  - **Crash Recovery:** If the API crashed mid-dispatch (`in_progress` older than `30s`), repeating the request (or Celery Beat's 60s recovery sweep) resolves via the linked `BackgroundJob`: if `BackgroundJob.status == 'pending'` and `dispatched_at IS NULL`, it re-dispatches using the pre-assigned `celery_task_id` and marks `completed`; if `BackgroundJob` already started/finished, it finalizes `IdempotencyKey` as `completed` and returns the existing `202` response without duplicate dispatch. Worker atomic job locking prevents concurrent execution of duplicate Celery messages.
- **Auth:** Session Protected
- **Response (`202 Accepted`):** `{ "job_id": "uuid", "campaign_id": "uuid", "status": "sending", "queued_recipients": 15 }`

### 9.8 `POST /api/v1/campaigns/{campaign_id}/pause`
- **Purpose:** Pause an active `sending` campaign and request cancellation of the active send job cleanly without altering already-`sent` or `delivery_unknown` recipients.
- **Path Parameters:** `campaign_id: UUID`
- **Auth:** Session Protected
- **Response (`200 OK`):** `{ "campaign_id": "uuid", "status": "paused" }`

### 9.9 `POST /api/v1/campaigns/{campaign_id}/recipients/{recipient_id}/check-gmail`
- **Purpose:** Attempt to inspect Gmail Sent/Threads using `outbound_rfc_message_id`, `recipient_email`, and send timestamp to assist manual reconciliation of a `delivery_unknown` recipient (requires Gmail read/metadata scope; returns `conclusive: false` if scope is absent or search cannot conclusively confirm/deny acceptance).
- **Path Parameters:** `campaign_id: UUID`, `recipient_id: UUID`
- **Auth:** Session Protected
- **Response (`200 OK`):** `{ "recipient_id": "uuid", "scope_available": true, "conclusive": false, "matches": [ { "gmail_message_id": "...", "gmail_thread_id": "...", "sent_at": "..." } ], "note": "Gmail search results assist review but cannot always guarantee delivery status." }`

### 9.10 `POST /api/v1/campaigns/{campaign_id}/recipients/{recipient_id}/reconcile`
- **Purpose:** Manually reconcile a `delivery_unknown` recipient after inspecting logs and Gmail history. Preserves full reconciliation audit history in `email_logs`.
- **Path Parameters:** `campaign_id: UUID`, `recipient_id: UUID`
- **Auth:** Session Protected
- **Request Body:** `{ "action": "confirm_sent" | "allow_retry", "gmail_message_id": "optional-string", "gmail_thread_id": "optional-string", "notes": "Verified in Gmail Sent folder" }`
- **Response (`200 OK`):** `CampaignRecipientDetail` (`confirm_sent` sets `send_status='sent'`, `retry_eligible=false` + logs `reconciled_sent`; `allow_retry` sets `send_status='failed'`, `retry_eligible=true`, bumps `max_attempts = attempt_count + 1` if `attempt_count >= max_attempts` + logs `reconciled_not_sent` so the recipient is queued on the next `POST /send`).

### 9.11 `GET /api/v1/campaigns/{campaign_id}/logs`
- **Purpose:** View chronological `EmailLog` entries (`send_attempt`, `sent`, `send_failed`, `delivery_unknown`, `reconciled_sent`, `reconciled_not_sent`, `suppressed_skipped`, `bounced`, `replied`).
- **Path Parameters:** `campaign_id: UUID`
- **Auth:** Session Protected
- **Response (`200 OK`):** Paginated list of `EmailLogEntry`.

---

## 10. Integrations Module (Gmail OAuth 2.0)

### 10.1 `GET /api/v1/integrations/status`
- **Purpose:** Report configuration/connection status for Google Places, Google Gemini, and Gmail OAuth (never returning secret keys or tokens).
- **Auth:** Session Protected
- **Response (`200 OK`):**
  ```json
  {
    "google_places": { "configured": true },
    "gemini": { "configured": true, "model": "gemini-2.5-flash" },
    "gmail": {
      "oauth_configured": true,
      "status": "connected",
      "account_email": "exporter@gmail.com",
      "scopes": ["https://www.googleapis.com/auth/gmail.send"],
      "last_synced_at": "2026-12-17T12:00:00Z"
    }
  }
  ```

### 10.2 `GET /api/v1/integrations/gmail/connect`
- **Purpose:** Generate Google OAuth 2.0 authorization URL with CSRF `state` stored in Redis.
- **Auth:** Session Protected
- **Response (`200 OK`):** `{ "authorization_url": "https://accounts.google.com/o/oauth2/v2/auth?..." }`

### 10.3 `GET /api/v1/integrations/gmail/callback`
- **Purpose:** Handle Google OAuth redirect, verify `state`, exchange `code` for tokens, encrypt & persist in `oauth_connections`, and redirect to frontend `/integrations`.
- **Auth:** Public (secured via single-use signed CSRF `state` in Redis)
- **Request Query:** `code`, `state`, optional `error`
- **Response (`302 Found`):** Redirect to `${FRONTEND_URL}/integrations?gmail=connected` (or `?gmail=error`).

### 10.4 `POST /api/v1/integrations/gmail/disconnect`
- **Purpose:** Revoke/clear stored Gmail tokens and mark `oauth_connections.status = 'disconnected'`.
- **Auth:** Session Protected
- **Response (`200 OK`):** `{ "status": "disconnected" }`

### 10.5 `POST /api/v1/integrations/gmail/sync`
- **Purpose:** Enqueue an immediate Gmail reply/bounce sync job (requires read/metadata scope).
- **Auth:** Session Protected
- **Response (`202 Accepted`):** `{ "job_id": "uuid", "status": "pending", "job_type": "gmail_sync" }`

---

## 11. Reporting Module

### 11.1 `GET /api/v1/reporting/summary`
- **Purpose:** Aggregate all required platform metrics for the Dashboard.
- **Auth:** Session Protected
- **Response (`200 OK`):**
  ```json
  {
    "total_companies": 240,
    "total_contacts": 195,
    "email_validation": {
      "valid_emails": 120,
      "invalid_emails": 30,
      "inconclusive_emails": 25,
      "unverified_emails": 20
    },
    "classification": {
      "classified_companies": 180,
      "by_business_type": { "Wholesaler": 45, "Importer": 30, "Retailer": 70, "Distributor": 20, "Manufacturer": 5, "Other": 10 },
      "by_product_relevance": { "High": 65, "Medium": 75, "Low": 40 },
      "by_buyer_potential": { "Potential Buyer": 85, "Uncertain": 60, "Not Relevant": 35 }
    },
    "outreach": {
      "campaigns_created": 4,
      "emails_sent": 92,
      "delivery_failures": 3,
      "bounces_detected": 2,
      "replies_detected": 7
    }
  }
  ```

---

## 12. Settings Module

### 12.1 `GET /api/v1/settings` & `PATCH /api/v1/settings`
- **Purpose:** Retrieve or update single-user workspace defaults (`exporter_name`, `exporting_country`, `default_target_country`, `default_product_name`, `default_product_description`, `daily_send_limit`, `send_delay_seconds`, `smtp_check_enabled` — defaults to `false`).
- **Auth:** Session Protected
- **Response (`200 OK`):** `AppSettingsSchema`
