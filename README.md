# Hackathon Tracker

AI-powered platform that discovers upcoming hackathons, extracts event information (including posters and PDFs), matches opportunities to user preferences, and sends deadline reminders.

## Structure

- `app/frontend/` — Next.js, React, TypeScript, Tailwind CSS
- `app/backend/` — Python, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, `uv`
- `infrastructure/` — Deployment and database configs (`render/`, `vercel/`, `supabase/`)
- `scripts/` — Utility scripts
- `docs/` — Architecture, database, API, deployment, and decision records




# 1. Backend API Server (Terminal 1)
cd C:\Users\ASUS-PC\OneDrive\Desktop\Hackathon-tracker\app\backend
$env:DATABASE_URL="sqlite:///./test.db"
$env:OWNER_API_KEY="test-owner-secret-key-12345"
uv run uvicorn hackathon_tracker.main:app --reload --port 8000

# 2. Frontend Server (Terminal 2)
cd C:\Users\ASUS-PC\OneDrive\Desktop\Hackathon-tracker\app\frontend
$env:BACKEND_URL="http://127.0.0.1:8000"
$env:OWNER_API_KEY="test-owner-secret-key-12345"
npm run dev

# 3. Background Worker (Terminal 3)
cd C:\Users\ASUS-PC\OneDrive\Desktop\Hackathon-tracker\app\backend
$env:DATABASE_URL="sqlite:///./test.db"
uv run python -m hackathon_tracker.worker
