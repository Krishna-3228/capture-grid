# CaptureGrid — Database Design

> **Document Status:** Phase 0 Specification (Frozen) | **Implemented Migrations:** `0001_phase1_core_tables` (`app_settings`, `background_jobs`)  
> **Database Engine:** PostgreSQL 16 (managed via SQLAlchemy 2.0 ORM and Alembic migrations)

> **Phase 1 Implementation Notes:** Only `app_settings` (with seeded singleton row `id = 1`) and `background_jobs` exist in revision `0001_phase1_core_tables`. Tables in Sections `3.2`–`3.13`, `3.15`, and `3.16` remain frozen specifications for Phases 2–5. SQLAlchemy `MetaData` naming conventions prefix check constraints cleanly in PostgreSQL (`ck_app_settings_singleton_id` and `ck_background_jobs_valid_status`).

---

## 1. Critical Evaluation of Candidate Entities

The initial requirements proposed eleven candidate entities: `User`, `Company`, `Contact`, `DiscoveryJob`, `DataSource`, `EmailVerification`, `Classification`, `Campaign`, `EmailTemplate`, `CampaignRecipient`, and `EmailLog`. Below is the architectural evaluation of what to keep, modify, remove, or add.

### Removed or Replaced Entities

1. **`User` -> Replaced by Environment Auth + `AppSetting` + `OAuthConnection`**
   - **Justification:** CaptureGrid is strictly a **single-user** application with no multi-tenancy, RBAC, or public registration. Maintaining a `users` table with foreign-key `user_id` columns across every domain table adds pointless complexity.
   - **Replacement:** Single-user login (when enabled) validates against environment-configured operator credentials (`ADMIN_USERNAME` / `ADMIN_PASSWORD_HASH`). Operator workspace defaults live in a singleton `app_settings` table, and Gmail OAuth tokens live in `oauth_connections`.
2. **`DataSource` -> Replaced by `CompanySource` (Provenance Log)**
   - **Justification:** A static lookup table (`google_places`, `website_crawl`, `csv_import`) cannot store per-company source identifiers (such as Google `place_id`, crawled page URLs, CSV row references, or raw API payloads). Moreover, a single `Company` is routinely enriched by *multiple* sources (e.g., discovered via Google Places, then enriched from its website).
   - **Replacement:** `company_sources` acts as an append-only/upsertable provenance table linking each `Company` to every source and `DiscoveryJob` that discovered or enriched it.

### Generalized / Added Entities (Missing from Candidate List)

1. **`BackgroundJob` (Added alongside `DiscoveryJob`)**
   - **Justification:** `DiscoveryJob` only covers business discovery, whereas website extraction, batch email validation, batch Gemini classification, and campaign sending also execute asynchronously in Celery. A unified `background_jobs` table tracks Celery `task_id`, job type, lifecycle status, progress counters, and error summaries consistently across the entire UI, while `discovery_jobs` stores discovery-specific query criteria and links `1:1` to `background_jobs`.
2. **`OAuthConnection` (Added)**
   - **Justification:** Required to persist encrypted Gmail OAuth 2.0 access/refresh tokens, expiration timestamps, granted scopes, and connected email identity independently of application auth.
3. **`CampaignAttachment` (Added)**
   - **Justification:** Functional requirement F requires **PDF attachments** in campaigns. Storing attachment metadata (`filename`, `storage_path`, `mime_type`, `size_bytes`, `sha256`) in `campaign_attachments` keeps `campaigns` normalized and allows multiple attachments per campaign.
4. **`AppSetting` (Added)**
   - **Justification:** Stores configurable single-user defaults (exporting country = `"India"`, default target country = `"United States"`, default product context = `"Singing Bowls"`, daily send cap, send delay seconds).
5. **`EmailSuppression` (Added)**
   - **Justification:** Enforces global, cross-campaign suppression for manually suppressed, hard-bounced, and unsubscribed/opted-out email addresses, preserving suppression reason and timestamp even if contacts or companies are archived or removed.
