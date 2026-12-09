# Frontend–Backend Contract — Hackathon Tracker

> **Status**: Milestone 3 deterministic 4-state eligibility engine, extended private student/college profile, confidence/evidence contract, and owner eligibility endpoint synced (from Milestone 2)  
> **Evidence Standard**: Every claim in this document is explicitly labeled by source:
> - **Verified from source code** — directly inspected in repository files.
> - **Reported by existing documentation** — stated in `README.md`, `.env.example`, `render.yaml`, or `frontend_survey.md`.
> - **Inferred** — logical consequence of verified source code.
> - **Unknown or requiring investigation** — not directly observable without running commands or inspecting unenumerated files.

---

## 1. Document Purpose, Evidence Standard & Architecture Overview

### 1.1 Purpose
This document is the single source of truth for all HTTP routes, authentication/session rules, request/response schemas, enum values, error envelopes, frontend-to-backend mappings, and known contract drift between the **Next.js 15 App Router BFF/Frontend** (`app/frontend/`) and the **FastAPI Backend** (`app/backend/`).

### 1.2 Request & Proxy Flow (`Verified from source code`)
```text
Browser (React 19 Client Components)
  │
  ├── Auth routes ──▶ Next.js Route Handlers (/api/auth/{login,logout,status})
  │                     └─ Signs/verifies HttpOnly `owner_session` cookie (HMAC-SHA256)
  │
  └── API calls   ──▶ Next.js BFF Proxy (/api/proxy/[...path])
                        ├─ Public GET allowlist -> forwards without secret
                        ├─ Owner-protected      -> verifies `owner_session`, injects `X-Owner-Key`
                        ▼
                     FastAPI Backend (${BACKEND_URL}/api/v1/*)
                        ├─ SecurityHeadersMiddleware + CORSMiddleware
                        ├─ Global exception handlers (core/errors.py)
                        ├─ verify_owner_api_key (core/security.py) on protected routers
                        ▼
                     Service Layer -> SQLAlchemy 2.0 ORM -> PostgreSQL / SQLite
```

- **FastAPI Router Mounting** (`app/backend/src/hackathon_tracker/main.py:77`, `api/__init__.py:7-8`, `api/v1/__init__.py:13-21`):
  - `GET /` is mounted directly on `FastAPI` (`main.py:80`).
  - All versioned API routers are mounted under `/api/v1`: `health`, `sources`, `hackathons`, `preferences`, `recommendations`, `notifications`, `owner`.
- **Next.js Client Wrapper** (`app/frontend/src/lib/api.ts:144-165`):
  - All frontend API calls go through `proxyFetch('/...')` targeting `/api/proxy/...` (the browser never calls `BACKEND_URL` directly and never accesses `OWNER_API_KEY`).

### 1.3 Backend Ownership of Business Logic (`Verified from source code`)
All domain rules, normalization, eligibility, scoring, and scheduling live exclusively in `app/backend/`. The frontend is a presentation/BFF layer and must not re-implement or override these rules:

| Domain | Backend Owner & File | Verified Behavior |
|---|---|---|
| **Deterministic Eligibility** | `EligibilityService.evaluate` (`services/eligibility_service.py`) | Evaluates registration status/deadline (requires `is_timezone_known=True` when deadline is set), participation mode, and 11 deterministic rule dimensions (Indian colleges & aliases, institution category, degree union matching, branch, academic/graduation year, student/professional status, Indian residency/country, age, team size without Bug 5/5B false unknowns or fabricated defaults, cross-college rules, and solo/team rules) plus subjective/ambiguous clauses. Produces `eligible`, `ineligible`, `unknown`, or `requires_manual_verification`, along with `confidence_level` (`high`/`medium`/`low`/`none`), `confidence_score` (`0.0..1.0`), and structured `evidence`. Missing hackathon info is never treated as a restriction. |
| **Timezone Normalization** | `ISTTimezoneEngine.normalize`, `to_ist`, `format_ist_iso` (`ingestion/timezones/ist_timezone.py`), `Normalizer.normalize_stages` (`ingestion/normalization/normalizer.py`) | Converts explicit IST (`Asia/Kolkata`, `+05:30`), Unix epochs, or explicit offsets/IANA zones (`EST`/`PST`/`CET`/`JST`/`SGT`, etc.) to UTC with `confidence` (`1.0` explicit, `0.85` IANA). Guarantees IST for `devfolio`/`hack2skill` or explicit `source_timezone` when a time-of-day is present. Date-only strings without explicit offset and Unstop naive strings (even when `is_india_verified=True`) return `(None, False)` and preserve raw strings in `raw_dates` / `HackathonStage.raw_date_string`. Computes `Asia/Kolkata` (`+05:30`) display ISO strings only when `is_timezone_known=True`. |
| **Prize Parsing** | `IndianPrizeParser.parse` (`ingestion/currency/prize_parser.py:85-271`), `Normalizer.parse_prize_amount` (`ingestion/normalization/normalizer.py:570-589`) | Uses `Decimal` to parse INR (`₹`, `Rs.`, `INR`, `Lakhs`, `Crores`), USD (`$`, `k`), EUR (`€`), and excludes false-prize patterns (fees, participant counts, days left). Converts INR to `estimated_usd` using `DEFAULT_INR_PER_USD = 85.0` (`CONVERSION_DATE = "2026-11-30"`). |
| **Geo Classification** | `IndianGeoClassifier.classify` (`ingestion/geo/india_geo.py:154-334`) | Tiers evidence (`STRONG`, `MEDIUM`, `WEAK`, `NONE`) to distinguish `INDIA_BASED`, `INDIA_ACCESSIBLE`, and `UNKNOWN`. Never assigns `country = "India"` from weak mentions alone. `IngestionOrchestrator.run` (`ingestion/orchestrator.py`) retains both `INDIA_BASED` and `INDIA_ACCESSIBLE` events (plus existing duplicate updates), skipping only new `UNKNOWN` non-India events. `DiscoveryService.get_filter_options` (`services/discovery_service.py`) always includes `"India"` in `countries`. |
| **Recommendation Scoring** | `MatchingService.calculate_score` & `refresh_recommendations` (`services/matching_service.py`), `BaseAIProvider` & `validate_explanation_preserves_eligibility` (`services/ai_provider.py`) | Deterministic weighted score (`0.0`–`1.0`): `0.30 * theme_similarity + 0.30 * tech_similarity + 0.15 * mode_location + 0.15 * education_team + 0.10 * deadline_freshness` (`SCORING_VERSION = "v1"`). Eligibility is evaluated separately and never overridden by score. AI (`OpenAIProvider` with `FallbackAIProvider`) generates text explanations only and is post-validated by `validate_explanation_preserves_eligibility` so AI output cannot contradict deterministic `EligibilityStatus`. |
| **Notification Scheduling & Delivery** | `NotificationService` (`services/notification_service.py`), `FollowService` (`services/follow_service.py:25-147`), `HackathonWorker` (`worker.py:44-306`) | Schedules `deadline_7d`, `deadline_3d`, `deadline_1d` reminders ONLY when `email_enabled=True`, `is_hackathon_deadline_safe(h)` is True (`is_timezone_known=True` and `registration_deadline` non-null), and `now_utc <= deadline`. Stage-level safety helpers (`resolve_stage_deadline_utc`, `is_stage_deadline_safe`, `get_schedulable_stage_deadlines`) block unverified stage deadlines. Re-checks `is_hackathon_deadline_safe` at dispatch time (cancelling unsafe pending notifications instead of sending). Deduplicates via DB `UniqueConstraint("user_id", "hackathon_id", "notification_type")`. Dispatches via `ResendEmailProvider` or `ConsoleEmailProvider` (up to 3 attempts before marking `failed`). |

---

## 2. Authentication, Session & BFF Security Contract

### 2.1 Owner Session Cookie (`app/frontend/src/lib/auth.ts`, `Verified from source code`)
- **Cookie Name**: `owner_session` (`login/route.ts:23`, `logout/route.ts:9`, `status/route.ts:5`, `proxy/[...path]/route.ts:70`).
- **Cookie Attributes** (`login/route.ts:23-29`):
  - `httpOnly: true`
  - `secure: process.env.NODE_ENV === 'production'`
  - `sameSite: 'lax'`
  - `path: '/'`
  - `maxAge: 604800` (7 days)
