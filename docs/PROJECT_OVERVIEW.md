# CaptureGrid — Project Overview

> **Document Status:** Phase 0 — Frozen Implementation Specification (Approved)  
> **Implementation Progress:** Phase 1 Complete (Foundation, Auth, Jobs & Shell); Phases 2–6 Planned  
> **Scope:** Business context, functional & non-functional requirements, external integration constraints, and confirmed requirements vs. approved design decisions.

---

## 1. Executive Summary

**CaptureGrid** is a single-user B2B lead generation and export marketing platform built for an Indian exporter seeking international buyers. The platform streamlines the full export prospecting workflow:

1. **Discover** prospective international businesses via official APIs, permitted website extraction, or CSV imports.
2. **Organize & Deduplicate** company profiles and contact records.
3. **Validate** business email addresses (syntax, domain/MX, and conditional SMTP checks).
4. **Classify** buyers using Google Gemini AI into business types, product relevance, and buyer potential with stored supporting evidence.
5. **Run Outreach Campaigns** using customizable templates, dynamic placeholders, PDF attachments, mandatory manual review before dispatch, and Gmail API OAuth 2.0 sending.
6. **Track Results** across discovery, validation, classification, outreach volume, and available bounce/reply signals.

---

## 2. Initial Business Scenario & Extensibility

### Confirmed Initial Scenario
- **Exporting Country:** India
- **Target Country:** United States
- **Example Product:** Singing Bowls
- **Target Buyer Profiles:** Importers, wholesalers, retailers, distributors, wellness stores, and home decor businesses.

### Multi-Product & Multi-Country Extensibility
While the initial workflow is tailored around exporting Singing Bowls from India to the United States, the data model and discovery/classification prompts are parameterized by:
- **Exporting Profile:** Exporter country, company/brand context, product catalog, and value proposition.
- **Target Market Criteria:** Target country, state/region, city, and product/buyer keywords.

This allows the operator to reuse the same platform for other export products (e.g., brass handicrafts, essential oils, textiles) and other destination markets without schema rewrites.

---

## 3. Confirmed Requirements vs. Approved Design Decisions

To maintain strict traceability during implementation, this specification separates **Confirmed Requirements** (mandated by the project brief and `AGENTS.md`) from **Approved Design Decisions** (reviewed and frozen during Phase 0).

| Area | Confirmed Requirements | Approved Design Decisions |
| :--- | :--- | :--- |
| **Tenancy & Auth** | Single-user demonstration app; no multi-tenancy, no RBAC, no public registration. | `AUTH_MODE=single_user` default (`disabled` permitted only in local dev, rejected in production); HTTP-only JWT cookies (`Secure` in prod), Redis `jti` logout revocation, Double-Submit CSRF protection, explicit CORS origins with credentials, and hashed operator password (`ADMIN_PASSWORD_HASH`). |
| **Architecture** | Modular monolith (`frontend`, `backend`, `infrastructure`, `docs`); no microservices; no MongoDB. | FastAPI modular monolith with `Router -> Service -> Repository` layers and `Protocol`-based provider interfaces; PostgreSQL + Redis + Celery. |
| **Discovery** | Google Places API, company websites (HTTPX + BeautifulSoup), and CSV imports; filter by product/business keywords, country, state/region, city. | Normalize all sources into unified `Company` and `Contact` tables while retaining per-source provenance and raw payloads in `CompanySource`; enforce configurable CSV and website crawl resource limits. |
| **Deduplication** | Duplicate detection and source tracking across leads. | Same normalized `google_place_id` is a strong match; same `root_domain` or `(normalized_name, city, country)` are flagged as potential duplicates (no auto-merge solely on root domain), with manual review and merge preserving contacts, sources, and outreach history. |
| **Email Validation** | Syntax, domain, and mail server checks where possible; timestamps and status; never claim mailbox existence is always verifiable. | 3-stage pipeline: independent RFC syntax + DNS A/MX lookup (`dnspython`), plus optional SMTP `RCPT TO` probe (`SMTP_CHECK_ENABLED=false` by default). Detailed results (`invalid_syntax`, `invalid_domain`, `no_mx`, `mx_valid`, `smtp_verified`, `smtp_inconclusive`) map to normalized UI statuses (`invalid`, `valid`, `inconclusive`, plus `unverified`). |
| **AI Classification** | Google Gemini classification for Business Type, Product Relevance, and Buyer Potential, storing results and evidence. | Structured JSON output via Gemini API grounded on extracted website text and business metadata; Pydantic validation + verbatim evidence snippets + manual override flag. |
| **Outreach & Gmail** | Templates, dynamic placeholders, lead selection, PDF attachments, manual review before sending, sending history, bounce/reply status where available, Gmail OAuth 2.0. | Mandatory per-recipient `approved` gate, global `email_suppressions` checks (at selection and immediately before send), PostgreSQL-backed request-level `Idempotency-Key` on campaign sends, `delivery_unknown` + manual reconciliation for ambiguous Gmail timeouts (prioritizing duplicate prevention over exactly-once claims), encrypted OAuth tokens at rest, and periodic Celery Beat polling of Gmail threads/DSN bounces (when read scope is granted). |
| **Infrastructure** | PostgreSQL, Redis, Celery, Docker Compose, Alembic migrations. | Separate `api`, `worker`, `beat`, `postgres`, `redis`, and `frontend` services in Docker Compose; rename existing empty `intrastructure/` folder to `infrastructure/` in Phase 1. |

