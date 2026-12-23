# 05 - System Architecture, Database Design and API Specification
### Parts 14-16

## PART 14 - Complete System Architecture

### 14.1 Technology comparison and recommendation

| Layer | Options compared | Recommendation (MVP) | Justification |
|-------|------------------|----------------------|---------------|
| Frontend | React SPA vs Next.js; TS vs JS; Tailwind vs CSS-in-JS | **Next.js 15 (App Router) + React 19 + TypeScript + Tailwind CSS** + accessible component primitives (Radix/shadcn-style) | SSR/SEO for landing, client islands for chat/player; Next.js 15 shipped React 19 support (15.1 stable components); one TS codebase for web |
| Backend | FastAPI (Python) vs Node (Nest/Express) | **Python 3.12 + FastAPI modular monolith** (SQLAlchemy 2, Alembic, Pydantic) | Best fit: ML/LLM/TTS ecosystem in-process, auto OpenAPI, async; Python also runs workers. Node alternative is fine but splits stacks |
| Database | PostgreSQL vs MySQL; +pgvector vs dedicated vector DB | **PostgreSQL 16 + pgvector + FTS** (`02 10`) | One transactional store for relational + hybrid search; dedicated vector DB only on measured need |
| Cache/queue | Redis; Celery vs RQ/arq | **Redis + Celery** (video gen, indexing, audits, emails) | Durable jobs with retries/visibility; Redis also rate-limit/cache |
| Storage/media | Local disk vs S3-compatible | **S3-compatible object storage** (MinIO locally; S3/R2-class in prod) + CDN + FFmpeg transcode ladders (480p/720p, poster, HLS optional) | Signed URLs, lifecycle, cost control |
| AI models | Hosted (OpenAI/Anthropic/Groq-class) vs open-source self-host | **Provider gateway interface**; hosted cheap+strong tiers at MVP, swap by eval/cost (`02 10.2`) | No lock-in; prices volatile - re-verify at procurement |
| Video | Route-A internal render vs avatar vs text-to-video | **Route-A MVP**, others behind gate (`03 5.5`) | Accuracy/cost control for safety content |
| Auth | DIY JWT vs hosted (Clerk/Auth.js-class) vs university SSO | Email+password (Argon2id, JWT access + rotating httpOnly refresh); SSO/OIDC in Phase 7 | Pilot speed without surrendering user data; SSO-ready claims design |
| Infra | Docker Compose (single VM) -> managed PaaS | **Docker Compose pilot**; production: managed PG/Redis/object storage, 2+ app replicas, GitHub Actions CI/CD | Cost-conscious MVP, clear scale path; Sentry-class error tracking + structured logs |

### 14.2 System context and deployment views

```mermaid
flowchart TB
  subgraph Client[Browser / phone]
    WEB[Next.js web app]
  end
  subgraph App[App tier - Docker]
    API[FastAPI modular monolith<br/>auth, catalogue, chat, video-decision, admin]
    WORK[Celery workers<br/>render, TTS, subtitles, indexing, version-audit, QA]
  end
  subgraph Data[Data tier]
    PG[(PostgreSQL 16<br/>relational + pgvector + FTS)]
    RD[(Redis<br/>queue/cache/rate-limit)]
    OBJ[(S3-compatible objects<br/>video, audio, subtitles, docs)]
  end
  EXT[LLM/TTS provider APIs<br/>behind gateway + verification gate]
  CDN[CDN]
  WEB -->|HTTPS JSON/SSE streaming| API
  API --> PG
  API --> RD
  API --> OBJ
  WORK --> PG
  WORK --> OBJ
  WORK --> EXT
  API --> EXT
  OBJ --> CDN --> WEB
```

Monolith modules (each deployable later without rewrite): `identity, catalogue, knowledge,
conversation, video_library, video_render, safety, admin, qa_audit, notifications, reporting`.
No microservices in MVP: the expensive failure modes here are content correctness and cost, not
scale; service boundaries are drawn so extraction is possible (video render + QA already async).

