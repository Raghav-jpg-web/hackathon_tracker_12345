# Hackathon Tracker — Architecture Decisions

> This log records significant technical decisions, the reasoning behind each, and any open questions.

---

## Decision Log

---

### ADR-001 — Cloud Platform Selection

**Date:** Phase 01
**Status:** Accepted

**Decisions:**
- **Frontend:** Vercel — optimized for Next.js, free tier available, automatic deployments
- **Backend:** Render — simple Python web service and background worker deployment
- **Database:** Supabase — managed PostgreSQL with connection pooling, free tier available

**Reasoning:** This combination avoids Docker on the developer's machine, provides generous free tiers, and deploys the full stack without DevOps complexity.

**Replaces:** Previous local Docker Compose approach.

---

### ADR-002 — Modular Monolith over Microservices

**Date:** Phase 01
**Status:** Accepted

**Decision:** One Python backend application (modular monolith). No microservices.

**Reasoning:**
- Single-owner tool during initial development
- Microservices add operational complexity for no early benefit
- Internal modules are cleanly separated — can split later if genuinely needed

---

### ADR-003 — Python 3.12 as the Backend Target

**Date:** Phase 01
**Status:** Accepted

**Decision:** Pin the backend to Python 3.12 via `.python-version` and `pyproject.toml`.

**Reasoning:**
- Stable long-term-supported version
- Python 3.12 is already cached by uv on this machine — no download needed
- All target libraries support 3.12
- Avoids compatibility risk from 3.13/3.14 with less-tested libraries like Docling

---

### ADR-004 — uv for Dependency Management

**Date:** Phase 01
**Status:** Accepted

**Decision:** uv exclusively. No pip, conda or poetry.

**Reasoning:**
- Significantly faster than pip
- Handles virtual environments and lockfiles in one tool
- `uv.lock` provides reproducible installs across local dev and cloud deployments

---

### ADR-005 — APScheduler for Background Jobs (Initial)

**Date:** Phase 01
**Status:** Accepted (revisable)

**Decision:** APScheduler for the initial worker implementation.

**Reasoning:**
- Lightweight, no separate broker service required
- Sufficient for the initial feature set
- Redis and Celery deferred until genuinely needed

---

### ADR-006 — Interchangeable AI Provider

**Date:** Phase 01
**Status:** Accepted

**Decision:** Abstract AI provider interface. Provider is selected via environment variable.

**Reasoning:** Avoids vendor lock-in. Provider choice can change as the project evolves.

---

### ADR-007 — No Public Authentication in Initial Version

**Date:** Phase 01
**Status:** Accepted

**Decision:** No public user registration or multi-user auth. One owner profile in the database. Owner-only endpoints must be protected by an appropriate mechanism before public deployment.

**Reasoning:** Authentication adds significant complexity out of scope for the initial product. The database schema uses a `users` table so multi-user support can be added cleanly later.

---

### ADR-008 — Supabase Connection Pooling

**Date:** Phase 01
**Status:** To be confirmed in Phase 03

**Decision (pending):** Supabase supports three connection modes:
- **Direct connection** — standard PostgreSQL, works with SQLAlchemy but limited connections on free tier
- **Session pooler** — PgBouncer in session mode, recommended for most use cases
- **Transaction pooler** — for serverless functions; incompatible with Alembic migrations

**Action required in Phase 03:** Confirm which Supabase connection mode works correctly with SQLAlchemy 2.0 and Alembic, and document the correct `DATABASE_URL` format for each.

---

### ADR-009 — Git Repository Not Yet Initialized

**Date:** Phase 01
**Status:** Action required

**Current state:** Project directory exists but no `.git` folder. Git 2.56 is available.

**Action:** Initialize Git at the start of Phase 02, before creating any project files.

---

## Open Questions

| Question | Needed by | Priority |
|---|---|---|
| Which Supabase connection mode for SQLAlchemy + Alembic? | Phase 03 | 🔴 Required |
| Which AI provider to use initially? | Phase 09 | 🟡 Required |
| Which email provider for notifications? | Phase 10 | 🟡 Required |
| Object storage provider for documents/images? | Phase 07/13 | 🟡 Required |
| Owner protection mechanism for production? | Phase 13 | 🟡 Required |
