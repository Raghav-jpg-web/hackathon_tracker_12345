# Hackathon Tracker — Implementation Roadmap

> One phase at a time. Each phase requires explicit user approval before the next begins.

---

## Guiding Principle

**Backend stability first. Frontend last. Deployment last of all.**

No frontend code is built until the backend APIs are fully tested.
No production deployment happens until the full stack is verified.

---

## ✅ Phase 01 — Existing Project Inspection
**Status:** Complete

**What was done:**
- Inspected all existing files and directories
- Verified tool availability (Python, uv, Node.js, npm, git)
- Confirmed Python 3.12 is cached by uv and ready
- Identified what exists vs what is missing
- Created architecture documentation set

**Key finding:** Project structure is correct. No application code yet. No Git repo. No uv environment. No dependencies installed.

---

## 🔜 Phase 02 — Python Environment & Dependency Management

**Goal:** Reproducible Python development environment using uv.

**Deliverables:**
- `app/backend/pyproject.toml` with organized dependency groups and optional extras
- `app/backend/uv.lock` generated and synchronized
- `app/backend/.python-version` pinned to 3.12
- Updated `.env.example` with all required variables including Supabase, owner access, object storage
- Updated `.gitignore`
- Frontend existence confirmed/prepared (no visual UI yet)
- Setup documentation

**Dependencies to configure:**

| Group | Packages |
|---|---|
| Core | fastapi, uvicorn[standard], pydantic, pydantic-settings |
| Database | sqlalchemy, alembic, psycopg[binary] |
| Ingestion | httpx, feedparser, beautifulsoup4, lxml, python-dateutil, rapidfuzz, tenacity |
| Worker | apscheduler |
| **Optional:** document | docling |
| **Optional:** browser | playwright |
| **Optional:** ai | instructor + provider SDK |
| **Optional:** email | provider SDK |
| Dev group | pytest, pytest-cov, ruff, mypy, httpx |

---

## Phase 03 — Supabase Database & Pydantic Foundation

**Goal:** Live Supabase PostgreSQL connection and complete data model.

**Deliverables:**
- SQLAlchemy models for 12 tables
- Alembic initial migration (applied to Supabase)
- Pydantic v2 schemas for all major data types
- Enums for controlled values
- Tests for Pydantic validation
- Database connectivity verified

**Tables:**
1. users
2. user_preferences
3. sources
4. hackathons
5. hackathon_sources
6. hackathon_assets
7. extraction_records
8. match_results
9. user_hackathons
10. notification_preferences
11. notifications
12. ingestion_runs

> Requires Supabase credentials in `.env` before this phase can complete.

---

## Phase 04 — FastAPI Backend Foundation

**Goal:** Working FastAPI application with routing, logging, error handling and health checks.

**Deliverables:**
- FastAPI app with lifespan management
- Pydantic Settings configuration
- Database session management
- `/api/v1/health` and `/api/v1/health/database` endpoints
- Centralized routing, exception handling, CORS
- Structured logging
- Safe error responses

---

## Phase 05 — Modular Ingestion Engine

**Goal:** Source-agnostic ingestion pipeline with mock connector demonstration.

**Deliverables:**
- Common connector interface
- Fetcher, extractor, normalizer, validator, deduplicator modules
- Pydantic schemas for the full ingestion pipeline
- Deduplication strategy using RapidFuzz
- Persistence service
- Mock connector demo: Fetch → Extract → Validate → Normalize → Deduplicate → Persist

---

## Phase 06 — Real Hackathon Source Integrations

**Goal:** Working connectors to real public hackathon platforms.

**Target sources:**
1. Unstop
2. Devfolio
3. Devpost
4. Major League Hacking (MLH)
5. HackerEarth
6. DoraHacks

Each source receives a documented status: Working / Partial / Unavailable / Future.

---

## Phase 07 — Docling, OCR & Visual Extraction

**Goal:** Extract event information from images, posters and PDFs.

**Deliverables:**
- Dedicated document-processing service using Docling
- Image discovery, download, validation, processing pipeline
- OCR extraction with Pydantic validation
- Conflict detection (HTML vs poster data)
- Provenance recording per extracted field
- Worker integration for heavy jobs
- Tests with real image and PDF fixtures

---

## Phase 08 — Public Hackathon Discovery API

**Goal:** Complete public read-only filtering, search, pagination and sorting API.

**Endpoints:**
- `GET /api/v1/hackathons`
- `GET /api/v1/hackathons/{id}`
- `GET /api/v1/hackathons/filters`
- `GET /api/v1/sources`

---

## Phase 09 — Personalization & AI Matching

**Goal:** Owner preference management, eligibility engine and AI-assisted recommendations.

**Endpoints:**
- `GET /api/v1/preferences`
- `PUT /api/v1/preferences`
- `GET /api/v1/recommendations`
- `GET /api/v1/recommendations/{id}`
- `POST /api/v1/recommendations/refresh`

---

## Phase 10 — Background Worker & Notifications

**Goal:** Independent worker with scheduled collection, matching and deadline reminders.

**Endpoints (owner-only):**
- `GET /api/v1/notifications`
- `GET /api/v1/notifications/preferences`
- `PUT /api/v1/notifications/preferences`
- `POST /api/v1/hackathons/{id}/follow`
- `DELETE /api/v1/hackathons/{id}/follow`

---

## Phase 11 — Testing, Security & Backend Hardening

**Goal:** Comprehensive test coverage, security audit and code quality pass before frontend.

**Deliverables:**
- Unit, integration and failure test suites
- Ruff, mypy, pytest, pytest-cov all passing
- Security review (SSRF, file validation, SQL injection, CORS, rate limiting, owner access)
- Backend health report with actual test results

---

## Phase 12 — Attractive Frontend Implementation

**Goal:** Polished public website built on top of the verified backend APIs.

**Pages:**
1. Public homepage
2. Discover (search, filter, sort, paginate)
3. Hackathon detail
4. Recommendations (owner-only)
5. Preferences (owner-only)
6. Followed hackathons (owner-only)
7. Notifications (owner-only)

---

## Phase 13 — Cloud Deployment & Production Readiness

**Goal:** Full deployment to Vercel + Render + Supabase with production verification.

**Deliverables:**
- Supabase production database configured
- FastAPI deployed on Render (web service)
- Worker deployed on Render (background worker)
- Next.js deployed on Vercel
- Owner-only protection verified
- Live URLs documented
- Production-readiness report

---

## Environment Prerequisites by Phase

| Phase | External requirement |
|---|---|
| 02 | None — only local tools |
| 03 | Supabase project created, connection string available |
| 09 | AI provider API key chosen and available |
| 10 | Email provider API key chosen and available |
| 13 | Render account, Vercel account, domain (optional) |