### 14.3 Request flows (summary)
- **Browse/detail:** Next.js server components -> FastAPI catalog APIs (Published-only for students).
- **Chat:** HTTPS POST -> Orchestrator state machine -> retrieval -> explanation -> safety verdict
  -> SSE-streamed answer with source chips. Video actions call `VideoDecisionService` (`03 5.2`).
- **Generation:** decision=generate -> Celery job -> script/safety -> render/TTS -> subtitle QA ->
  store+checksum -> Active -> student notified/inbox + next chat turn serves it. Failures degrade
  to script fallback with accurate status (`03 5.6`).

## PART 15 - Database Schema and ER Diagrams

### 15.1 Interacting tables (31 requested + feedback/saved/history)
`users, roles, user_roles, departments, laboratories, equipment, equipment_aliases,
equipment_components, experiments, experiment_equipment (M:N join), experiment_steps,
experiment_formulas (or JSONB on steps - normalized `experiment_calculations`), safety_info,
ppe_requirements, content_versions, videos, video_scripts, storyboards, video_subtitles,
video_generation_jobs, video_status_history, conversation_sessions, conversation_messages,
knowledge_sources, knowledge_chunks, audit_records, agent_execution_logs, website_audit_sessions,
website_audit_findings, issue_evidence, fix_suggestions, verification_results, notifications,
system_settings, feedback_flags, saved_resources, learning_history`.

Key relationships (text ERD; Mermaid below for the core):
- Department 1-N Laboratory 1-N Equipment; Department/Lab 1-N Experiment.
- Equipment M-N Experiment via `experiment_equipment(equipment_id, experiment_id, role, quantity_note)`.
- Equipment 1-N Components / Aliases / Safety_Info(1-1 current + history via versions).
- Experiment 1-N Steps (ordered) / Calculations.
- Every catalogue row -> `content_versions` history (immutable snapshots/pointers; publish = new version).
- Video -> Equipment, optional Experiment, Script, Storyboard, Subtitles(1-N by language), Jobs(1-N), StatusHistory(1-N).
- User 1-N Sessions 1-N Messages; User 1-N History/Saved/Notifications/Flags(created).
- QA: AuditSession 1-N Findings 1-N Evidence / FixSuggestions / VerificationResults.

```mermaid
erDiagram
  DEPARTMENT ||--o{ LABORATORY : has
  LABORATORY ||--o{ EQUIPMENT : houses
  LABORATORY ||--o{ EXPERIMENT : hosts
  EQUIPMENT ||--o{ EQUIPMENT_COMPONENT : has_parts
  EQUIPMENT ||--o{ EQUIPMENT_ALIAS : aka
  EQUIPMENT ||--o{ EXPERIMENT_EQUIPMENT : required_by
  EXPERIMENT ||--o{ EXPERIMENT_EQUIPMENT : requires
  EXPERIMENT ||--o{ EXPERIMENT_STEP : steps
  EQUIPMENT ||--o{ SAFETY_INFO : safety
  EQUIPMENT ||--o{ PPE_REQUIREMENT : needs
  EQUIPMENT ||--o{ CONTENT_VERSION : versions
  EXPERIMENT ||--o{ CONTENT_VERSION : versions
  EQUIPMENT ||--o{ VIDEO : lessons
  EXPERIMENT ||--o{ VIDEO : lessons
  VIDEO ||--o{ VIDEO_SUBTITLE : captions
  VIDEO ||--o{ VIDEO_GENERATION_JOB : made_by
  VIDEO ||--o{ VIDEO_STATUS_HISTORY : status_of
  USER ||--o{ CONVERSATION_SESSION : chats
  CONVERSATION_SESSION ||--o{ CONVERSATION_MESSAGE : contains
  USER ||--o{ LEARNING_HISTORY : views
  USER ||--o{ SAVED_RESOURCE : saves
  WEBSITE_AUDIT_SESSION ||--o{ WEBSITE_AUDIT_FINDING : yields
  WEBSITE_AUDIT_FINDING ||--o{ ISSUE_EVIDENCE : evidence
  WEBSITE_AUDIT_FINDING ||--o{ FIX_SUGGESTION : fixes
  WEBSITE_AUDIT_FINDING ||--o{ VERIFICATION_RESULT : verified_by
```

