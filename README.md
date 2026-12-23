# Lab_Guide_AI

Intelligent AI companion for laboratory environments — providing step-by-step protocol guidance, safety checks, and instant Q&A for researchers and students.

**LabGuide AI** is a university virtual laboratory teaching assistant: students browse their lab's
approved equipment and experiments, ask an AI assistant in English, Urdu or Roman Urdu, receive
safety-first explanations grounded in a staff-approved, versioned database, and receive approved
lessons from a Video Library that **always searches before generating** (duplicate generation is
blocked in backend logic and by a database unique index).

## Status

- **Phase 1 — Product blueprint:** complete in [`docs/`](docs/README.md) (PRD, architecture,
  database/API design, multi-agent AI, video/safety governance, UI/UX, website-QA, roadmap, costs).
- **Phase 2–4 MVP core — implemented & tested** on this branch: FastAPI backend + Next.js frontend,
  auth/RBAC, catalogue, grounded assistant (rule-based local engine — no external LLM configured),
  Video Library with duplicate prevention, script/storyboard lessons with subtitles, admin version
  publishing with video invalidation. Honest implemented-vs-deferred map: [`docs/10-BUILD-STATUS.md`](docs/10-BUILD-STATUS.md).
  - Backend tests: **17 passed** (critical cases TC-01…TC-11). Frontend production build passes.

## Run (local dev)

```bash
# Backend (SQLite dev DB auto-created + seeded on first start)
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
JWT_SECRET=dev-secret-at-least-32-chars-long-xx .venv/bin/uvicorn app.main:app --port 8000

# Frontend (proxies /api to the backend server-side; browser uses relative URLs)
cd frontend
npm install
npm run dev        # http://localhost:3000
```

Demo accounts (password `student1234`): `student@labguide.local` (student),
`instructor@labguide.local`, `tech@labguide.local`, `admin@labguide.local`.

Tests: `cd backend && .venv/bin/python -m pytest tests -q`

## Production shape

`docker-compose.yml` (PostgreSQL 16 + Redis + MinIO + API + web) is provided for the production
deployment in `docs/08` Part 24 / `docs/05`. It was **not** exercised in the agent sandbox
(no Docker there) — verify on a Docker host before relying on it. Not yet built: external
LLM/TTS/avatar providers (behind the docs/03 verification gate), MP4 rendering workers,
PostgreSQL/pgvector hybrid retrieval, and the Phase-6 website-QA system.