- **Token Format** (`auth.ts:10-16`): `<timestamp_hex>.<signature_hex>`
  - `timestamp_hex`: `Math.floor(Date.now() / 1000).toString(16)`
  - `signature_hex`: `HMAC-SHA256` hex digest of `owner:${timestamp_hex}` keyed with `OWNER_API_KEY`.
- **Verification Rules** (`auth.ts:22-52`):
  - Rejects missing/malformed tokens (`parts.length !== 2` or `isNaN(timestamp)`).
  - Enforces `SESSION_TTL_SECONDS = 7 * 24 * 3600` and rejects future timestamps `timestamp > now + 60`.
  - Uses `crypto.timingSafeEqual` for both HMAC signature verification (`auth.ts:51`) and login key comparison (`auth.ts:62`).

### 2.2 Next.js BFF Auth Endpoints (`Verified from source code`)
| Endpoint | File | Request | Response |
|---|---|---|---|
| `POST /api/auth/login` | `app/frontend/src/app/api/auth/login/route.ts:4-38` | JSON `{ "apiKey": string }` | `200` `{ "success": true, "message": "Owner session established." }` + sets `owner_session` cookie; `401` `{ "success": false, "error": "Invalid owner key. Access denied." }`; `400` `{ "success": false, "error": "Invalid authentication request payload." }` |
| `POST /api/auth/logout` | `app/frontend/src/app/api/auth/logout/route.ts:3-11` | None | `200` `{ "success": true, "message": "Owner session terminated." }` + deletes `owner_session` cookie |
| `GET /api/auth/status` | `app/frontend/src/app/api/auth/status/route.ts:4-11` | None (`owner_session` cookie optional) | `200` `{ "authenticated": boolean }` |

### 2.3 BFF Proxy Rules (`app/frontend/src/app/api/proxy/[...path]/route.ts`, `Verified from source code`)
- **Exported HTTP Methods** (`route.ts:20-34`): `GET`, `POST`, `PUT`, `DELETE`. (`PATCH` is **not exported**, so Next.js rejects `PATCH` with `405` even though `route.ts:100` lists `'PATCH'`.)
- **Target URL** (`route.ts:17,87-88`): `${BACKEND_URL}/api/v1/${subpath}${searchParams}`, where `BACKEND_URL = process.env.BACKEND_URL || 'http://127.0.0.1:8000'`.
- **Public Allowlist (`isPublicRoute`, `route.ts:36-58`)**:
  Only `GET` requests matching one of:
  1. `hackathons`
  2. `hackathons/filters`
  3. `health`
  4. `hackathons/{id}` (`pathSegments.length === 2 && pathSegments[0] === 'hackathons' && pathSegments[1] !== 'following'`)
- **Owner Auth Gate & Secret Injection (`route.ts:70-97`)**:
  - Unauthenticated requests to any non-public route immediately return `401` JSON without calling FastAPI or attaching `X-Owner-Key`.
  - When `isOwnerAuthenticated && OWNER_API_KEY` is true, the proxy injects `headers['X-Owner-Key'] = OWNER_API_KEY`.
  - `Content-Type: application/json` is always sent upstream (`route.ts:91`).

### 2.4 Backend Owner Auth (`core/security.py:20-56`, `Verified from source code`)
- Dependency `verify_owner_api_key` accepts either:
  - `X-Owner-Key: <secret>` (`APIKeyHeader(name="X-Owner-Key", auto_error=False)`)
  - `Authorization: Bearer <secret>` (`HTTPBearer(auto_error=False)`)
- Behavior:
  - If `settings.OWNER_API_KEY` is empty/unset -> raises `503 Service Unavailable` (`"Owner access is not configured on this server."`).
  - If no credential is supplied -> raises `401 Unauthorized` (`"Missing owner credentials. Provide X-Owner-Key header or Bearer token."`, `WWW-Authenticate: Bearer`).
  - Compares with `hmac.compare_digest(provided_key, configured_key)` -> if mismatch, raises `403 Forbidden` (`"Invalid owner credentials."`).

### 2.5 CORS & Security Headers (`Verified from source code`)
- **FastAPI CORS** (`main.py:65-71`, `config.py:112-115`):
  - `allow_origins = settings.CORS_ALLOWED_ORIGINS` (default `["http://localhost:3000", "http://localhost:3001"]`), `allow_credentials=True`, `allow_methods=["*"]`, `allow_headers=["*"]`.
- **FastAPI Security Headers** (`core/middleware.py:11-34`):
  - `SecurityHeadersMiddleware` adds to every HTTP response:
    - `x-content-type-options: nosniff`
    - `x-frame-options: DENY`
    - `x-xss-protection: 1; mode=block`
    - `referrer-policy: strict-origin-when-cross-origin`

### 2.6 Verified Security Gaps in Current Source Code (`Verified from source code`)
1. **Hardcoded Fallback Secret in Frontend (`auth.ts:3`, `proxy/[...path]/route.ts:18`)**:
   Both files fall back to `'test-owner-secret-key-12345'` when `process.env.OWNER_API_KEY` is unset. If deployed without `OWNER_API_KEY`, attackers can authenticate with `'test-owner-secret-key-12345'` and forge `owner_session` cookies (unlike the backend, which fails closed with `503`).
2. **Shared Signing Secret (`auth.ts:12,39`)**:
   `owner_session` HMAC signing uses `OWNER_API_KEY` directly rather than a separate `SECRET_KEY` (even though `.env.example:22`, `config.py:44`, and `render.yaml:26` define `SECRET_KEY`).
3. **Unvalidated Proxy Path Segments (`proxy/[...path]/route.ts:65-66,88`)**:
   `pathSegments.join('/')` is interpolated directly into `${BACKEND_URL}/api/v1/${subpath}` without checking for `..` / `%2e%2e` traversal segments or restricting to an explicit owner subpath allowlist. (Host SSRF is blocked because `BACKEND_URL` comes from server env.)
4. **Missing Security Headers on Next.js Responses (`next.config.ts`, `route.ts:117-122`)**:
   Next.js configures no security headers (`next.config.ts` only sets `reactStrictMode: true`; no `middleware.ts` exists), and the proxy only forwards `Content-Type` from FastAPI, stripping FastAPI's `SecurityHeadersMiddleware` headers on proxied responses.
5. **Public Backend Routes Blocked by Proxy (`route.ts:36-58`)**:
   `GET /api/v1/sources` and `GET /api/v1/health/database` are public on FastAPI, but omitted from `isPublicRoute`, so calling them via `/api/proxy/*` requires owner auth.
6. **Client-Side-Only Page Guard (`owner/layout.tsx:17-77`)**:
   `/owner/*` page gating relies on a client-side `fetch('/api/auth/status')` inside `OwnerLayout` (no server `middleware.ts`). API data remains protected by `/api/proxy/*` and `verify_owner_api_key`, though static shell HTML renders before client auth completes.

---

## 3. Standard Envelopes & Error Responses

### 3.1 Pagination Envelope: `PagedResponse[T]` (`schemas/common.py:59-71`, `Verified from source code`)
```json
{
  "items": ["..."],
  "total": 42,
  "page": 1,
  "page_size": 20,
  "total_pages": 3
}
```
| Field | Python Type | JSON Type | Notes |
|---|---|---|---|
| `items` | `list[T]` | `array` | Page slice |
| `total` | `int` | `integer` | Total matching records (`0` when empty) |
| `page` | `int` | `integer` | 1-based current page |
| `page_size` | `int` | `integer` | Requested page size |
| `total_pages` | `int` | `integer` | `ceil(total / page_size)` if `total > 0` else `0` |

### 3.2 Standard Error Envelope: `ErrorResponse` (`core/errors.py:14-64`, `Verified from source code`)
```json
{
  "success": false,
  "error": {
    "code": 422,
    "message": "Request validation failed.",
    "details": [
      { "field": "query.page", "issue": "Input should be greater than or equal to 1" }
    ]
  }
}
```