### 15.2 Essential SQL (PostgreSQL 16) - pattern for all tables shown on core tables

```sql
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE equipment (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  code          TEXT NOT NULL UNIQUE,               -- e.g. EQ-PHY-003
  name_en       TEXT NOT NULL,
  name_ur       TEXT,
  department_id UUID NOT NULL REFERENCES departments(id),
  laboratory_id UUID NOT NULL REFERENCES laboratories(id),
  category      TEXT NOT NULL,
  description   TEXT NOT NULL DEFAULT '',
  safety_level  TEXT NOT NULL CHECK (safety_level IN ('low','medium','high')),
  status        TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft','in_review','published','archived')),
  current_version INT NOT NULL DEFAULT 1,
  created_by    UUID REFERENCES users(id),
  updated_by    UUID REFERENCES users(id),
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE experiment_equipment (
  experiment_id UUID NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
  equipment_id  UUID NOT NULL REFERENCES equipment(id),
  role          TEXT NOT NULL CHECK (role IN ('required','optional')),
  quantity_note TEXT,
  PRIMARY KEY (experiment_id, equipment_id, role)
);

CREATE TABLE videos (
  id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  equipment_id         UUID NOT NULL REFERENCES equipment(id),
  experiment_id        UUID REFERENCES experiments(id),        -- NULL = equipment-only lesson
  language             TEXT NOT NULL CHECK (language IN ('en','ur','roman-ur')),
  version_type         TEXT NOT NULL CHECK (version_type IN ('standard','short','long')),
  kind                 TEXT NOT NULL CHECK (kind IN ('video','script_only')),
  status               TEXT NOT NULL DEFAULT 'flagged'
                       CHECK (status IN ('active','outdated','flagged')),
  content_version_used JSONB NOT NULL,   -- {equipment: v, experiment: v, safety_hash: ...}
  file_ref             TEXT,              -- object-storage key, set only after checksum confirm
  script_ref           TEXT,
  storyboard_ref       TEXT,
  duration_seconds     INT,
  provider             TEXT,
  times_served         INT NOT NULL DEFAULT 0,
  created_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Duplicate-prevention backstop (03 5.2): at most one ACTIVE video per matching key.
CREATE UNIQUE INDEX videos_one_active_per_key
  ON videos (equipment_id, COALESCE(experiment_id,'00000000-0000-0000-0000-000000000000'),
             language, version_type)
  WHERE status = 'active';
```

Remaining tables follow the same conventions (UUID PKs, `created_at/updated_at`, FK + CHECK
constraints, no hard deletes on catalogue/video rows - archive/flag instead). `knowledge_chunks`
adds `embedding vector(N)` (N fixed by chosen embedding model) + `tsv tsvector` + HNSW/GIN indexes
and metadata `(source_id, equipment_id, experiment_id, content_version, language, status)`.

**Indexing:** FK indexes everywhere; catalogue browse (`status, laboratory_id, category`,
 trigram on names/aliases for fuzzy EN/Roman-Urdu); FTS GIN on chunks; HNSW on embeddings;
`videos(status, equipment_id, experiment_id, language, version_type)` for the decision query.
**Versioning:** publish increments `current_version`, writes immutable `content_versions` row
(field snapshot incl. safety hash); video invalidation compares hashes (`03 5.3`).
**Validation:** CHECK + FK + service-layer schema validation; migrations only (Alembic).
**Retention:** chat transcripts kept per institution policy (pilot default 12 months, then purge);
`agent_execution_logs` 6 months; audit records retained long-term (they are the compliance trail);
deleted users anonymised, their flags retained de-identified.

