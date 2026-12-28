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
- **Phases 2–8 — built at code level** on this branch: FastAPI backend + Next.js frontend (21 routes),
  auth/RBAC with rotating refresh tokens, password reset, optional university OIDC SSO, catalogue +
  draft→review→publish content workflow, grounded assistant with SSE streaming, EN/Urdu/Roman-Urdu
  handling and browser voice, hybrid knowledge search with staff document uploads (**including PDF**),
  Video Library with duplicate prevention + background jobs + script/subtitle downloads, practice
  questions, notifications (+ optional email mirror), admin users/settings/reports, provider gateway
  (LLM/TTS/render — used only when configured **and** pilot-verified), and the Phase-6 website-QA system
  (live audit runner, 0–100 scoring, findings → fix → verify). Honest implemented-vs-external list:
  [`docs/10-BUILD-STATUS.md`](docs/10-BUILD-STATUS.md) — everything is code-complete; what remains is
  running it on real infra (voice-pilot listening, Docker host, IdP/SMTP values).
  - Backend tests: **69 passed** (critical cases TC-01…TC-11 + Phase 5–8 suites + renderer, voice-pilot,
    completion, and LLM-topic suites).
  - **Add your LLM key + any-topic videos** ([`docs/13-LLM-TOPIC-VIDEOS.md`](docs/13-LLM-TOPIC-VIDEOS.md)):
    put `LLM_API_KEY`/`LLM_MODEL` in `backend/.env` (any OpenAI-compatible API), verify with Admin →
    Test LLM connection — then the Video Library can generate lessons for *any* equipment/experiment:
    approved matches serve the official record, new topics become clearly-labelled AI-draft lessons.
  - **Voice pilot kit** ([`docs/12-VOICE-PILOT.md`](docs/12-VOICE-PILOT.md)): `python -m app.voice_pilot`
    auditions the Edge voices (English/Urdu/Roman-Urdu-labelled) with network preflight, loudness
    analysis, and a human listening checklist — run it on your network before `ENABLE_EDGE_TTS=1`.
    Frontend build passes.
  - **High-quality MP4 lessons** ([`docs/11-VIDEO-RENDERING.md`](docs/11-VIDEO-RENDERING.md)): approved
    script → designed 1280×720 slides → per-scene neural narration → FFmpeg H.264/AAC segments with
    loudness normalization and fades → duration QA → subtitles timed from the actual audio → signed-token
    in-browser player. Falls back honestly to script/storyboard when ffmpeg/Pillow/TTS aren't ready.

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

`docker-compose.yml` (pgvector PostgreSQL 16 + Redis + MinIO + API + web) is provided for the production
deployment in `docs/08` Part 24 / `docs/05`, with `backend/migrations/001_pgvector.sql` for hybrid
retrieval on Postgres. It was **not** exercised in the agent sandbox (no Docker there) — verify on a
Docker host before relying on it (compose/Dockerfiles statically validated; live run pending there).
All features are code-complete — what remains needs your infra/accounts/network (see docs/10):
running the voice pilot + `ENABLE_EDGE_TTS=1`, the Docker-host smoke test, IdP (`OIDC_*`) and SMTP
values, and Playwright browser binaries for QA 6b. Copy `.env.example` to get started.