### 3.3 HTTP Status Code Behavior (`Verified from source code`)
| Status | Source | Payload Shape & Behavior |
|---|---|---|
| `400` | `/api/auth/login` (`login/route.ts:33-35`) | **Non-standard shape**: `{"success": false, "error": "Invalid authentication request payload."}` (`error` is a `string`, not `{code, message}`). |
| `401` | Next.js Proxy (`proxy/[...path]/route.ts:75-84`) | Standard envelope: `{"success": false, "error": {"code": 401, "message": "Owner authentication required. Please sign in to the owner portal."}}` |
| `401` | FastAPI `verify_owner_api_key` (`core/security.py:43-47`) | Standard envelope: `{"success": false, "error": {"code": 401, "message": "Missing owner credentials. Provide X-Owner-Key header or Bearer token."}}` + `WWW-Authenticate: Bearer` |
| `401` | `/api/auth/login` (`login/route.ts:10-13`) | **Non-standard shape**: `{"success": false, "error": "Invalid owner key. Access denied."}` (`error` is a `string`). |
| `403` | FastAPI `verify_owner_api_key` (`core/security.py:51-54`) | Standard envelope: `{"success": false, "error": {"code": 403, "message": "Invalid owner credentials."}}` |
| `404` | FastAPI HTTPException (`hackathons.py:144,163,180`, `recommendations.py:85`) | Standard envelope: `{"success": false, "error": {"code": 404, "message": "<detail>"}}` |
| `422` | FastAPI `RequestValidationError` (`core/errors.py:42-55`) | Standard envelope with `details`: `[{"field": "<dot-joined loc>", "issue": "<msg>"}]` |
| `500` | FastAPI unhandled exception (`core/errors.py:57-64`) | Standard envelope: `{"success": false, "error": {"code": 500, "message": "An unexpected internal server error occurred."}}` (no tracebacks leaked) |
| `502` | Next.js Proxy (`proxy/[...path]/route.ts:124-133`) | Standard envelope when upstream `fetch` throws: `{"success": false, "error": {"code": 502, "message": "Backend connection error: ..."}}` |
| `503` | FastAPI `verify_owner_api_key` (`core/security.py:33-36`) | Standard envelope when `OWNER_API_KEY` is unset: `{"success": false, "error": {"code": 503, "message": "Owner access is not configured on this server."}}` |
| `503` | `GET /api/v1/health/database` (`health.py:34-41,57-74`) | **Non-standard shape**: `{"status": "unverified" | "unhealthy", "database": "not_configured" | "disconnected" | "error", "message": "...", "details"?: "..."}` |

---

## 4. Complete Endpoint-by-Endpoint Contract & Schemas

### 4.1 Route Index (23 Backend Routes + 4 Next.js BFF Routes) (`Verified from source code`)

| # | Method | Path | Backend Auth | BFF Proxy Public? | Request Params / Body | Response Schema / Shape |
|---|---|---|---|---|---|---|
| 1 | `GET` | `/` | Public | N/A (not under `/api/v1`) | None | Inline `dict` (service info) |
| 2 | `GET` | `/api/v1/health` | Public | Yes | None | Inline `dict` (health JSON) |
| 3 | `GET` | `/api/v1/health/database` | Public | **No** (omitted from `isPublicRoute`) | None | `200` or `503` inline `dict` |
| 4 | `GET` | `/api/v1/sources` | Public | **No** (omitted from `isPublicRoute`) | None | `list[SourceResponse]` (bare array) |
| 5 | `GET` | `/api/v1/hackathons` | Public | Yes | 21 query params (search, filters, sort, page) | `PagedResponse[HackathonSummary]` |
| 6 | `GET` | `/api/v1/hackathons/filters` | Public | Yes | None | `FilterOptionsResponse` |
| 7 | `GET` | `/api/v1/hackathons/following` | Owner | No (Owner) | `page`, `page_size` | `PagedResponse[FollowResponse]` |
| 8 | `POST` | `/api/v1/hackathons/{hackathon_id}/follow` | Owner | No (Owner) | Path `hackathon_id: UUID`, optional body `FollowRequest` | `FollowResponse` |
| 9 | `POST` | `/api/v1/hackathons/{hackathon_id}/unfollow` | Owner | No (Owner) | Path `hackathon_id: UUID` | `FollowResponse` |
| 10 | `GET` | `/api/v1/hackathons/{hackathon_id}/eligibility` | Owner | No (Owner — 3 segments) | Path `hackathon_id: UUID` | `EligibilityEvaluationResponse` |
| 11 | `GET` | `/api/v1/hackathons/{hackathon_id}` | Public | Yes | Path `hackathon_id: UUID` | `HackathonResponse` |
| 12 | `GET` | `/api/v1/preferences` | Owner | No (Owner) | None | `UserPreferenceResponse` |
| 13 | `PUT` | `/api/v1/preferences` | Owner | No (Owner) | Body `UserPreferenceUpdate` | `UserPreferenceResponse` |
| 14 | `GET` | `/api/v1/recommendations` | Owner | No (Owner) | `eligibility_status`, `min_score`, `sort_by`, `page`, `page_size` | `PagedResponse[RecommendationResponse]` |
| 15 | `POST` | `/api/v1/recommendations/refresh` | Owner | No (Owner) | None | `RecommendationRefreshResponse` |
| 16 | `GET` | `/api/v1/recommendations/{recommendation_id}` | Owner | No (Owner) | Path `recommendation_id: UUID` | `RecommendationResponse` |
| 17 | `GET` | `/api/v1/notifications/preferences` | Owner | No (Owner) | None | `NotificationPreferenceResponse` |
| 18 | `PUT` | `/api/v1/notifications/preferences` | Owner | No (Owner) | Body `NotificationPreferenceUpdate` | `NotificationPreferenceResponse` |
| 19 | `GET` | `/api/v1/notifications/history` | Owner | No (Owner) | `page`, `page_size` | `PagedResponse[NotificationResponse]` |
| 20 | `POST` | `/api/v1/notifications/dispatch` | Owner | No (Owner) | Query `max_batch` (`1..200`, default `50`) | `{"dispatched_count": int}` |
| 21 | `POST` | `/api/v1/notifications/schedule` | Owner | No (Owner) | Query `hackathon_id?: UUID` | `{"scheduled_count": int}` |
| 22 | `GET` | `/api/v1/owner/status` | Owner | No (Owner) | None | `{"access": "granted", "role": "owner", "message": "..."}` |
| 23 | `POST` | `/api/v1/owner/ingest` | Owner | No (Owner) | Query `limit?: int` | Inline `dict` (ingestion run results) |
| B1 | `POST` | `/api/auth/login` | N/A (Next.js) | N/A | Body `{"apiKey": string}` | `{"success": true, "message": "..."}` + cookie |
| B2 | `POST` | `/api/auth/logout` | N/A (Next.js) | N/A | None | `{"success": true, "message": "..."}` |
| B3 | `GET` | `/api/auth/status` | N/A (Next.js) | N/A | Cookie `owner_session` | `{"authenticated": boolean}` |
| B4 | `GET\|POST\|PUT\|DELETE` | `/api/proxy/[...path]` | N/A (Next.js) | Per `isPublicRoute` | Proxies to `/api/v1/{subpath}` | Upstream body or `401`/`502` envelope |

> FastAPI also exposes `/docs`, `/redoc`, and `/openapi.json` (`main.py:55-57`, `Verified from source code`).

---

### 4.2 Shared Enums (`database/models/enums.py`, `Verified from source code`)
- **`ParticipationMode`**: `"online" | "offline" | "hybrid" | "unknown"`
- **`RegistrationStatus`**: `"open" | "closed" | "upcoming" | "unknown"`
- **`EventStatus`**: `"upcoming" | "ongoing" | "completed" | "cancelled" | "unknown"`
- **`VerificationStatus`**: `"verified" | "unverified" | "conflicted" | "stale"`
- **`FreshnessStatus`**: `"verified" | "possibly_outdated" | "changed" | "unavailable" | "expired"`
- **`SourceHealthStatus`**: `"healthy" | "degraded" | "blocked" | "failing" | "unknown"`
- **`StageType`**: `"registration" | "idea_submission" | "ppt_submission" | "prototype_submission" | "preliminary_round" | "screening_round" | "final_submission" | "physical_finale" | "demo_day" | "other"`
- **`EligibilityStatus`**: `"eligible" | "ineligible" | "unknown" | "requires_manual_verification"`
- **`EligibilityConfidenceLevel`**: `"high" | "medium" | "low" | "none"`
- **`InstitutionCategory`**: `"iit" | "nit" | "iiit" | "bits" | "iisc" | "central_university" | "state_university" | "private_university" | "autonomous_college" | "other"`
- **`StudentStatus`**: `"student" | "working_professional" | "recent_graduate" | "high_school" | "other"`
- **`SoloOrTeamPreference`**: `"solo" | "team" | "either"` *(input aliases `"any"` / `"both"` normalize to `"either"`)*
- **`ConnectorType`**: `"rss" | "api" | "html" | "playwright"`
- **`NotificationType`**: `"deadline_7d" | "deadline_3d" | "deadline_1d" | "custom"`
- **`NotificationChannel`**: `"email"`
- **`NotificationStatus`**: `"pending" | "sent" | "failed" | "cancelled"`
- **`EducationLevel`**: `"high_school" | "undergraduate" | "graduate" | "postgraduate" | "other" | "any"`
- **`OnlineOfflinePreference`**: `"online" | "offline" | "hybrid" | "any"`
- **`ExperienceLevel`**: `"beginner" | "intermediate" | "advanced" | "any"`

