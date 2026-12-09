# Hackathon Tracker — Project Blueprint

> Last updated: Phase 01 — Existing Project Inspection

---

## What is Hackathon Tracker?

A **publicly accessible, AI-assisted hackathon discovery platform** that:

- Automatically collects upcoming hackathons from multiple public platforms
- Extracts event information from websites, images, posters and PDFs
- Normalizes, deduplicates and validates all collected data
- Lets anyone browse and filter hackathons without an account
- Provides one owner with personalized AI recommendations, eligibility checks and deadline reminders

---

## Who Uses It?

| User type | What they can do |
|---|---|
| **Anyone (public)** | Browse hackathons, search, filter, view event details, follow registration links |
| **Owner (you)** | All public features + set preferences, get AI recommendations, follow events, receive deadline reminders, trigger administrative ingestion |

> No public registration. No multi-user accounts. One owner profile in the database.

---

## Final Features (In Scope)

| Feature | Description |
|---|---|
| A. Hackathon Discovery | Automated collection from 6+ platforms |
| B. Personalization | Owner preferences and eligibility checking |
| C. AI Matching | Relevance scoring + recommendation explanations |
| E. Deadline Notifications | Email reminders at 7, 3 and 1 day before deadlines |

---

## Postponed Features

- Public user registration / accounts
- Full participation tracking
- Team formation
- Conversational AI assistant
- Mobile applications

---

## Final Technology Stack

### Frontend — hosted on Vercel
| Technology | Purpose |
|---|---|
| Next.js | React framework with file-based routing |
| React | UI component library |
| TypeScript | Type-safe JavaScript |
| Tailwind CSS | Utility-first styling |

### Backend — hosted on Render (web service)
| Technology | Purpose |
|---|---|
| Python 3.12 | Primary language |
| FastAPI | Web API framework |
| Pydantic v2 | Data validation at every system boundary |
| SQLAlchemy 2.0 | Database ORM |
| Alembic | Database schema migrations |
| uv | Python dependency and environment manager |

### Database — Supabase hosted PostgreSQL
| Technology | Purpose |
|---|---|
| PostgreSQL | Primary relational database |
| Supabase | Managed PostgreSQL hosting with connection pooling |

### Background Worker — hosted on Render (background worker service)
| Technology | Purpose |
|---|---|
| APScheduler | Runs scheduled tasks independently of FastAPI |
| Independent Python process | Separate deployment from web service |

### Data Collection
| Technology | Purpose |
|---|---|
| HTTPX | Async-capable HTTP client |
| feedparser | RSS and Atom feed parsing |
| BeautifulSoup4 + lxml | HTML parsing |
| python-dateutil | Date string parsing |
| RapidFuzz | String similarity for deduplication |
| tenacity | Retry logic for failed requests |
| Playwright | Browser automation for JS-rendered pages (when permitted) |

### Document & Visual Extraction
| Technology | Purpose |
|---|---|
| Docling | Document and image processing, OCR |

### AI Integration
| Technology | Purpose |
|---|---|
| Provider-agnostic interface | AI provider is swappable via environment variable |
| Instructor (optional extra) | Returns Pydantic-validated structured output from AI |

### Testing & Quality
| Technology | Purpose |
|---|---|
| pytest + pytest-cov | Test runner and coverage reporting |
| Ruff | Linter and formatter |
| mypy | Static type checker |

---

## High-Level Cloud Architecture

```
┌──────────────────────────────────────────────────────────┐
│           Public Browser (Anyone)                        │
│           Next.js Frontend  ←  hosted on Vercel          │
└─────────────────────────┬────────────────────────────────┘
                          │  HTTPS / JSON
                          ▼
┌──────────────────────────────────────────────────────────┐
│           FastAPI Backend  ←  hosted on Render           │
│                                                          │
│  GET /api/v1/hackathons   → public, read-only            │
│  GET /api/v1/preferences  → owner-only, protected        │
│  GET /api/v1/recommendations → owner-only                │
│  GET /api/v1/notifications   → owner-only                │
└──────────────────┬───────────────────────────────────────┘
                   │
       ┌───────────┴────────────┐
       ▼                        ▼
┌────────────────┐   ┌─────────────────────────────────────┐
│  Supabase      │   │  Background Worker  ← Render worker  │
│  PostgreSQL    │   │  - APScheduler                       │
│  (all data)    │   │  - Hackathon collection (every 4-6h) │
└────────────────┘   │  - Docling / OCR heavy processing    │
                     │  - Deadline reminder dispatch        │
                     └─────────────────────────────────────┘
```

---

## Existing Project Structure (Phase 01 verified)

```
Hackathon-tracker/
├── app/
│   ├── frontend/
│   │   ├── public/                  ← static assets
│   │   ├── src/
│   │   │   ├── app/                 ← Next.js App Router pages
│   │   │   ├── components/          ← shared UI components
│   │   │   ├── features/
│   │   │   │   ├── discovery/
│   │   │   │   ├── recommendations/
│   │   │   │   ├── preferences/
│   │   │   │   └── notifications/
│   │   │   ├── services/            ← API communication layer
│   │   │   ├── hooks/               ← custom React hooks
│   │   │   ├── types/               ← TypeScript interfaces
│   │   │   └── lib/                 ← shared utilities
│   │   └── package.json             ← minimal placeholder
│   │
│   └── backend/
│       ├── src/
│       │   └── hackathon_tracker/
│       │       ├── main.py          ← placeholder
│       │       ├── config.py        ← placeholder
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
│       │       │   ├── scheduler.py ← placeholder
│       │       │   ├── registry.py  ← placeholder
│       │       │   └── tasks/
│       │       └── utils/
│       ├── tests/
│       ├── migrations/              ← Alembic migrations go here
│       ├── pyproject.toml           ← placeholder (empty deps)
│       ├── uv.lock                  ← MISSING — generated in Phase 02
│       └── Dockerfile               ← minimal placeholder
│
├── infrastructure/
│   ├── render/                      ← Render deployment config
│   ├── vercel/                      ← Vercel deployment config
│   └── supabase/
│       └── migrations/              ← Supabase SQL migrations (optional)
│
├── scripts/                         ← utility scripts
├── docs/
│   ├── architecture/                ← this document lives here
│   ├── database/
│   ├── api/
│   ├── deployment/
│   └── decisions/
│
├── .env.example                     ← exists, needs expansion in Phase 02
├── .gitignore                       ← exists, needs expansion in Phase 02
└── README.md                        ← exists, minimal
```

---

## Development Phase Order

| Phase | Topic | Status |
|---|---|---|
| 01 | Existing Project Inspection | ✅ Complete |
| 02 | Python Environment & Dependency Management | 🔜 Next |
| 03 | Supabase Database & Pydantic Foundation | ⬜ |
| 04 | FastAPI Backend Foundation | ⬜ |
| 05 | Modular Ingestion Engine | ⬜ |
| 06 | Real Hackathon Source Integrations | ⬜ |
| 07 | Docling, OCR & Visual Extraction | ⬜ |
| 08 | Public Hackathon Discovery API | ⬜ |
| 09 | Personalization & AI Matching | ⬜ |
| 10 | Background Worker & Notifications | ⬜ |
| 11 | Testing, Security & Backend Hardening | ⬜ |
| 12 | Attractive Frontend Implementation | ⬜ |
| 13 | Cloud Deployment & Production Readiness | ⬜ |
