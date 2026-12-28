# 10 — Build Status (complete working condition; external-only steps listed at the end)

> Updated 23 Dec 2026 on branch `arena/ddd3b0d3-lab-guide-ai` (from `main` @ PR #3 merge),
> plus the Route-A MP4 renderer (docs/11) on the same branch.
> **Verified:** backend pytest **87 passed** (TC-01…TC-11 + Phase 5–8 suites + 5 renderer
> tests + 7 voice-pilot tests + 14 completion tests + 28 LLM-topic tests); frontend `next build` passes (**21 routes**
> incl. `/qa`, `/knowledge`, `/forgot-password`, `/reset-password`,
> `/notifications`, MP4 player on `/videos/[id]`).
> Docker/PostgreSQL/Redis deployments remain unverified in this sandbox (no Docker there) —
> compose + migrations are provided and labelled as such.

## Implemented (working code, on top of the Phase 2–4 MVP)

| Blueprint area | Location | Notes / honest limits |
|---|---|---|
| Auth: rotating refresh tokens + revocation/logout, shorter access tokens, 401 auto-refresh in UI | `auth.py`, `/api/auth/refresh|logout`, `frontend/src/lib/api.js` | Single-use rotation tested incl. reuse rejection. |
| Password reset: single-use 30-min hashed tokens, anti-enumeration responses, all sessions revoked on reset; mail backends smtp/log(dev)/none | `app/mail.py`, `/api/auth/forgot-password|reset-password`, `/forgot-password` + `/reset-password` pages | Tested end-to-end incl. token single-use + old-session revocation (log sink). Production needs real SMTP_* env (`.env.example`); unconfigured → honest 503. |
| OIDC SSO: Authorization Code flow, discovery + JWKS RS256 verification, nonce/state, find-or-create user, `OIDC_ADMIN_GROUP` → platform_admin | `app/oidc.py`, `/api/auth/oidc/status|login|callback`, login-page SSO button + fragment token handoff | Tested against a real RSA-signed mock IdP (3 tests). Disabled-by-default (503) until OIDC_* env set; remaining step is registering values with the university IdP. |
| Rate limiting (login/chat/generate per IP) | `RateLimitMiddleware` in `main.py` | In-memory single-process pilot control. |
| Provider gateway: OpenAI-compatible LLM adapter, edge-tts TTS adapter, ffmpeg render check, storage status | `backend/app/providers.py`, `/api/providers/status`, Admin → Provider status | **Disabled unless configured AND pilot-verified** (`LLM_VERIFIED=1`, `ENABLE_EDGE_TTS=1`). General Tier-3 answers use the LLM only then, always labelled. Browser `speechSynthesis` voice is the working TTS today. |
| **Any-topic LLM lesson videos** (docs/13): topic → approved-DB match serves official record; else LLM-drafted 8-scene script (no invented specs rule) → structural validation → labelled `llm-draft` record on a GEN- draft stub + disclaimer injected into safety callout/final narration → docs/11 render pipeline. LLM key via `backend/.env` (+ Admin connection test, platform_admin) | `services.create_topic_video/validate_topic_scenes/_topic_from_text`, `providers.llm_draft_scenes/_llm_chat`, `POST /api/videos/topic`, assistant video-request hook, Video Library topic form | 10 tests (fake LLM/renderer; persistence+guardrails real). Live smoke: "Centrifuge"/"Autoclave" correctly delegated to approved records; fake-key probe honestly reports sandbox TLS block. Real LLM calls need your key+network. Also fixed: nullable FK guid defaults no longer fabricate UUIDs (`models.guid_col`). |
| Background jobs: persisted job rows, local thread runner, optional Celery path (`USE_CELERY=1`) | `backend/app/jobs.py`, `/api/jobs/generate`, `/api/jobs/{id}` | Generation core re-checks the library (duplicate-safe) in the worker too. Celery path verified in eager mode without a broker (completion tests); a live Redis broker remains a Docker-host step. |
| Script/storyboard downloads + subtitle (VTT) downloads | `/api/videos/{id}/script.json`, `.../subtitles.vtt`, video page buttons | Lessons remain `script_only` until ffmpeg+verified TTS render MP4s (render gate in `providers.py`). |
| **High-quality MP4 lesson renderer** (docs/11): Pillow 1280×720 slides → per-scene verified TTS → FFmpeg H.264 CRF18/AAC128 segments, loudnorm −16 LUFS, fades → concat + duration QA → VTT timed from actual audio; signed-token `<video>` playback + MP4 download | `backend/app/rendering.py`, `try_render_lesson` wired into `run_generation_core`, `/api/videos/{id}/playback-url|file`, video page player | Pipeline verified end-to-end in tests with a test-only tone TTS (5 tests). Real neural voices need `requirements-optional` + `ENABLE_EDGE_TTS=1` pilot (incl. Urdu listen-check). Without ffmpeg/Pillow/TTS the same generation honestly delivers script/storyboard with the reason recorded. |
| **Voice pilot kit** (docs/12): preflight (edge-tts/ffmpeg/TLS network probe), 15 audition clips (EN Christopher/Aria, UR Asad/Uzma, Roman-Urdu labelled English voice × safety/measure/instruct lines), ffmpeg loudness/peak analysis, report.md/json with human listening checklist; configurable voices via `TTS_VOICE_*` env | `backend/app/voice_pilot.py` (`python -m app.voice_pilot`), `providers.tts_voice_for/_edge_synthesize` | 7 tests (network/synthesis mocked; analysis on real ffmpeg clips). Run in this sandbox 23 Dec 2026: speech-service TLS is proxy-blocked here → exit 2, honestly reported. Human listening on an unrestricted network is the remaining step before `ENABLE_EDGE_TTS=1`. |
| Lesson versions Standard/Short/Long | `build_script_scenes(version_type)` | Long adds Deep Dive/Troubleshooting; Short keeps Safety+Summary. |
| Hybrid knowledge search with citations + document upload (.txt/.md/.json/.pdf, ≤1 MB) + reindex on publish | `services.search_knowledge/index_*`, `/api/knowledge/search`, `/api/admin/knowledge/upload`, `/knowledge` page | Dev fusion = TF-IDF keyword + char-ngram (labelled in every result). Postgres deployment uses pgvector per `backend/migrations/001_pgvector.sql` (live run remains a Docker-host step). PDF text extraction via pypdf; scanned-image PDFs rejected honestly (no OCR). |
| Practice questions (PPE/purpose/principle/objective/expected/why-step) from DB fields only | `services.build_questions`, `/api/{equipment,experiments}/{code}/questions`, `Quiz` component on detail + video pages | Deterministic templates; answers cite record + version. |
| Chat SSE streaming + browser voice (mic input + Listen TTS) | `/messages/stream`, assistant page `SpeakButton`/mic | Roman Urdu mic/TTS use English voices in-browser (labelled); native voices depend on provider gate. |
| Notifications (video ready, content published, video flagged → admins) | `services.notify*`, `/api/notifications`, dashboard preview + `/notifications` page | In-app always; email mirror via the same mail backend when SMTP/log configured (best-effort, never breaks the originating op). Push providers remain external. |
| Admin: users & roles, settings (generation kill-switch + budget), usage/cost report (labelled estimates), jobs list | `/api/admin/users|settings|reports|jobs`, Admin page sections | Last-platform-admin and self-deactivate guards included. |
| Content workflow: create draft equipment/experiment → submit-review → publish (author≠approver for non-platform admins), reindex on publish | `/api/admin/equipment|experiments...`, Admin forms | Seed records keep the existing version-bump endpoint for edits. |
| **Phase 6 Website QA**: live HTTP audit runner, HTML a11y/SEO/responsive heuristics, weighted 0–100 scoring with confidence, findings+evidence+fix suggestions, verify-after-rerun (TC-12 mechanics) | `backend/app/qa.py`, `/api/admin/qa/*`, `/qa` dashboard | v1 = HTTP/HTML checks against the running site (base URL configurable, default `http://127.0.0.1:3000`). Playwright screenshots, keyboard/screen-reader passes and real-device widths are the documented 6b upgrade — findings carry confidence + HTML evidence instead of pretending. |
| Production shape: pgvector Postgres image, Redis, MinIO, Dockerfiles, optional-deps file, `.env.example` | `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`, `requirements-optional.txt` | Statically validated here (compose parses, all referenced files exist, app imports under a Postgres URL with the psycopg3 driver — which also caught+fixed a driver mismatch in optional requirements). No Docker in sandbox: the live `docker compose up` run is the remaining step. |

## Remaining external-only steps (code complete; need your infra/accounts/network)
1. **Voice pilot listening + `ENABLE_EDGE_TTS=1`** on an unrestricted network (docs/12) — sandbox egress blocks the speech service (TLS), verified honestly.
2. **Docker host run**: `docker compose up` smoke (Postgres/pgvector live queries, Redis/Celery worker, MinIO) — no Docker in the agent sandbox.
3. **University IdP values**: set `OIDC_*` + register the redirect URI; **SMTP credentials** for production mail (`MAIL_BACKEND=smtp`).
4. **Playwright browser evidence for QA 6b** — browser binaries download from a CDN this sandbox cannot reach; HTTP/HTML v1 audit works today.
5. Real LLM/avatar provider accounts + budget approval (docs/03 §5.5) · real-user testing with consent (simulated/heuristic QA is labelled as such everywhere).

## Demo accounts (seeded, password `student1234`)
student@ / instructor@ / tech@ / admin@labguide.local

## Run locally
See root `README.md` (§Run). Backend: `uvicorn app.main:app --port 8000 --reload` (Python 3.11 venv).
Frontend: `npm install && npm run dev` → http://localhost:3000.