*(Other internal DB/extraction enums in `enums.py`: `AssetType`, `AssetProcessingStatus`, `ExtractionMethod`, `IngestionRunType`, `IngestionRunStatus`.)*

---

### 4.3 Detailed Endpoint Contracts (`Verified from source code`)

#### 1. `GET /` (`main.py:80-90`)
- **Auth**: Public
- **Response (`200`)**:
  ```json
  {
    "name": "Hackathon Tracker API",
    "version": "1.0.0",
    "status": "operational",
    "documentation": { "swagger": "/docs", "redoc": "/redoc" }
  }
  ```

#### 2. `GET /api/v1/health` (`api/v1/health.py:14-23`)
- **Auth**: Public (Backend + Proxy)
- **Response (`200`)**:
  - `status`: `string` (`"healthy"`)
  - `service`: `string` (`"hackathon-tracker-api"`)
  - `version`: `string` (`"1.0.0"`)
  - `environment`: `string` (`settings.APP_ENV`)
  - `timestamp`: `string` (ISO-8601 UTC timestamp)

#### 3. `GET /api/v1/health/database` (`api/v1/health.py:26-74`)
- **Auth**: Public on Backend; **requires `owner_session` via `/api/proxy/health/database`**
- **Responses**:
  - `200`: `{"status": "healthy", "database": "connected", "message": "Database connection verified."}`
  - `503`: `{"status": "unverified" | "unhealthy", "database": "not_configured" | "disconnected" | "error", "message": string, "details"?: string}`

#### 4. `GET /api/v1/sources` (`api/v1/sources.py:15-20`, `schemas/source.py:29-47`)
- **Auth**: Public on Backend (filters `Source.is_active == True`); **requires `owner_session` via `/api/proxy/sources`**
- **Response (`200`)**: Bare JSON array `list[SourceResponse]` (not `PagedResponse`).
- **`SourceResponse` fields**:
  - `id`: `UUID` (non-null)
  - `name`: `str` (non-null)
  - `slug`: `str` (non-null)
  - `base_url`: `str` (non-null)
  - `description`: `str | null` (default `None`)
  - `connector_type`: `ConnectorType` (non-null)
  - `is_active`: `bool` (non-null)
  - `health_status`: `SourceHealthStatus` (default `"unknown"`, non-null)
  - `last_success_at`: `datetime | null` (ISO-8601)
  - `last_failure_at`: `datetime | null` (ISO-8601)
  - `consecutive_failures`: `int` (default `0`, non-null)
  - `last_http_status`: `int | null`
  - `last_error`: `str | null`
  - `metadata`: `dict | null` (default `None`; **`validation_alias=AliasChoices("source_metadata", "metadata")`** reading ORM `Source.source_metadata`)
  - `created_at`: `datetime` (ISO-8601, non-null)
  - `updated_at`: `datetime` (ISO-8601, non-null)

#### 5. `GET /api/v1/hackathons` (`api/v1/hackathons.py:41-95`, `schemas/hackathon.py:94-160`)
- **Auth**: Public (Backend + Proxy)
- **Query Parameters**:
  - `q`: `str | None` — ILIKE search across `title`, `description`, `organizer`, `themes`, `technologies`
  - `country`: `str | None` — ILIKE match against `country` OR `location`
  - `location`: `str | None` — ILIKE match against `location`
  - `participation_mode`: `ParticipationMode | None`
  - `event_status`: `EventStatus | None`
  - `registration_status`: `RegistrationStatus | None`
  - `theme`: `str | None` — ILIKE against serialized `themes`
  - `technology`: `str | None` — ILIKE against serialized `technologies`
  - `registration_deadline_from`: `datetime | None` (`>=`)
  - `registration_deadline_to`: `datetime | None` (`<=`)
  - `event_starts_from`: `datetime | None` (`>=`)
  - `event_starts_to`: `datetime | None` (`<=`)
  - `team_size`: `int | None` (`ge=1`; matches where `(min_team_size is NULL or <= team_size) AND (max_team_size is NULL or >= team_size)`)
  - `min_team_size`: `int | None` (`ge=1`; `min_team_size is NULL or >= param`)
  - `max_team_size`: `int | None` (`ge=1`; `max_team_size is NULL or <= param`)
  - `verification_status`: `VerificationStatus | None`
  - `freshness_status`: `FreshnessStatus | None`
  - `is_timezone_known`: `bool | None`
  - `sort_by`: `str` (default `"deadline_asc"`, regex `^(deadline_asc|deadline_desc|starts_at_asc|created_at_desc|title_asc)$`)
  - `page`: `int` (default `1`, `ge=1`)
  - `page_size`: `int` (default `20`, `ge=1`, `le=100`)
- **Response (`200`)**: `PagedResponse[HackathonSummary]`
- **`HackathonSummary` fields** (`schemas/hackathon.py`, with `@model_validator(mode="before") map_orm_fields`):
  - `id`: `UUID` (non-null)
  - `title`: `str` (non-null)
  - `slug`: `str | null` (default `None`; non-null in ORM)
  - `description`: `str | null`
  - `organizer_name`: `str | null` (mapped from ORM `organizer`)
  - `website_url`: `str | null` (mapped from ORM `event_url`)
  - `registration_deadline`: `datetime | null`
  - `start_date`: `datetime | null` (mapped from ORM `event_starts_at`)
  - `participation_mode`: `ParticipationMode | null`
  - `country`: `str | null`
  - `location`: `str | null`
  - `prize_pool_usd`: `float | null` (mapped from ORM `prize_value_usd`)
  - `has_prizes`: `bool | null`
  - `min_team_size`: `int | null`
  - `max_team_size`: `int | null`
  - `is_timezone_known`: `bool` (default `False`)
  - `timezone`: `str | null`
  - `raw_dates`: `dict | null`
  - `themes`: `list[str] | null`
  - `technologies`: `list[str] | null`
  - `registration_status`: `RegistrationStatus` (non-null)
  - `event_status`: `EventStatus` (non-null)
  - `verification_status`: `VerificationStatus | null` (non-null in ORM)
  - `freshness_status`: `FreshnessStatus | null` (non-null in ORM, default `"possibly_outdated"`)
  - `last_verified_at`: `datetime | null`
  - `original_source_url`: `str | null`
  - `created_at`: `datetime` (non-null)

#### 6. `GET /api/v1/hackathons/filters` (`api/v1/hackathons.py:98-109`, `schemas/hackathon.py`)
- **Auth**: Public (Backend + Proxy)
- **Response (`200`)**: `FilterOptionsResponse`
  - `countries`: `list[str]` (distinct non-empty DB countries union `{"India"}`, sorted)
  - `participation_modes`: `list[str]` (`ParticipationMode` values excluding `"unknown"`, sorted)
  - `themes`: `list[str]` (unique non-empty tags from non-cancelled rows, sorted)
  - `technologies`: `list[str]` (unique non-empty tags from non-cancelled rows, sorted)
  - `event_statuses`: `list[str]` (`EventStatus` values excluding `"unknown"`, sorted)
  - `registration_statuses`: `list[str]` (`RegistrationStatus` values excluding `"unknown"`, sorted)
  - `total_active_hackathons`: `int` (count where `event_status != 'cancelled'` and `event_status != 'completed'`)