---

## 4. Functional Requirements Summary

### A. Business Discovery
- Trigger discovery jobs by **product/business keywords**, **target country**, **state/region**, and **city**.
- Support three discovery/ingestion channels:
  1. **Google Places API** text search + place details retrieval.
  2. **Permitted Company Website Extraction** using `HTTPX` and `BeautifulSoup` (respecting `robots.txt` and per-domain rate limits).
  3. **CSV Import** with column mapping validation for externally prepared lead lists.

### B. Data Extraction
Extract and structure:
- Company name
- Website URL (and normalized domain)
- Business address (street, city, state/region, postal code, country)
- Phone number
- Public business email(s)
- Business description / summary
- Contact person name (and role/title if publicly listed)
- Source of information (channel, URL/external ID, timestamp)

### C. Lead Management
- Paginated, searchable, and filterable lead table (by status, country, state, city, business type, product relevance, buyer potential, email validation status, source).
- Detailed lead view showing company profile, contacts, source provenance, email verification history, AI classification with evidence, and outreach history.
- Lead lifecycle status management (e.g., `new`, `enriched`, `qualified`, `contacted`, `replied`, `disqualified`, `archived`).
- Normal lead removal uses **archival** (`archived` status); permanent deletion is an explicit destructive operation that preserves historical campaign recipients and email logs.
- Duplicate detection and manual merge resolution without auto-merging companies solely on root-domain matches.

### D. Email Validation
- **Syntax validation:** RFC-compliant format verification.
- **Domain validation:** DNS resolution and MX record lookup.
- **Mail server checks (where possible):** Optional SMTP handshake (`HELO`/`MAIL FROM`/`RCPT TO`) without sending email (`SMTP_CHECK_ENABLED=false` by default; syntax and DNS/MX checks run independently and can be used without SMTP probing).
- **Status & timestamps:** Record detailed verification outcomes (`invalid_syntax`, `invalid_domain`, `no_mx`, `mx_valid`, `smtp_verified`, `smtp_inconclusive`) mapped to normalized UI/filter statuses (`invalid`, `valid`, `inconclusive`, plus `unverified` before checks run) and `verified_at` timestamps.
- **Explicit limitation:** Mailbox existence cannot always be verified (due to catch-all servers, greylisting, anti-enumeration policies, or blocked outbound port 25). **SMTP results must never be presented as definitive proof that a mailbox exists or can receive email, and neither `mx_valid` nor `smtp_verified` guarantees future email deliverability.**

### E. AI Classification (Google Gemini)
Classify each business across three required dimensions:
- **Business Type:** `Importer`, `Wholesaler`, `Retailer`, `Distributor`, `Manufacturer`, `Other`
- **Product Relevance:** `High`, `Medium`, `Low`
- **Buyer Potential:** `Potential Buyer`, `Uncertain`, `Not Relevant`

Persist the structured classification, rationale, model metadata, timestamp, and **supporting evidence** (excerpts from website text or business metadata).

### F. Campaign Management & G. Gmail Integration
- Create and manage reusable email templates with dynamic placeholders (e.g., `{{company_name}}`, `{{contact_name}}`, `{{city}}`, `{{product_name}}`).
- Select leads via filters or explicit selection, attach PDF files (e.g., product catalog), and generate personalized campaign drafts.
- **Manual Review Gate:** Operator must inspect rendered recipient previews and explicitly approve recipients before sending begins.
- **Global Email Suppression:** Enforce cross-campaign suppression for manually suppressed, hard-bounced, and unsubscribed/opted-out email addresses at recipient selection and immediately prior to sending.
- Send emails via **Gmail API (OAuth 2.0)** using background workers with request-level send idempotency, daily send caps, rate throttling, and explicit `delivery_unknown` + manual reconciliation for ambiguous network failures.
- **Exactly-Once Limitation:** CaptureGrid cannot guarantee exactly-once email delivery across its PostgreSQL database and the external Gmail API; the system prioritizes avoiding accidental duplicate sends by holding ambiguous outcomes for manual reconciliation instead of blindly auto-retrying.
- Maintain immutable sending logs and poll for available **bounce** and **reply** statuses.

### H. Reporting
Provide dashboard metrics for:
- Total discovered businesses
- Total contacts
- Valid emails (and breakdown by verification stage)
- Invalid emails
- Classified leads (broken down by business type, relevance, buyer potential)
- Campaigns created
- Emails sent
- Delivery failures / bounces (where available)

