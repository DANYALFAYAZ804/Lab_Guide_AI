# 10 — Build Status (Phase 2–4 MVP core implemented)

> Updated 23 Dec 2026 on branch `arena/9b4f41d6-lab-guide-ai`.
> **Verified this build:** backend pytest **17 passed** (`backend/tests`, critical cases TC-01…TC-11
> from docs/08); frontend `next build` passes (16 routes). Docker Compose/Dockerfiles are **not**
> sandbox-verified (no Docker/FFmpeg/PostgreSQL in the agent environment) — see README.

## Implemented (working code)
| Blueprint item | Location | Notes / honest limits |
|---|---|---|
| Auth + RBAC (student/instructor/technician/content_admin/platform_admin) | `backend/app/auth.py`, `main.py` | PBKDF2-HMAC-SHA256 (600k rounds) stdlib hashing; PyJWT HS256; 12h pilot access tokens. Argon2id + refresh rotation = hardening TODO. |
| Departments/labs/equipment/experiments catalogue (Published-only) | `models.py`, `main.py`, seed (5 equipment, 4 experiments, 2 labs) | SQLite in dev; models are PostgreSQL-portable. One seeded equipment deliberately lacks specifications to demo disclosure. |
| Equipment/experiment detail (safety-first, parts, principle, steps w/ why+safety, formulas, mistakes) | frontend pages + API | Missing fields render disclosure text, never invented content. |
| Assistant: intents, language detection (EN/Urdu/Roman Urdu), entity resolution, clarify, confirm-before-video, multi-experiment choice | `services.py` + `main.py handle_message` | **Rule-based local engine** — no external LLM key in this environment; responses carry `provider: rule-based-local` and source citations. LLM gateway (docs/02 §10.2) is the Phase-3 upgrade path behind the same interfaces. |
| Safety interrupts (injury TC-11, unsafe shortcut TC-10), high-risk verbatim warning | `services.py` | Deterministic keyword + record checks. |
| Safety validation (deterministic: PPE present, warning present, unsafe phrases) | `services.validate_safety_content` | Blocks generation when PPE missing (TC-09). LLM review layer = later phase. |
| Video Library + decision service + DB partial unique indexes | `services.decide_video/create_script_video`, `models.Video` indexes | TC-01 exact-serve/no-duplicate, TC-03 similar-offer, TC-02 generate-once all test-covered. |
| Script/storyboard generation (8 segments, safety before overview, WebVTT subtitles) | `services.build_script_scenes`, `/videos/[id]` page | Delivered as `kind=script_only` — **no MP4 rendering** (no FFmpeg/provider key here); UI says so honestly (TC-06/07 doctrine). Route-A FFmpeg render + TTS = next build step. |
| Version bump admin → videos Outdated (safety hard-invalidation) | `PATCH /api/admin/equipment/{code}` | TC-04/05 test-covered. Reactivation blocked on safety-hash mismatch or duplicate key. |
| Feedback/flag → unservable; history; saved resources | `/api/feedback`, `/api/history`, `/api/saved` | Aggregate `times_served` only; no requester attribution on videos. |
| Admin dashboard (overview counts, video status, flags, publish version) | `/admin` page | Basic Phase-2 admin per blueprint. |
| Audit/agent logs | `AuditRecord`, `AgentExecutionLog` rows written on key actions | Retention jobs = ops TODO. |

## Deferred (planned, not yet built — do not mistake for done)
- External LLM/TTS/avatar/text-to-video providers (verification gate docs/03 §5.5 still applies; needs API keys + budget approval).
- MP4 rendering pipeline (FFmpeg/Remotion), Celery workers, Redis, object storage/MinIO, CDN — Docker files provided, unverified here.
- PostgreSQL + pgvector hybrid retrieval (SQLite dev uses keyword/token resolution; `knowledge_chunks.embedding` reserved).
- SSE chat streaming (current: request/response JSON), practice-question auto-generation, voice, SSO (Phase 7).
- Phase 6 website-QA system (Playwright/Lighthouse scoring dashboard, TC-12) — next after deployment hardening.
- Tailwind (frontend currently uses token-based `globals.css` implementing the docs/06 design tokens directly).

## Demo accounts (seeded)
All password `student1234`: student@ / instructor@ / tech@ / admin@labguide.local

## Run locally
See root `README.md` (§Run).