#### 7. `GET /api/v1/hackathons/following` (`api/v1/hackathons.py:112-126`, `schemas/follow.py:20-42`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`)
- **Query Parameters**: `page: int = 1 (ge=1)`, `page_size: int = 20 (ge=1, le=100)`
- **Response (`200`)**: `PagedResponse[FollowResponse]`
- **`FollowResponse` fields**:
  - `id`: `UUID` (non-null)
  - `user_id`: `UUID` (non-null)
  - `hackathon_id`: `UUID` (non-null)
  - `is_following`: `bool` (non-null)
  - `notes`: `str | null`
  - `followed_at`: `datetime` (non-null)
  - `created_at`: `datetime` (non-null)
  - `hackathon`: `HackathonSummary | null` (populated by `@model_validator(mode="before") map_orm`)

#### 8. `POST /api/v1/hackathons/{hackathon_id}/follow` (`api/v1/hackathons.py:129-147`, `schemas/follow.py:15-17`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`)
- **Path Parameter**: `hackathon_id: UUID`
- **Body**: Optional `FollowRequest`:
  - `notes`: `str | null` (`max_length=1000`)
- **Behavior**: Idempotent upsert of `UserHackathon(is_following=True)` + triggers `NotificationService.schedule_deadline_reminders(hackathon_id)`. Raises `404` if hackathon not found.
- **Response (`200`)**: `FollowResponse`

#### 9. `POST /api/v1/hackathons/{hackathon_id}/unfollow` (`api/v1/hackathons.py:150-166`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`)
- **Path Parameter**: `hackathon_id: UUID`
- **Body**: None
- **Behavior**: Sets `UserHackathon.is_following = False` (creates record if absent) and marks `PENDING` notifications for that hackathon as `cancelled`. Raises `404` if hackathon not found.
- **Response (`200`)**: `FollowResponse`

#### 10. `GET /api/v1/hackathons/{hackathon_id}/eligibility` (`api/v1/hackathons.py`, `schemas/match.py`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`; NOT on public BFF allowlist because `pathSegments.length === 3`)
- **Path Parameter**: `hackathon_id: UUID`
- **Privacy Guarantee**: Evaluates `EligibilityService.evaluate(hackathon, owner_preference)` server-side and NEVER returns `UserPreference` profile records or personal attributes. Raises `404` if hackathon not found.
- **Response (`200`)**: `EligibilityEvaluationResponse`
  - `hackathon_id`: `UUID` (non-null)
  - `eligibility_status`: `EligibilityStatus` (`"eligible" | "ineligible" | "unknown" | "requires_manual_verification"`)
  - `eligibility_confidence`: `float | null` (`0.0..1.0`)
  - `eligibility_confidence_level`: `str | null` (`"high" | "medium" | "low" | "none"`)
  - `summary`: `str` (non-null deterministic summary)
  - `evidence`: `list[EligibilityEvidenceItem]` (`{criterion, outcome, reason, matched_text?, profile_field?}`)
  - `eligibility_reasons`: `dict` (full deterministic payload including `passed_checks`, `failed_checks`, `unknown_checks`, `manual_verification_checks`)
  - `evaluated_at`: `datetime` (ISO-8601 UTC timestamp)

#### 11. `GET /api/v1/hackathons/{hackathon_id}` (`api/v1/hackathons.py`, `schemas/hackathon.py`)
- **Auth**: Public (Backend + Proxy)
- **Path Parameter**: `hackathon_id: UUID`
- **Response (`200`)**: `HackathonResponse` (or `404` if not found)
- **`HackathonResponse` fields** *(with `@model_validator(mode="before") map_orm_fields` and IST display computation)*:
  - `id`: `UUID` (non-null)
  - `title`: `str` (non-null)
  - `slug`: `str | null`
  - `description`: `str | null`
  - `organizer`: `str | null` (populated from ORM `organizer`)
  - `organizer_name`: `str | null` (mapped from ORM `organizer`)
  - `organizer_email`: `str | null` *(always `None`; no ORM column)*
  - `website_url`: `str | null` (mapped from ORM `event_url`)
  - `banner_url`: `str | null` *(always `None`; no ORM column)*
  - `registration_opens_at`: `datetime | null`
  - `registration_deadline`: `datetime | null`
  - `registration_deadline_ist`: `str | null` (`Asia/Kolkata` `+05:30` ISO-8601 string, populated ONLY when `is_timezone_known=True` and `registration_deadline` is non-null)
  - `registration_url`: `str | null`
  - `start_date`: `datetime | null` (mapped from ORM `event_starts_at`)
  - `start_date_ist`: `str | null` (`+05:30` ISO-8601 string, populated ONLY when `is_timezone_known=True` and `start_date` is non-null)
  - `end_date`: `datetime | null` (mapped from ORM `event_ends_at`)
  - `end_date_ist`: `str | null` (`+05:30` ISO-8601 string, populated ONLY when `is_timezone_known=True` and `end_date` is non-null)
  - `participation_mode`: `ParticipationMode | null`
  - `venue_name`: `str | null` *(always `None`; no ORM column)*
  - `location`: `str | null`
  - `city`: `str | null` *(always `None`; no ORM column)*
  - `state_or_province`: `str | null` *(always `None`; no ORM column)*
  - `country`: `str | null`
  - `timezone`: `str | null`
  - `is_timezone_known`: `bool` (default `False`)
  - `raw_dates`: `dict | null`
  - `prize_pool_usd`: `float | null` (mapped from ORM `prize_value_usd`)
  - `prize_description`: `str | null`
  - `has_prizes`: `bool | null`
  - `max_team_size`: `int | null`
  - `min_team_size`: `int | null`
  - `registration_status`: `RegistrationStatus` (non-null)
  - `event_status`: `EventStatus` (non-null)
  - `verification_status`: `VerificationStatus` (non-null)
  - `tags`: `list[str] | null` *(always `None`; no ORM column)*
  - `themes`: `list[str] | null`
  - `technologies`: `list[str] | null`
  - `tech_stack`: `list[str] | null` (mapped from ORM `technologies`)
  - `eligibility_notes`: `str | null` (mapped from ORM `eligibility_text`)
  - `eligibility_text`: `str | null`
  - `education_restrictions`: `dict | null`
  - `last_verified_at`: `datetime | null`
  - `source_updated_at`: `datetime | null`
  - `freshness_status`: `FreshnessStatus | null`
  - `stale_reason`: `str | null`
  - `unavailable_since`: `datetime | null`
  - `change_history`: `list[dict] | null` (entries `{changed_at, field, old_value, new_value, source}`)
  - `original_source_url`: `str | null`
  - `sources`: `list[HackathonSourceResponse]` (default `[]`; provenance links)
  - `stages`: `list[HackathonStageResponse]` (default `[]`; ordered by `stage_order` ascending)
  - `created_at`: `datetime` (non-null)
  - `updated_at`: `datetime | null`
- **`HackathonStageResponse` fields**:
  - `id`: `UUID` (non-null)
  - `hackathon_id`: `UUID` (non-null)
  - `stage_type`: `StageType` (non-null)
  - `name`: `str` (non-null)
  - `stage_order`: `int` (default `0`)
  - `is_deadline`: `bool` (default `False`)
  - `raw_date_string`: `str | null` (unparsed original date/range string preserved when timezone is unknown)
  - `starts_at_utc`: `datetime | null` (`None` when `is_timezone_known=False`)
  - `ends_at_utc`: `datetime | null` (`None` when `is_timezone_known=False`)
  - `starts_at_ist`: `str | null` (`+05:30` ISO-8601 string computed ONLY when `is_timezone_known=True`)
  - `ends_at_ist`: `str | null` (`+05:30` ISO-8601 string computed ONLY when `is_timezone_known=True`)
  - `original_timezone`: `str | null`
  - `display_timezone`: `str` (default `"Asia/Kolkata"`)
  - `is_timezone_known`: `bool` (default `False`)
  - `confidence`: `float | null` (`1.0` explicit offset/IST, `0.85` IANA conversion, `0.0` unknown)
  - `confidence_level`: `str` (`"HIGH" | "MEDIUM" | "LOW" | "UNKNOWN"`)
  - `source_name`: `str | null`
  - `extension_history`: `list[dict] | null` (entries `{old_ends_at_utc, new_ends_at_utc, old_raw, new_raw, changed_at, source_name}`)
  - `created_at`: `datetime` (non-null)
  - `updated_at`: `datetime | null`