---

## 5. End-to-End Business Workflow

```mermaid
flowchart LR
    A["1. Discovery<br/>(Google Places / CSV)"] --> B["2. Deduplication &<br/>Lead Storage"]
    B --> C["3. Website Extraction<br/>(HTTPX + BeautifulSoup)"]
    C --> D["4. Email Validation<br/>(Syntax / DNS-MX / SMTP)"]
    C --> E["5. AI Classification<br/>(Google Gemini + Evidence)"]
    D --> F["6. Lead Qualification &<br/>Campaign Selection"]
    E --> F
    F --> G["7. Template Rendering &<br/>PDF Attachment"]
    G --> H["8. Manual Review<br/>& Approval Gate"]
    H --> I["9. Throttled Send<br/>(Celery + Gmail OAuth)"]
    I --> J["10. History, Reply/Bounce<br/>Sync & Reporting"]
```

---

## 6. External API Capabilities, Limitations & Required Credentials

| Integration | Required Credentials / Env Vars | Supported Capabilities | Known Limitations & Constraints |
| :--- | :--- | :--- | :--- |
| **Google Places API** | `GOOGLE_PLACES_API_KEY` | Text Search (`places:searchText`) and Place Details (`places/{id}`) returning name, formatted address, phone, website URI, place types, and business status. | **Does not return email addresses or contact persons.** Pagination is typically capped (~60 results per query across 3 pages). Strict billing per FieldMask tier and quota limits. Unauthorized Maps scraping is strictly prohibited. |
| **Permitted Website Extraction (`HTTPX` + `BeautifulSoup`)** | None (public HTTP/HTTPS) | Fetches public HTML pages (homepage, `/contact`, `/about`), parses `mailto:` links, text emails, phones, `<meta>` descriptions, and Schema.org JSON-LD. | Static HTML only—JavaScript-rendered SPAs may yield minimal text. Must honor `robots.txt`, timeouts, and per-domain rate limits. Sites with contact-form-only pages or WAF/anti-bot blocks cannot and must not be bypassed. |
| **Email Validation (`dnspython` / SMTP)** | Optional `SMTP_CHECK_ENABLED=false` (default), `SMTP_HELO_DOMAIN` | RFC syntax validation and DNS MX/A record resolution (independent of SMTP), plus optional operator-enabled SMTP `RCPT TO` check. | **Cannot guarantee mailbox existence or future deliverability.** Catch-all domains report valid for any address; many providers block/greylist probes or disable `VRFY`/`RCPT TO`; cloud/ISP networks often block outbound TCP port 25, so SMTP probing is disabled by default. |
| **Google Gemini API** | `GEMINI_API_KEY`, `GEMINI_MODEL` | Structured JSON classification of business type, relevance, and buyer potential with evidence extraction from provided text. | Subject to API rate limits (RPM/TPM), token limits, latency, and potential model misclassifications. Requires concise context truncation, Pydantic schema validation, and stored evidence for human auditability. |
| **Gmail API (OAuth 2.0)** | `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI`, `TOKEN_ENCRYPTION_KEY` | OAuth 2.0 Authorization Code flow, sending MIME emails with PDF attachments via `users.messages.send`, returning `message_id` and `thread_id`, and optional polling for replies/DSN bounces. | Daily/per-minute Gmail send quotas (~500/day consumer Gmail, ~2,000/day Google Workspace). Apps in Google OAuth "Testing" status expire refresh tokens after 7 days and restrict to listed test users. Instant bounce webhooks require Cloud Pub/Sub; local setups rely on periodic polling (requires `gmail.readonly` or `gmail.metadata` scope in addition to `gmail.send`). |

---

## 7. Non-Functional Requirements

- **Single-User Simplicity:** Zero multi-tenant isolation overhead, RBAC tables, or public signup flows.
- **Security:** Environment-based secrets, hashed operator password (`ADMIN_PASSWORD_HASH`), encrypted OAuth tokens at rest, HTTP-only `Secure` cookies, CSRF protection on state-changing routes, explicit CORS origins with credentials, and `.gitignore` protections for `.env`.
- **Resource & Input Guardrails:** Configurable limits on CSV uploads (max size, row cap, UTF-8/fallback decoding, per-row errors) and website extraction (max pages, timeout, max response size, per-domain rate limit, `robots.txt` compliance).
- **Reliability & Asynchronous Processing:** Long-running external I/O (Places queries, website crawling, DNS/SMTP validation, Gemini calls, batch email dispatch) runs in Celery workers with retries and progress tracking.
- **Observability:** Structured logging with correlation/request IDs, explicit error envelopes, and persistent job failure details.
- **Maintainability & Testing:** TypeScript strict mode on frontend, full Python type hints + Pydantic v2 on backend, Alembic schema migrations, and automated unit + integration test suites using provider mocks.
