# Hackathon Tracker — Project Architecture & Structure

This document records the agreed project structure and architecture so every session stays consistent.

---

## High-Level Stack

- **Frontend:** Next.js, React, TypeScript, Tailwind CSS (`app/frontend/`) — deployed on **Vercel** (`infrastructure/vercel/`)
- **Backend:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, `uv` (`app/backend/`) — deployed on **Render** (`infrastructure/render/`)
- **Database:** PostgreSQL hosted on **Supabase** (`infrastructure/supabase/migrations/`)
- **Background Worker:** Independent Python process using APScheduler (`app/backend/src/hackathon_tracker/worker/`)
- **Document & Visual Extraction:** Docling + OCR (`app/backend/src/hackathon_tracker/document_processing/`)
- **AI & Email Integrations:** Interchangeable provider interfaces (`app/backend/src/hackathon_tracker/integrations/`)

---

## Project Directory Structure

```text
Hackathon-tracker/
├── app/
│   ├── frontend/
│   │   ├── public/
│   │   ├── src/
│   │   │   ├── app/
│   │   │   ├── components/
│   │   │   ├── features/
│   │   │   │   ├── discovery/
│   │   │   │   ├── recommendations/
│   │   │   │   ├── preferences/
│   │   │   │   └── notifications/
│   │   │   ├── services/
│   │   │   ├── hooks/
│   │   │   ├── types/
│   │   │   └── lib/
│   │   └── package.json
│   │
│   └── backend/
│       ├── src/
│       │   └── hackathon_tracker/
│       │       ├── main.py
│       │       ├── config.py
│       │       ├── api/
│       │       ├── core/
│       │       ├── database/
│       │       ├── schemas/
│       │       ├── modules/
│       │       │   ├── discovery/
│       │       │   ├── personalization/
│       │       │   ├── matching/
│       │       │   └── notifications/
│       │       ├── ingestion/
│       │       │   ├── connectors/
│       │       │   ├── fetchers/
│       │       │   ├── extractors/
│       │       │   ├── normalization/
│       │       │   ├── validation/
│       │       │   └── deduplication/
│       │       ├── document_processing/
│       │       ├── integrations/
│       │       │   ├── ai/
│       │       │   └── email/
│       │       ├── worker/
│       │       │   ├── scheduler.py
│       │       │   ├── registry.py
│       │       │   └── tasks/
│       │       └── utils/
│       ├── tests/
│       ├── migrations/
│       ├── pyproject.toml
│       ├── uv.lock
│       └── Dockerfile
│
├── infrastructure/
│   ├── render/
│   ├── vercel/
│   └── supabase/
│       └── migrations/
│
├── scripts/
├── docs/
│   ├── architecture/
│   ├── database/
│   ├── api/
│   ├── deployment/
│   └── decisions/
│
├── .env.example
├── .gitignore
└── README.md
```

---

## Core Architectural Rules

1. **Modular monolith** for the Python backend (no microservices).
2. **Worker is independent** of FastAPI.
3. **Frontend never connects directly to the database** — all data goes through the FastAPI backend.
4. **Pydantic v2** is used at every system boundary (config, API, ingestion, Docling, AI, worker, notifications).
5. **No hardcoded secrets** — use environment variables and `.env.example`.
6. **Backend stability first** — frontend UI is built last after backend APIs are stable.