#### 12. `GET /api/v1/preferences` (`api/v1/preferences.py`, `schemas/user.py`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`). Private single-owner profile; NEVER exposed on public endpoints.
- **Behavior**: Returns owner's `UserPreference` (creates default India-focused profile on first call: `country="India"`, `preferred_location="Bangalore"`, `online_offline_preference="any"`, `education_level="undergraduate"`, `degree_field="Computer Science"`, `team_size_min=1`, `team_size_max=4`, `experience_level="intermediate"`, with `skills` initialized identically to `technologies` and all personal/college fields left `null`).
- **Response (`200`)**: `UserPreferenceResponse`
  - `id`: `UUID` (non-null)
  - `user_id`: `UUID` (non-null)
  - `country`: `str | null` (`max_length=100`)
  - `preferred_location`: `str | null` (`max_length=255`)
  - `education_level`: `EducationLevel | null`
  - `degree_field`: `str | null` (`max_length=255`)
  - `college_name`: `str | null` (`max_length=255`)
  - `college_aliases`: `list[str] | null`
  - `institution_category`: `InstitutionCategory | null`
  - `branch`: `str | null` (`max_length=255`)
  - `academic_year`: `int | null` (`1..6`)
  - `graduation_year`: `int | null` (`2020..2035`)
  - `student_status`: `StudentStatus | null`
  - `indian_resident`: `bool | null`
  - `age`: `int | null` (`10..100`)
  - `interests`: `list[str] | null`
  - `technologies`: `list[str] | null` (bidirectionally synced with `skills`)
  - `skills`: `list[str] | null` (synced with `technologies`, falling back to `technologies` for legacy rows)
  - `themes`: `list[str] | null` (alias-synced with `preferred_themes`)
  - `preferred_themes`: `list[str] | null` (populated from ORM `themes`)
  - `preferred_categories`: `list[str] | null`
  - `online_offline_preference`: `OnlineOfflinePreference | null`
  - `location_preference`: `OnlineOfflinePreference | null` (populated from ORM `online_offline_preference`)
  - `preferred_countries`: `list[str] | null` (populated as `[country]` if `country` set)
  - `team_size_min`: `int | null` (`1..50`)
  - `team_size_max`: `int | null` (`1..50`)
  - `max_team_size_preference`: `int | null` (`1..50`, populated from ORM `team_size_max`)
  - `cross_college_open`: `bool | null`
  - `solo_or_team_preference`: `SoloOrTeamPreference | null`
  - `experience_level`: `ExperienceLevel | null`
  - `min_prize_pool_usd`: `float | null` *(always `None`; not persisted on `UserPreference` ORM)*
  - `created_at`: `datetime` (non-null)
  - `updated_at`: `datetime | null`

#### 13. `PUT /api/v1/preferences` (`api/v1/preferences.py`, `schemas/user.py`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`)
- **Body**: `UserPreferenceUpdate` (all fields optional; `extra="ignore"`; supports partial updates preserving untouched fields and explicit `null` clearing on nullable fields via `model_fields_set`; trims strings/lists; normalizes enums case-insensitively including `"any"`/`"both"` -> `"either"` for `solo_or_team_preference`; bidirectionally syncs `skills<->technologies`, `preferred_themes<->themes`, `location_preference<->online_offline_preference`, `max_team_size_preference<->team_size_max`; validates `academic_year` `1..6`, `graduation_year` `2020..2035`, `age` `10..100`, `team_size_*` `1..50`, merged `team_size_min <= team_size_max`, and rejects conflicting non-null `skills` vs `technologies` in the same request with `422`).
- **Response (`200`)**: `UserPreferenceResponse`

#### 14. `GET /api/v1/recommendations` (`api/v1/recommendations.py`, `schemas/match.py`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`)
- **Query Parameters**:
  - `eligibility_status`: `EligibilityStatus | None` (`eligible`, `ineligible`, `unknown`, `requires_manual_verification`)
  - `min_score`: `float = 0.0` (`ge=0.0`, `le=1.0`)
  - `sort_by`: `str = "score_desc"` (`^(score_desc|deadline_asc|created_at_desc)$`)
  - `page`: `int = 1` (`ge=1`)
  - `page_size`: `int = 20` (`ge=1`, `le=100`)
- **Response (`200`)**: `PagedResponse[RecommendationResponse]`
- **`RecommendationResponse` fields** (extends `MatchResultResponse`):
  - `id`: `UUID` (non-null)
  - `user_id`: `UUID` (non-null)
  - `hackathon_id`: `UUID` (non-null)
  - `eligibility_status`: `EligibilityStatus` (non-null)
  - `eligibility_confidence`: `float | null` (`0.0..1.0`)
  - `eligibility_confidence_level`: `str | null` (`"high" | "medium" | "low" | "none"`)
  - `eligibility_evidence`: `list[EligibilityEvidenceItem]` (default `[]`; items `{criterion, outcome, reason, matched_text?, profile_field?}`)
  - `eligibility_reasons`: `dict` (keys: `status`, `summary`, `confidence_level`, `confidence_score`, `evidence`, `passed_checks: list[str]`, `failed_checks: list[str]`, `unknown_checks: list[str]`, `manual_verification_checks: list[str]`)
  - `relevance_score`: `float` (non-null, `0.0..1.0`)
  - `score_breakdown`: `dict` (keys from `MatchingService`: `theme_similarity`, `tech_similarity`, `mode_location`, `education_team`, `deadline_freshness`; or `{"baseline": 0.5}` if no preference)
  - `ai_explanation`: `str | null` (post-validated to never contradict `eligibility_status`)
  - `ai_themes`: `dict | null` (keys from `MatchingService`: `matched_themes`, `matched_tech`)
  - `scoring_version`: `str` (non-null, `"v1"`)
  - `computed_at`: `datetime` (non-null)
  - `created_at`: `datetime` (non-null)
  - `hackathon`: `HackathonSummary | null`

#### 15. `POST /api/v1/recommendations/refresh` (`api/v1/recommendations.py`, `schemas/match.py`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`)
- **Body**: None
- **Response (`200`)**: `RecommendationRefreshResponse`
  - `total_evaluated`: `int`
  - `matches_created_or_updated`: `int`
  - `eligible_count`: `int`
  - `ineligible_count`: `int`
  - `unknown_count`: `int`
  - `requires_manual_verification_count`: `int` (default `0`)

#### 16. `GET /api/v1/recommendations/{recommendation_id}` (`api/v1/recommendations.py`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`)
- **Path Parameter**: `recommendation_id: UUID` (`MatchResult.id`)
- **Response (`200`)**: `RecommendationResponse` (or `404` if not found / cancelled)

#### 17. `GET /api/v1/notifications/preferences` (`api/v1/notifications.py:32-43`, `schemas/notification.py:61-103`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`)
- **Response (`200`)**: `NotificationPreferenceResponse`
  - `id`: `UUID` (non-null)
  - `user_id`: `UUID` (non-null)
  - `email_enabled`: `bool` (default `True`)
  - `reminder_7_days`: `bool` (default `True`)
  - `reminder_3_days`: `bool` (default `True`)
  - `reminder_1_day`: `bool` (default `True`)
  - `reminder_days_before`: `list[int]` (computed from the 3 booleans by `@model_validator(mode="before") map_orm_preferences`, e.g. `[7, 3, 1]`)
  - `notify_on_new_match`: `bool` *(hardcoded `True` in `map_orm_preferences`; no ORM column)*
  - `notify_on_deadline_approach`: `bool` *(hardcoded `True` in `map_orm_preferences`; no ORM column)*
  - `minimum_score_threshold`: `float` *(hardcoded `0.5` in `map_orm_preferences`; no ORM column)*
  - `created_at`: `datetime` (non-null)
  - `updated_at`: `datetime | null`

#### 18. `PUT /api/v1/notifications/preferences` (`api/v1/notifications.py:46-58`, `schemas/notification.py:35-58`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`)
- **Body**: `NotificationPreferenceUpdate` (all optional; `map_days_before` maps `reminder_days_before: list[int]` into `reminder_7_days`, `reminder_3_days`, `reminder_1_day` if not explicitly passed):
  - `email_enabled`, `reminder_7_days`, `reminder_3_days`, `reminder_1_day`, `reminder_days_before`, `notify_on_new_match` *(ignored by service)*, `notify_on_deadline_approach` *(ignored by service)*, `minimum_score_threshold` *(ignored by service)*
- **Response (`200`)**: `NotificationPreferenceResponse`