## PART 16 - API Specification (summary; OpenAPI generated from FastAPI is normative)

Auth: `Authorization: Bearer <access>` except login/register/refresh/public-catalogue flags per
endpoint. Errors: `{error:{code,message,details}}` with 400/401/403/404/409/422/429/5xx.
SSE for chat streaming (`text/event-stream`). All list endpoints paginate + filter.

| Group | Method Endpoint | Auth | Purpose |
|-------|-----------------|------|---------|
| Auth | POST `/auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `/auth/password-reset/*` | public/refresh | identity lifecycle |
| Users/Roles | GET/POST/PATCH `/admin/users`, `/admin/roles`, `/admin/users/{id}/roles` | platform admin | RBAC admin |
| Org | GET `/departments`, `/laboratories` (+filter published counts) | any user | browse scaffolding |
| Equipment | GET `/equipment?lab=&dept=&category=&q=` , GET `/equipment/{code}` | any/Published-only | Module B |
| Experiments | GET `/experiments?...`, GET `/experiments/{code}` | any/Published-only | Module C |
| Chat | POST `/conversations`, POST `/conversations/{id}/messages` (SSE), POST `.../confirm`, `.../select` | student+ | state machine (`02 8.1`) |
| Knowledge | POST `/knowledge/search` (internal; cited chunks) | service | hybrid retrieval |
| Video lib | GET `/videos/search?equipment=&experiment=&language=&version_type=` | student+ | **decision input - search first** |
| Video | POST `/videos/decide` -> serve/offer/generate/script; POST `/videos/generate`; GET `/videos/jobs/{id}`; GET `/videos/{id}` (playback + subtitle), POST `/videos/{id}/flag` | student+/roles | `03` flows |
| Subtitles | GET `/videos/{id}/subtitles?lang=` | student+ | WebVTT |
| Feedback | POST `/feedback`, GET `/admin/feedback` | student+/admin | triage queue |
| Admin catalogue | CRUD `/admin/equipment`, `/admin/experiments`, links, steps, safety, PPE; POST `.../submit-review`, `.../publish`, `.../archive` | content admin/tech/instructor | approval workflow |
| Admin videos | GET `/admin/videos?status=`, POST `/admin/videos/{id}/flag|reactivate|retire`, GET `/admin/video-audit` | content admin | `03 5.3` |
| Versions | GET `/admin/versions?entity=` | admin | history/diff |
| QA audit | POST `/qa/sessions`, GET `/qa/sessions/{id}`, `/findings`, POST `/qa/findings/{id}/fix-suggestion`, `/verification` | platform admin | `07` |
| Reports | GET `/admin/reports/usage`, `/cost`, `/reuse` | admin | aggregates only |
| Settings | GET/PATCH `/admin/settings` (provider flags, budgets - secrets never returned) | platform admin | ops |

**Example - video decision request/response:**
```json
POST /videos/decide
{"equipment_code":"EQ-PHY-003","experiment_code":"EXP-PHY-011","language":"roman-ur","version_type":"standard"}
200 {"decision":"serve","video_id":"…","status":"active","content_versions":{"equipment":4,"experiment":2},
     "subtitles":["roman-ur","en"],"duration_seconds":412}
200 {"decision":"offer_similar","options":[{"language":"en","version_type":"standard","video_id":"…"}],
     "can_generate_new":true}
200 {"decision":"script_fallback","reason":"generation_unavailable",
     "script_id":"…","storyboard_id":"…","message":"Video generation is unavailable right now. Here is the complete lesson script and storyboard."}
```
**Background jobs:** `render_video, tts_narrate, build_subtitles, index_document, version_audit,
qa_browser_audit, notify_ready` - idempotent, keyed by entity+version, exponential backoff, dead-letter to admin queue.