6. **`IdempotencyKey` (Added)**
   - **Justification:** Persists request-level `Idempotency-Key` records for `POST /api/v1/campaigns/{campaign_id}/send` in PostgreSQL so repeated send HTTP requests return the existing `BackgroundJob` result without creating duplicate jobs across restarts, without introducing extra infrastructure.

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    BACKGROUND_JOB ||--o| DISCOVERY_JOB : "tracks"
    DISCOVERY_JOB ||--o{ COMPANY_SOURCE : "produces"
    COMPANY ||--o{ COMPANY_SOURCE : "has provenance"
    COMPANY ||--o{ CONTACT : "employs / lists"
    COMPANY ||--o{ CLASSIFICATION : "classified by AI"
    CONTACT ||--o{ EMAIL_VERIFICATION : "verified by"
    EMAIL_TEMPLATE ||--o{ CAMPAIGN : "used by"
    CAMPAIGN ||--o{ CAMPAIGN_ATTACHMENT : "includes"
    CAMPAIGN ||--o{ CAMPAIGN_RECIPIENT : "targets"
    COMPANY |o--o{ CAMPAIGN_RECIPIENT : "receives (SET NULL)"
    CONTACT |o--o{ CAMPAIGN_RECIPIENT : "addressed to (SET NULL)"
    CAMPAIGN_RECIPIENT ||--o{ EMAIL_LOG : "records attempts"
    CAMPAIGN_RECIPIENT |o--o| EMAIL_SUPPRESSION : "triggers hard bounce"
    OAUTH_CONNECTION ||--o{ EMAIL_LOG : "sent via"
    IDEMPOTENCY_KEY }o--o| BACKGROUND_JOB : "references"
```

---

## 3. Schema Specification

All primary keys use `UUID` (`uuid.uuid4`, `UUID(as_uuid=True)` in PostgreSQL). Timestamps use `TIMESTAMPTZ` in UTC (`created_at`, `updated_at`).

### 3.1 `background_jobs`
Tracks every asynchronous Celery task across discovery, enrichment, validation, classification, and outreach.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `celery_task_id` | `VARCHAR(255)` | `NULL`, `UNIQUE` | Pre-assigned UUID before broker dispatch for deterministic idempotent recovery |
| `dispatched_at` | `TIMESTAMPTZ` | `NULL` | Timestamp when broker dispatch was confirmed; `NULL` triggers crash recovery |
| `job_type` | `VARCHAR(50)` | `NOT NULL` | `places_discovery`, `csv_import`, `website_extraction`, `email_validation`, `ai_classification`, `campaign_send`, `gmail_sync` |
| `status` | `VARCHAR(30)` | `NOT NULL`, default `'pending'` | `pending`, `running`, `completed`, `failed`, `cancelled` |
| `total_items` | `INTEGER` | `NOT NULL`, default `0` | |
| `processed_items` | `INTEGER` | `NOT NULL`, default `0` | |
| `succeeded_items` | `INTEGER` | `NOT NULL`, default `0` | |
| `failed_items` | `INTEGER` | `NOT NULL`, default `0` | |
| `retry_count` | `INTEGER` | `NOT NULL`, default `0` | Task retry attempts on transient errors |
| `current_stage` | `VARCHAR(100)` | `NULL` | Human-readable stage description |
| `parameters` | `JSONB` | `NOT NULL`, default `'{}'` | Input parameters snapshot |
| `error_summary` | `TEXT` | `NULL` | Fatal error or batch summary |
| `error_details` | `JSONB` | `NOT NULL`, default `'[]'` | Bounded per-item/per-row error entries |
| `cancel_requested` | `BOOLEAN` | `NOT NULL`, default `false` | Cooperative cancellation flag |
| `started_at` | `TIMESTAMPTZ` | `NULL` | |
| `completed_at` | `TIMESTAMPTZ` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL` | |

**Indexes:** `(status, created_at DESC)`, `(job_type, created_at DESC)`, `(status, created_at) WHERE dispatched_at IS NULL`.

---

### 3.2 `discovery_jobs`
Stores business discovery search criteria and CSV import metadata (`1:1` with `background_jobs`).

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `background_job_id` | `UUID` | `FK -> background_jobs.id`, `UNIQUE`, `NOT NULL` | |
| `source_type` | `VARCHAR(30)` | `NOT NULL` | `google_places`, `csv_import`, `website_url` |
| `keywords` | `VARCHAR(255)` | `NULL` | e.g., `"Singing Bowls wholesaler"` |
| `target_country` | `VARCHAR(100)` | `NULL` | e.g., `"United States"` |
| `state_region` | `VARCHAR(100)` | `NULL` | e.g., `"California"` |
| `city` | `VARCHAR(100)` | `NULL` | e.g., `"Los Angeles"` |
| `source_filename` | `VARCHAR(255)` | `NULL` | For CSV imports |
| `discovered_count` | `INTEGER` | `NOT NULL`, default `0` | New companies created |
| `duplicate_count` | `INTEGER` | `NOT NULL`, default `0` | Existing companies matched/merged |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL` | |

---

### 3.3 `companies`
Canonical B2B lead entity representing a discovered business.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `name` | `VARCHAR(255)` | `NOT NULL` | Display company name |
| `normalized_name` | `VARCHAR(255)` | `NOT NULL` | Lowercased, punctuation-stripped for deduplication |
| `website_url` | `VARCHAR(500)` | `NULL` | Original URL |
| `root_domain` | `VARCHAR(255)` | `NULL` | Normalized eTLD+1 / host without `www.` (e.g., `acmewellness.com`) |
| `google_place_id` | `VARCHAR(255)` | `NULL` | Official Google Places ID |
| `phone` | `VARCHAR(50)` | `NULL` | Primary business phone |
| `address_line` | `VARCHAR(500)` | `NULL` | Street / formatted address |
| `city` | `VARCHAR(100)` | `NULL` | |
| `state_region` | `VARCHAR(100)` | `NULL` | |
| `postal_code` | `VARCHAR(30)` | `NULL` | |
| `country` | `VARCHAR(100)` | `NOT NULL` | |
| `description` | `TEXT` | `NULL` | Extracted or imported business summary |
| `website_extracted_text` | `TEXT` | `NULL` | Truncated clean text snapshot used for Gemini grounding |
| `website_extracted_at` | `TIMESTAMPTZ` | `NULL` | |
| `lead_status` | `VARCHAR(30)` | `NOT NULL`, default `'new'` | `new`, `enriched`, `qualified`, `contacted`, `replied`, `disqualified`, `archived` |
| `archived_at` | `TIMESTAMPTZ` | `NULL` | Timestamp when archived (normal removal) |
| `is_duplicate` | `BOOLEAN` | `NOT NULL`, default `false` | Flagged potential duplicate if candidate match |
| `merged_into_company_id` | `UUID` | `FK -> companies.id`, `NULL` | Soft merge target if deduplicated manually |
| `notes` | `TEXT` | `NULL` | Operator notes |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL` | |

**Constraints & Indexes:**
- Partial **unique** index on `google_place_id` (`WHERE google_place_id IS NOT NULL AND merged_into_company_id IS NULL`) because a Google Place ID is a strong unique identifier.
- **Non-unique** index on `root_domain` (`WHERE root_domain IS NOT NULL AND merged_into_company_id IS NULL`) — unconditional uniqueness is intentionally omitted so companies sharing a root domain (e.g., franchises or multi-office entities) can coexist as potential duplicates until manually reviewed and merged.
- Composite index on `(normalized_name, city, country)` (`WHERE merged_into_company_id IS NULL`) for potential duplicate candidate detection.
- Composite index on `(country, state_region, city)` and `(lead_status, created_at DESC)`.
- GIN trigram index (`pg_trgm`) on `name` for fast case-insensitive search.

---

### 3.4 `company_sources`
Tracks every discovery/enrichment provenance event for a `Company`.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `company_id` | `UUID` | `FK -> companies.id ON DELETE CASCADE`, `NOT NULL` | |
| `discovery_job_id` | `UUID` | `FK -> discovery_jobs.id ON DELETE SET NULL`, `NULL` | |
| `source_type` | `VARCHAR(30)` | `NOT NULL` | `google_places`, `website_crawl`, `csv_import`, `manual` |
| `external_id` | `VARCHAR(255)` | `NULL` | e.g., Google `place_id` or CSV row identifier |
| `source_url` | `VARCHAR(500)` | `NULL` | Page URL crawled or Places reference |
| `raw_payload` | `JSONB` | `NOT NULL`, default `'{}'` | Raw extracted fields / API attributes |
| `collected_at` | `TIMESTAMPTZ` | `NOT NULL` | |

**Indexes:** `(company_id, collected_at DESC)`, `(source_type, external_id)`.

---

### 3.5 `contacts`
Represents an email/person contact point belonging to a `Company`.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `company_id` | `UUID` | `FK -> companies.id ON DELETE CASCADE`, `NOT NULL` | |
| `full_name` | `VARCHAR(200)` | `NULL` | Contact person if available |
| `role_title` | `VARCHAR(150)` | `NULL` | e.g., `"Purchasing Manager"` |
| `email` | `VARCHAR(320)` | `NULL` | Lowercased email address |
| `phone` | `VARCHAR(50)` | `NULL` | Direct phone if different from company phone |
| `source_type` | `VARCHAR(30)` | `NOT NULL` | `website_crawl`, `csv_import`, `manual` |
| `source_url` | `VARCHAR(500)` | `NULL` | Specific `/contact` page where email was found |
| `is_primary` | `BOOLEAN` | `NOT NULL`, default `false` | Primary contact for outreach |
| `latest_verification_status` | `VARCHAR(40)` | `NOT NULL`, default `'unverified'` | Normalized status for UI/filters: `unverified`, `valid`, `invalid`, `inconclusive` |
| `latest_detailed_verification_status` | `VARCHAR(40)` | `NULL` | Detailed result from latest `EmailVerification` (`invalid_syntax`, `invalid_domain`, `no_mx`, `mx_valid`, `smtp_verified`, `smtp_inconclusive`) |
| `latest_verified_at` | `TIMESTAMPTZ` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL` | |

**Constraints & Indexes:**
- Partial unique index on `(company_id, lower(email))` (`WHERE email IS NOT NULL`) so the same email is never duplicated within one company.
- Index on `(latest_verification_status)` and `(lower(email))`.

---

### 3.6 `email_verifications`
Audit history of email validation checks per `Contact`.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `contact_id` | `UUID` | `FK -> contacts.id ON DELETE CASCADE`, `NOT NULL` | |
| `email_checked` | `VARCHAR(320)` | `NOT NULL` | Snapshot at check time |
| `syntax_valid` | `BOOLEAN` | `NOT NULL` | |
| `domain_valid` | `BOOLEAN` | `NOT NULL` | DNS resolved |
| `mx_found` | `BOOLEAN` | `NOT NULL` | Valid MX records found |
| `mx_hosts` | `JSONB` | `NOT NULL`, default `'[]'` | List of MX hostnames |
| `smtp_checked` | `BOOLEAN` | `NOT NULL`, default `false` | Whether SMTP check was attempted |
| `smtp_status` | `VARCHAR(30)` | `NOT NULL`, default `'not_checked'` | `not_checked`, `accepted`, `rejected`, `inconclusive` |
| `status` | `VARCHAR(40)` | `NOT NULL` | Detailed status: `invalid_syntax`, `invalid_domain`, `no_mx`, `mx_valid`, `smtp_verified`, `smtp_inconclusive` |
| `detail` | `TEXT` | `NULL` | Diagnostic reason (e.g., `"Port 25 blocked / catch-all suspected"`) |
| `verified_at` | `TIMESTAMPTZ` | `NOT NULL` | |

**Indexes:** `(contact_id, verified_at DESC)`, `(status)`.

**Detailed-to-Normalized Status Mapping:**

| Detailed Result (`email_verifications.status`) | Normalized Status (`contacts.latest_verification_status`) | Notes |
| :--- | :--- | :--- |
| `invalid_syntax` | `invalid` | Failed RFC syntax validation |
| `invalid_domain` | `invalid` | Domain failed DNS resolution |
| `no_mx` | `invalid` | Domain has no valid MX records |
| `mx_valid` | `valid` | Syntax + DNS/MX valid (independent of SMTP probing; does **not** guarantee future deliverability) |
| `smtp_verified` | `valid` | Optional SMTP probe accepted (`SMTP_CHECK_ENABLED=false` by default; **not** definitive proof of mailbox existence or future deliverability, as catch-all domains also accept) |
| `smtp_inconclusive` | `inconclusive` | SMTP probe timed out, greylisted, or blocked |
| *(no check performed)* | `unverified` | Initial state prior to validation |

---

### 3.7 `classifications`
Stores Google Gemini AI classification results, supporting evidence, and optional manual overrides.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `company_id` | `UUID` | `FK -> companies.id ON DELETE CASCADE`, `NOT NULL` | |
| `business_type` | `VARCHAR(30)` | `NOT NULL` | `Importer`, `Wholesaler`, `Retailer`, `Distributor`, `Manufacturer`, `Other` |
| `product_relevance` | `VARCHAR(20)` | `NOT NULL` | `High`, `Medium`, `Low` |
| `buyer_potential` | `VARCHAR(30)` | `NOT NULL` | `Potential Buyer`, `Uncertain`, `Not Relevant` |
| `confidence_score` | `NUMERIC(4,3)` | `NULL` | `0.000` to `1.000` |
| `reasoning` | `TEXT` | `NOT NULL` | Concise rationale from Gemini |
| `supporting_evidence` | `JSONB` | `NOT NULL`, default `'[]'` | Array of `{ "excerpt": "...", "source": "..." }` |
| `model_name` | `VARCHAR(100)` | `NOT NULL` | e.g., `gemini-2.5-flash` |
| `prompt_version` | `VARCHAR(30)` | `NOT NULL` | e.g., `v1` |
| `is_current` | `BOOLEAN` | `NOT NULL`, default `true` | Marks active classification for company |
| `is_manual_override` | `BOOLEAN` | `NOT NULL`, default `false` | True if operator edited AI output |
| `classified_at` | `TIMESTAMPTZ` | `NOT NULL` | |

**Constraints & Indexes:**
- Partial unique index on `company_id` (`WHERE is_current = true`) ensuring fast 1:1 lookup of the active classification while preserving historical runs.
- Composite index on `(buyer_potential, product_relevance, business_type) WHERE is_current = true`.

---

### 3.8 `email_templates`
Reusable outreach templates supporting dynamic placeholders (`{{company_name}}`, `{{contact_name}}`, `{{city}}`, `{{country}}`, etc.).

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `name` | `VARCHAR(150)` | `NOT NULL`, `UNIQUE` | |
| `subject_template` | `VARCHAR(300)` | `NOT NULL` | |
| `body_html_template` | `TEXT` | `NOT NULL` | |
| `body_text_template` | `TEXT` | `NOT NULL` | Plain-text fallback |
| `placeholders` | `JSONB` | `NOT NULL`, default `'[]'` | Extracted placeholder keys |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL` | |

---

### 3.9 `campaigns`
Represents an outbound email campaign.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `name` | `VARCHAR(200)` | `NOT NULL` | |
| `template_id` | `UUID` | `FK -> email_templates.id ON DELETE SET NULL`, `NULL` | Source template reference |
| `subject_template` | `VARCHAR(300)` | `NOT NULL` | Snapshot copied at campaign creation so later template edits do not corrupt active campaigns |
| `body_html_template` | `TEXT` | `NOT NULL` | Snapshot |
| `body_text_template` | `TEXT` | `NOT NULL` | Snapshot |
| `status` | `VARCHAR(30)` | `NOT NULL`, default `'draft'` | `draft`, `in_review`, `approved`, `sending`, `paused`, `completed`, `failed` |
| `total_recipients` | `INTEGER` | `NOT NULL`, default `0` | |
| `approved_recipients` | `INTEGER` | `NOT NULL`, default `0` | |
| `sent_count` | `INTEGER` | `NOT NULL`, default `0` | |
| `failed_count` | `INTEGER` | `NOT NULL`, default `0` | |
| `delivery_unknown_count` | `INTEGER` | `NOT NULL`, default `0` | Ambiguous Gmail submissions awaiting manual reconciliation |
| `bounced_count` | `INTEGER` | `NOT NULL`, default `0` | |
| `replied_count` | `INTEGER` | `NOT NULL`, default `0` | |
| `started_at` | `TIMESTAMPTZ` | `NULL` | |
| `completed_at` | `TIMESTAMPTZ` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL` | |

---

### 3.10 `campaign_attachments`
PDF files attached to a campaign (e.g., export product catalog).

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `campaign_id` | `UUID` | `FK -> campaigns.id ON DELETE CASCADE`, `NOT NULL` | |
| `original_filename` | `VARCHAR(255)` | `NOT NULL` | |
| `storage_path` | `VARCHAR(500)` | `NOT NULL` | Path inside mounted volume |
| `mime_type` | `VARCHAR(100)` | `NOT NULL`, default `'application/pdf'` | Validated as `application/pdf` |
| `size_bytes` | `INTEGER` | `NOT NULL` | Bounded (e.g., <= 10 MB per Gmail limits) |
| `sha256` | `VARCHAR(64)` | `NOT NULL` | Integrity verification |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL` | |

---

### 3.11 `campaign_recipients`
Per-recipient campaign item supporting **manual review before sending** and delivery tracking.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `campaign_id` | `UUID` | `FK -> campaigns.id ON DELETE CASCADE`, `NOT NULL` | |
| `company_id` | `UUID` | `FK -> companies.id ON DELETE SET NULL`, `NULL` | Nullable on destructive delete to preserve outreach history |
| `contact_id` | `UUID` | `FK -> contacts.id ON DELETE SET NULL`, `NULL` | Nullable on destructive delete to preserve outreach history |
| `company_name` | `VARCHAR(255)` | `NOT NULL` | Snapshot of company name at campaign creation |
| `recipient_email` | `VARCHAR(320)` | `NOT NULL` | Snapshot of contact email |
| `rendered_subject` | `VARCHAR(300)` | `NOT NULL` | Rendered for operator review & editable override |
| `rendered_body_html` | `TEXT` | `NOT NULL` | Rendered HTML preview |
| `rendered_body_text` | `TEXT` | `NOT NULL` | Rendered plain text |
| `review_status` | `VARCHAR(30)` | `NOT NULL`, default `'pending_review'` | `pending_review`, `approved`, `excluded` |
| `send_status` | `VARCHAR(30)` | `NOT NULL`, default `'pending'` | `pending`, `queued`, `sending`, `sent`, `failed`, `bounced`, `replied`, `skipped`, `delivery_unknown` |
| `attempt_count` | `INTEGER` | `NOT NULL`, default `0` | Total send attempts started (`queued` -> `sending`) |
| `max_attempts` | `INTEGER` | `NOT NULL`, default `3` | Retry ceiling; bumped on manual `allow_retry` if exhausted |
| `retry_eligible` | `BOOLEAN` | `NOT NULL`, default `false` | `true` for transient pre-acceptance failures below `max_attempts` or operator-approved `allow_retry`; `false` for exhausted failures and `delivery_unknown` |
| `outbound_rfc_message_id` | `VARCHAR(255)` | `NULL` | Deterministic outbound RFC `Message-ID` / correlation ID for `delivery_unknown` lookup |
| `gmail_message_id` | `VARCHAR(255)` | `NULL` | Returned by Gmail API on send |
| `gmail_thread_id` | `VARCHAR(255)` | `NULL` | Used for reply/bounce polling |
| `sent_at` | `TIMESTAMPTZ` | `NULL` | |
| `bounced_at` | `TIMESTAMPTZ` | `NULL` | |
| `replied_at` | `TIMESTAMPTZ` | `NULL` | |
| `last_error` | `TEXT` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL` | |

**Constraints & Indexes:**
- Unique index on `(campaign_id, lower(recipient_email))` preventing duplicate outreach to the same email within one campaign even if `contact_id` becomes `NULL`.
- Partial unique index on `(campaign_id, contact_id) WHERE contact_id IS NOT NULL`.
- Index on `(campaign_id, review_status, send_status)`, `(gmail_thread_id)`.

---

### 3.12 `email_logs`
Immutable audit trail of outbound sending attempts and detected delivery/bounce/reply events.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `campaign_recipient_id` | `UUID` | `FK -> campaign_recipients.id ON DELETE CASCADE`, `NOT NULL` | |
| `oauth_connection_id` | `UUID` | `FK -> oauth_connections.id ON DELETE SET NULL`, `NULL` | Gmail account used |
| `event_type` | `VARCHAR(30)` | `NOT NULL` | `send_attempt`, `sent`, `send_failed`, `delivery_unknown`, `reconciled_sent`, `reconciled_not_sent`, `suppressed_skipped`, `bounced`, `replied` |
| `gmail_message_id` | `VARCHAR(255)` | `NULL` | |
| `gmail_thread_id` | `VARCHAR(255)` | `NULL` | |
| `error_code` | `VARCHAR(100)` | `NULL` | |
| `error_detail` | `TEXT` | `NULL` | |
| `metadata` | `JSONB` | `NOT NULL`, default `'{}'` | Raw DSN snippet or reply headers |
| `occurred_at` | `TIMESTAMPTZ` | `NOT NULL` | |

**Indexes:** `(campaign_recipient_id, occurred_at DESC)`, `(event_type, occurred_at DESC)`.

---

### 3.13 `oauth_connections`
Stores encrypted Gmail OAuth 2.0 credentials for the single operator.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `provider` | `VARCHAR(30)` | `NOT NULL`, `UNIQUE`, default `'gmail'` | Extensible if needed, unique per provider in single-user mode |
| `account_email` | `VARCHAR(320)` | `NOT NULL` | Connected Gmail address |
| `scopes` | `JSONB` | `NOT NULL`, default `'[]'` | Granted OAuth scopes |
| `encrypted_access_token` | `TEXT` | `NOT NULL` | Fernet-encrypted |
| `encrypted_refresh_token` | `TEXT` | `NULL` | Fernet-encrypted |
| `token_expires_at` | `TIMESTAMPTZ` | `NULL` | |
| `status` | `VARCHAR(30)` | `NOT NULL`, default `'connected'` | `connected`, `reauth_required`, `disconnected` |
| `last_synced_at` | `TIMESTAMPTZ` | `NULL` | Last bounce/reply poll |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL` | |

---

### 3.14 `app_settings`
Singleton configuration row (`id = 1`) for single-user exporter defaults and operational guardrails.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PK`, `CHECK (id = 1)` | Enforces single-row singleton |
| `exporter_name` | `VARCHAR(200)` | `NOT NULL`, default `''` | Used in templates / AI context |
| `exporting_country` | `VARCHAR(100)` | `NOT NULL`, default `'India'` | |
| `default_target_country` | `VARCHAR(100)` | `NOT NULL`, default `'United States'` | |
| `default_product_name` | `VARCHAR(150)` | `NOT NULL`, default `'Singing Bowls'` | |
| `default_product_description` | `TEXT` | `NOT NULL`, default `''` | Grounding context for Gemini |
| `daily_send_limit` | `INTEGER` | `NOT NULL`, default `100` | Conservative default below Gmail caps |
| `send_delay_seconds` | `INTEGER` | `NOT NULL`, default `10` | Delay between outbound emails |
| `smtp_check_enabled` | `BOOLEAN` | `NOT NULL`, default `false` | Optional SMTP probe toggle |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL` | |

---

### 3.15 `email_suppressions`
Global cross-campaign suppression list preventing outreach to manually suppressed, hard-bounced, or unsubscribed addresses.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `email` | `VARCHAR(320)` | `NOT NULL` | Stored lowercased |
| `reason` | `VARCHAR(30)` | `NOT NULL` | `manual`, `hard_bounce`, `unsubscribe` |
| `source` | `VARCHAR(50)` | `NOT NULL` | `operator`, `gmail_dsn`, `reply_opt_out` |
| `campaign_recipient_id` | `UUID` | `FK -> campaign_recipients.id ON DELETE SET NULL`, `NULL` | Originating campaign recipient if bounce/opt-out |
| `notes` | `TEXT` | `NULL` | Operator explanation or DSN summary |
| `suppressed_at` | `TIMESTAMPTZ` | `NOT NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL` | |

**Constraints & Indexes:**
- Unique functional index on `lower(email)`.
- Index on `(reason, suppressed_at DESC)`.

---

### 3.16 `idempotency_keys`
Persists request-level idempotency state in PostgreSQL for campaign-send requests (and future mutating job triggers if needed), surviving process restarts.

| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `UUID` | `PK` | |
| `operation` | `VARCHAR(100)` | `NOT NULL` | e.g., `'campaign_send'` |
| `idempotency_key` | `VARCHAR(128)` | `NOT NULL` | Client-supplied `Idempotency-Key` header |
| `resource_id` | `UUID` | `NOT NULL` | Target resource ID (e.g., `campaign_id`) |
| `request_hash` | `VARCHAR(64)` | `NOT NULL` | SHA-256 of canonical request parameters |
| `status` | `VARCHAR(20)` | `NOT NULL`, default `'in_progress'` | `in_progress`, `completed`, `failed` (`in_progress` protected by 30s dispatch lease + crash recovery via linked `background_job_id`) |
| `response_status_code` | `INTEGER` | `NULL` | Cached HTTP status (e.g., `202`) |
| `response_body` | `JSONB` | `NULL` | Cached response payload |
| `background_job_id` | `UUID` | `FK -> background_jobs.id ON DELETE SET NULL`, `NULL` | Associated enqueued job |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL` | |
| `expires_at` | `TIMESTAMPTZ` | `NOT NULL` | Retention window (e.g., 24 hours) |

**Constraints & Indexes:**
- Unique constraint on `(operation, idempotency_key)`.
- Index on `(expires_at)`.

---

## 4. Deduplication, Merge & Deletion Rules

### 4.1 Deduplication Matching Semantics

| Matching Criteria | Classification | System Behavior |
| :--- | :--- | :--- |
| Same normalized `google_place_id` | **Strong duplicate match** | Automatically matched to existing company during Places discovery (adds `CompanySource` provenance without creating a duplicate row). |
| Same `root_domain` | **Potential duplicate** | **Never auto-merged.** Stored separately and surfaced in `GET /api/v1/leads/duplicates` for manual review. |
| Same `(normalized_name, city, country)` | **Potential duplicate** | Surfaced in duplicate review queue. |
| Multiple matching signals (e.g., `root_domain` + `(normalized_name, city, country)`) | **Higher-confidence duplicate candidate** | Ranked higher (`confidence = high`) in duplicate review queue for manual merge. |

### 4.2 Manual Merge & Conflict Resolution

When merging `duplicate_company_ids` into `primary_company_id` via `POST /api/v1/leads/merge`:
1. **Conflicting Scalar Company Fields:** Non-empty values on `primary_company` take precedence by default; blank/null fields on `primary_company` are backfilled from duplicates (`coalesce` in selected order); explicit `field_overrides` in the merge request take highest priority. Non-empty `notes` are concatenated with attribution.
2. **Contacts:** Re-linked to `primary_company_id`; if identical `lower(email)` already exists on `primary_company`, the duplicate contact's non-empty `full_name`/`role_title`/`phone` are coalesced and `EmailVerification` records are preserved on the surviving contact.
3. **Company Sources & Classifications:** `company_sources` are re-linked to `primary_company_id`. Duplicate `classifications` are re-linked with `is_current = false` so `primary_company` maintains at most one active classification.
4. **Campaign History:** `campaign_recipients` are re-linked to `primary_company_id` (if a campaign already targeted the same email under `primary_company`, existing outreach history is preserved without violating unique constraints).
5. **Absorbed Record State:** Merged source companies remain in `companies` with `is_duplicate = true`, `merged_into_company_id = primary_company_id`, and `lead_status = 'archived'` (`archived_at = now()`).

### 4.3 Archival vs. Permanent Deletion & Cascade Matrix

- **Normal Removal (Archival):** `POST /api/v1/leads/{company_id}/archive` (or `PATCH` `lead_status='archived'`) sets `lead_status='archived'` and `archived_at=now()`. Excluded from default active listings; reversible.
- **Permanent Deletion (Explicit Destructive Operation):** `DELETE /api/v1/leads/{company_id}?confirm=true`:
  - Blocked with `409 Conflict` (`COMPANY_HAS_OUTREACH_HISTORY`) if any `campaign_recipients` or `email_logs` exist for the company (directing the operator to archive instead).
  - Defense-in-depth foreign key policy if permanent deletion executes:
    - `company_sources`, `classifications`, `contacts`, and `email_verifications`: `ON DELETE CASCADE`.
    - `campaign_recipients.company_id` and `campaign_recipients.contact_id`: `ON DELETE SET NULL` (preserving `company_name`, `recipient_email`, and linked `email_logs` intact).