#### 19. `GET /api/v1/notifications/history` (`api/v1/notifications.py:61-74`, `schemas/notification.py:19-32`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`)
- **Query Parameters**: `page: int = 1 (ge=1)`, `page_size: int = 20 (ge=1, le=100)`
- **Response (`200`)**: `PagedResponse[NotificationResponse]`
- **`NotificationResponse` fields**:
  - `id`: `UUID` (non-null)
  - `user_id`: `UUID` (non-null)
  - `hackathon_id`: `UUID` (non-null)
  - `notification_type`: `str` (e.g. `"deadline_7d"`, `"deadline_3d"`, `"deadline_1d"`)
  - `channel`: `str` (`"email"`)
  - `scheduled_at`: `datetime` (non-null)
  - `sent_at`: `datetime | null`
  - `status`: `str` (`"pending" | "sent" | "failed" | "cancelled"`)
  - `attempt_count`: `int` (non-null)
  - `last_error`: `str | null`
  - `payload`: `dict | null` (contains `hackathon_title`, `registration_deadline`, `days_remaining`, `event_url`)
  - `created_at`: `datetime` (non-null)
  - `updated_at`: `datetime` (non-null)

#### 20. `POST /api/v1/notifications/dispatch` (`api/v1/notifications.py:77-89`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`)
- **Query Parameters**: `max_batch: int = 50` (`ge=1, le=200`)
- **Response (`200`)**: `{"dispatched_count": int}`

#### 21. `POST /api/v1/notifications/schedule` (`api/v1/notifications.py:92-104`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`)
- **Query Parameters**: `hackathon_id: UUID | None = None`
- **Response (`200`)**: `{"scheduled_count": int}`

#### 22. `GET /api/v1/owner/status` (`api/v1/owner.py:18-29`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`)
- **Response (`200`)**: `{"access": "granted", "role": "owner", "message": "Owner credentials verified successfully."}`

#### 23. `POST /api/v1/owner/ingest` (`api/v1/owner.py:32-58`)
- **Auth**: Owner (`verify_owner_api_key` + Proxy `owner_session`)
- **Query Parameters**: `limit: int | None = None` (max hackathons per source)
- **Response (`200`)**:
  ```json
  {
    "status": "completed",
    "sources_processed": 7,
    "results": [
      {
        "source": "string",
        "status": "completed | empty | failed",
        "fetched": 0,
        "created": 0,
        "updated": 0,
        "duplicate": 0,
        "rejected": 0,
        "errors": ["string"]
      }
    ]
  }
  ```

> **Unmounted Schemas in `app/backend/src/hackathon_tracker/schemas/`** (`Verified from source code`): `HackathonCreate`, `HackathonUpdate` (`schemas/hackathon.py`), `UserResponse`, `UserPreferenceCreate` (`schemas/user.py`), `SourceCreate`, `HackathonSourceResponse`, `HackathonAssetResponse` (`schemas/source.py`), `ExtractionRecordResponse` (`schemas/extraction.py`), `MatchResultResponse`, `UserHackathonResponse` (`schemas/match.py`) exist in the package but are not currently exposed by any router. Note also `schemas/preference.py` and `schemas/recommendation.py` do not exist (preferences live in `schemas/user.py` and recommendations in `schemas/match.py`).

---

## 5. Frontend-to-Backend Mapping & Known Contract Drift / Limitations

### 5.1 Frontend Client & Page Mapping (`Verified from source code`)
| `lib/api.ts` Function | Target Endpoint | Frontend Consumers |
|---|---|---|
| `getHackathons(params)` | `GET /api/proxy/hackathons?...` | `src/app/page.tsx:59` |
| `getHackathonDetail(id)` | `GET /api/proxy/hackathons/{id}` | `src/app/hackathons/[id]/page.tsx:37` |
| `getFilterOptions()` | `GET /api/proxy/hackathons/filters` | `src/app/page.tsx:41` |
| `getOwnerPreferences()` | `GET /api/proxy/preferences` | `src/app/owner/preferences/page.tsx:37` |
| `updateOwnerPreferences(data)` | `PUT /api/proxy/preferences` | `src/app/owner/preferences/page.tsx:68` |
| `getRecommendations(params)` | `GET /api/proxy/recommendations?...` | `src/app/owner/recommendations/page.tsx:44` |
| `refreshRecommendations()` | `POST /api/proxy/recommendations/refresh` | `src/app/owner/recommendations/page.tsx:69` |
| `getFollowedHackathons(page)` | `GET /api/proxy/hackathons/following?page={page}` | `src/app/page.tsx:46`, `src/app/hackathons/[id]/page.tsx:41`, `src/app/owner/recommendations/page.tsx:53`, `src/app/owner/following/page.tsx:27` |
| `followHackathon(id, notes?)` | `POST /api/proxy/hackathons/{id}/follow` | `src/components/HackathonCard.tsx:44`, `src/app/hackathons/[id]/page.tsx:61`, `src/app/owner/recommendations/page.tsx:89` |
| `unfollowHackathon(id)` | `POST /api/proxy/hackathons/{id}/unfollow` | `src/components/HackathonCard.tsx:40`, `src/app/hackathons/[id]/page.tsx:58`, `src/app/owner/recommendations/page.tsx:82`, `src/app/owner/following/page.tsx:43` |
| `getNotificationPreferences()` | `GET /api/proxy/notifications/preferences` | `src/app/owner/notifications/page.tsx:42` |
| `updateNotificationPreferences(data)` | `PUT /api/proxy/notifications/preferences` | `src/app/owner/notifications/page.tsx:68` |
| `getNotificationHistory(page)` | `GET /api/proxy/notifications/history?page={page}` | `src/app/owner/notifications/page.tsx:49,90` |
| `triggerNotificationDispatch()` | `POST /api/proxy/notifications/dispatch` | `src/app/owner/notifications/page.tsx:88` |

Auth-only frontend consumers: `Navbar.tsx` (`GET /api/auth/status`, `POST /api/auth/logout`), `owner/layout.tsx` (`GET /api/auth/status`), `owner/login/page.tsx` (`POST /api/auth/login`).

### 5.2 Verified Contract Drift & Bugs (`Verified from source code`)

1. **`HackathonSummary` Field Drift (`lib/api.ts:11-34` & `HackathonCard.tsx` vs `schemas/hackathon.py`)**:
   - **Resolved on backend (M2)**: Backend `HackathonSummary` now exposes `description`, `min_team_size`, `max_team_size`, `has_prizes` alongside `organizer_name`, `website_url`, `start_date`, `prize_pool_usd`.
   - **Remaining M5 frontend alignment**: Frontend `HackathonSummary` and `HackathonCard.tsx` still read legacy aliases `organizer` (`:131`), `event_url` (`:204`), `event_starts_at`, `prize_value_usd` (`:167`), which will be aligned to the backend contract in Milestone 5.

2. **`HackathonResponse` Field Drift & Bug 1 (`schemas/hackathon.py` vs `lib/api.ts:36-43` & `hackathons/[id]/page.tsx`)**:
   - **Resolved on backend (M2 — Bug 1 Fixed)**: `map_orm_fields` was moved from `FilterOptionsResponse` onto `HackathonResponse`, so `HackathonResponse.model_validate(record)` now populates `organizer_name`, `website_url`, `start_date`, `end_date`, `prize_pool_usd`, `tech_stack`, `eligibility_notes`, `registration_opens_at`, IST display fields (`registration_deadline_ist`, `start_date_ist`, `end_date_ist`), and `stages: list[HackathonStageResponse]`. The 6 non-ORM stub fields (`organizer_email`, `banner_url`, `venue_name`, `city`, `state_or_province`, `tags`) safely remain `None`.
   - **Remaining M5 frontend alignment**: Frontend `hackathons/[id]/page.tsx` still reads `prize_value_usd` (`:151,154,279,283`), `event_url` (`:184,186`), `event_starts_at` (`:220,221`), and `event_ends_at` (`:228,229`) until Milestone 5.

3. **`score_breakdown` Key Mismatch (`owner/recommendations/page.tsx:285-310` & `lib/api.ts:93-98` vs `services/matching_service.py:164-170`)**:
   - Backend `MatchingService.calculate_score` persists keys: `theme_similarity`, `tech_similarity`, `mode_location`, `education_team`, `deadline_freshness`.
   - Frontend `RecommendationItem` and `recommendations/page.tsx` read `mode_compatibility` and `education_team_compatibility` (always `undefined`, rendering `0%`) and ignore `deadline_freshness`.

4. **Unauthenticated `401` Crash on `/hackathons/[id]` & Noisy `401` on `/` (`Verified from source code`)**:
   - `hackathons/[id]/page.tsx:41-46` calls `await getFollowedHackathons(1)` inside the main `try` block without checking auth status or catching `401`. Any logged-out visitor gets a `401` from `/api/proxy/hackathons/following`, causing the page to render `"Event Not Found"`.
   - `app/page.tsx:46-51` calls `getFollowedHackathons(1)` unconditionally on mount (swallowing errors with `.catch(() => {})`), producing a failing `401` request for anonymous visitors.

5. **Schema-vs-ORM Stub Fields (`Verified from source code`)**:
   - `NotificationPreferenceResponse` (`schemas/notification.py:69-71,100-102`) exposes `notify_on_new_match`, `notify_on_deadline_approach`, and `minimum_score_threshold`, which do not exist on `NotificationPreference` (`database/models/user.py:157-186`); updates are ignored and responses hardcode `True`, `True`, `0.5`.
   - `UserPreferenceResponse` / `UserPreferenceUpdate` (`schemas/user.py`) declare `min_prize_pool_usd` and `preferred_countries`, neither of which has a column on `UserPreference` (`min_prize_pool_usd` is ignored on update; `preferred_countries` maps only element `[0]` to `country`).

6. **Frontend UX, Copy & Pagination Gaps (`Verified from source code`)**:
   - `owner/recommendations/page.tsx:37-38` and `owner/following/page.tsx:20-21` track `page`/`totalPages` state, but **render no pagination controls**.
   - `owner/notifications/page.tsx:49` only fetches `page=1` with no pagination UI, hardcodes `(via Resend)` (`:120`), and its table does not display which hackathon (`payload.hackathon_title` or `hackathon_id`) a notification belongs to.
   - `owner/recommendations/page.tsx:96-98` silently swallows follow/unfollow errors via `console.error(err)`.
   - `HackathonCard.tsx:170` and `hackathons/[id]/page.tsx:154,283` hardcode `$ ... USD` despite INR/multi-currency hackathons.
   - `lib/api.ts:208` types `refreshRecommendations()` return as `{ total_evaluated, matches_created_or_updated }`, omitting `eligible_count`, `ineligible_count`, `unknown_count`, and `requires_manual_verification_count`.
   - **Remaining M5 frontend alignment (Milestone 3 additions)**:
     - `app/frontend/src/lib/api.ts` and `app/frontend/src/app/owner/recommendations/page.tsx` currently type `eligibility_status` as `'eligible' | 'ineligible' | 'unknown'` (missing `'requires_manual_verification'`, `eligibility_confidence`, `eligibility_confidence_level`, `eligibility_evidence`).
     - `app/frontend/src/app/owner/preferences/page.tsx` and `app/frontend/src/lib/api.ts` do not yet expose the 13 extended student/college profile fields (`college_name`, `college_aliases`, `institution_category`, `branch`, `academic_year`, `graduation_year`, `student_status`, `indian_resident`, `age`, `skills`, `preferred_categories`, `cross_college_open`, `solo_or_team_preference`).
     - `app/frontend/src/app/hackathons/[id]/page.tsx` does not yet call owner-only `GET /api/proxy/hackathons/{id}/eligibility`.

7. **Unused Backend Filters & Endpoints (`Verified from source code`)**:
   - `GET /api/v1/hackathons` supports `location`, `event_status`, `theme`, `technology`, `registration_deadline_from/to`, `event_starts_from/to`, `team_size`, `min_team_size`, `max_team_size`, `verification_status`, `freshness_status` (added in M1), `is_timezone_known`, and `sort_by=title_asc`, none of which are wired in the M0 `app/page.tsx` frontend yet.
   - `GET /api/v1/sources`, `GET /api/v1/health/database`, `GET /api/v1/owner/status`, `POST /api/v1/owner/ingest`, `POST /api/v1/notifications/schedule`, `GET /api/v1/recommendations/{id}`, and `GET /api/v1/hackathons/{id}/eligibility` have no wrappers in `lib/api.ts` and no frontend UI.

### 5.3 Alembic, Dockerfile & Deployment Observations (`Verified from source code`)
- **Alembic** (`app/backend/alembic.ini`, `migrations/env.py`, `tests/test_alembic.py`):
  - `alembic.ini` sets `script_location = migrations` and `prepend_sys_path = src`.
  - `migrations/env.py:31` resolves URL via `settings.DATABASE_DIRECT_URL or settings.DATABASE_URL or "sqlite:///test.db"` and imports `hackathon_tracker.database.models`.
  - `tests/test_alembic.py:64-79` asserts that a single initial migration in `migrations/versions/` contains `upgrade()`, `downgrade()`, and all 12 table names (`hackathons`, `users`, `user_preferences`, `notification_preferences`, `sources`, `hackathon_sources`, `hackathon_assets`, `extraction_records`, `user_hackathons`, `match_results`, `notifications`, `ingestion_runs`).
  - **Milestone 3 Pending Alembic Schema Delta** *(generate via `uv run alembic revision --autogenerate -m "m3_eligibility_and_student_profile"`)*:
    - `user_preferences` (all `nullable=True`): `college_name VARCHAR(255)`, `college_aliases VARCHAR[]/JSON`, `institution_category VARCHAR(50)`, `branch VARCHAR(255)`, `academic_year INTEGER`, `graduation_year INTEGER`, `student_status VARCHAR(50)`, `indian_resident BOOLEAN`, `age INTEGER`, `skills VARCHAR[]/JSON`, `preferred_categories VARCHAR[]/JSON`, `cross_college_open BOOLEAN`, `solo_or_team_preference VARCHAR(32)`.
    - `match_results` (all `nullable=True`): `eligibility_confidence FLOAT`, `eligibility_confidence_level VARCHAR(32)`, `eligibility_evidence JSONB/JSON`.
  - *(Note: Exact filename inside `migrations/versions/` was not listed because directory listing/commands were prohibited — `Unknown or requiring investigation`.)*
- **Dockerfile** (`app/backend/Dockerfile:1-5`):
  - Currently a 5-line placeholder (`FROM python:3.12-slim`, `WORKDIR /app`, comment: `# Minimal placeholder — full production Dockerfile will be completed in Session 12.`), whereas `render.yaml:12-13,42-43` deploys via `uv sync --frozen` and `uv run ...` directly without Docker.
- **Configuration Drift** (`.env.example` vs `config.py` / `render.yaml`):
  - `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, and `SMTP_*` exist in `config.py` and `.env.example`, but `get_ai_provider()` only supports `openai` + fallback and `get_email_provider()` only supports `resend` + console fallback.
  - `VERIFICATION_INTERVAL_HOURS` (`config.py:106`) is scheduled in `worker.py` (`job_freshness_verification`, calling `HackathonWorker.run_verification_cycle()`).

---

## 6. Contract Change Governance Rule

1. **Contract-First Discipline**: No frontend code (`app/frontend/src/lib/api.ts` or any page/component) may assume a route, parameter, field name, enum value, or error payload that is not documented in this file.
2. **Synchronized Updates in Milestones 1–4**: Whenever any Milestone 1–4 backend change adds, renames, deprecates, or modifies an endpoint, query parameter, schema field, enum, auth check, or error envelope, the implementing worker MUST update `docs/FRONTEND_BACKEND_CONTRACT.md` in the same milestone (before Milestone 5 frontend edits begin).
3. **Backward Compatibility & Drift Prevention**:
   - Preserve existing public/owner field aliases or document explicit breaking changes and update TypeScript interfaces (`app/frontend/src/lib/api.ts`) and backend/contract tests in lockstep.
   - Any new endpoint or `.ics` export added in Milestones 1–4 must specify its exact `isPublicRoute` rule in `/api/proxy/[...path]` and its `verify_owner_api_key` requirement here before frontend integration.
   - **Privacy & BFF Proxy Boundary**: `GET /api/v1/hackathons/{hackathon_id}/eligibility` has 3 path segments (`["hackathons", id, "eligibility"]`), so `isPublicRoute` (`pathSegments.length === 2`) rejects unauthenticated calls with `401` and only forwards authenticated `owner_session` requests with `X-Owner-Key`. Public endpoints (`/hackathons`, `/hackathons/filters`, `/hackathons/{id}`, `/sources`, `/health*`) must NEVER read or return `UserPreference` profile fields.
