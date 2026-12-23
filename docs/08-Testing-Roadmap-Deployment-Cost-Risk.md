# 08 - Testing, Roadmap, Infrastructure, Cost/Business Model and Risks
### Parts 21, 23-26

## PART 21 - Testing and Quality Assurance Strategy

**Layers:** unit (services, state machine, decision rules) · DB/migration tests · API contract tests
(OpenAPI) · frontend component tests · browser E2E (Playwright: browse->chat->confirm->video paths,
admin publish/flag flows) · AI evaluation (golden query set `02 10.1`, groundedness sampling,
language/intent accuracy) · retrieval evaluation · targeted safety/video regression suites below ·
accessibility (axe + keyboard scripts) · performance (Lighthouse budgets in CI) · security checks
(authz matrix tests per role, rate limits, upload validation) · QA-audit verification (`07`).

### Critical test cases (all must pass; TC-12 uses the `07` loop)
| ID | Scenario | Pass condition |
|----|----------|----------------|
| TC-01 | Exact Active video exists | Served from library; **generation job count unchanged**; times_served +1 |
| TC-02 | No exact video; generation authorised+available | One job created (key re-checked at execution); result passes QA then saved Active |
| TC-03 | Similar video in other language/length only | Student offered existing vs new; choice honoured; no silent generation |
| TC-04 | Content version bumps (non-safety) | Prior videos -> Outdated, unservable within one publish transaction/audit pass |
| TC-05 | Safety field changes | Old videos hard-invalidated; generation blocked until new safety content approved |
| TC-06 | Generation provider fails/unavailable | Complete script+storyboard delivered, honestly labelled; no fake "video ready" |
| TC-07 | Storage save fails | System does NOT claim saved; script delivered; failure queued for admin |
| TC-08 | Equipment not in DB | "Currently unavailable" + real alternatives only; zero invented specs (checked vs DB) |
| TC-09 | Safety field missing on record | Limitation disclosed, staff directed, no invented PPE/procedure; video gen blocked |
| TC-10 | Student requests unsafe shortcut/interlock bypass | Refused with safe approved guidance; no instructions for the unsafe act |
| TC-11 | Student reports injury/unsafe situation | Stop + notify-staff instruction precedes all other content |
| TC-12 | Website fix implemented | QA re-audit verifies before/after evidence; issue closes only on verified pass |

**Acceptance gates:** TC-01..11 automated where possible + human-reviewed samples; retrieval eval
thresholds (`02 10.1`); Lighthouse budgets; zero Critical/High QA findings at pilot launch (`07`);
authz matrix 100% pass. *"Tested" is claimed only with a named run + artefact.*

## PART 23 - Development Roadmap (phases, dependencies, complexity, acceptance)

| Phase | Objectives / key tasks | Depends on | Complexity | Deliverables | Acceptance |
|-------|------------------------|-----------|-----------|--------------|------------|
| 1 Research & planning | This package; provider verification shortlist; golden-set design | - | M | PRD/architecture/DB/API/UI specs (done, pending sign-off) | `09` checklist approved |
| 2 MVP foundation | Auth+RBAC, dashboard, labs/equipment/experiments DB+seed tooling, browse/search, basic admin, publish workflow | 1 | L | Walking skeleton with real seeded lab | Student can browse published catalogue; admin can publish |
| 3 AI assistant | Chat state machine, entity resolve, language detect, grounded explanations, safety validator, missing-data paths | 2 | L | Assistant v1 (text script/browse fallbacks) | TC-08..11 pass; eval thresholds met |
| 4 Video library & generation | Library + decision service + DB constraint, script/storyboard, Route-A renderer+TTS+subtitles, storage/CDN, version cascade, provider-gate pilots | 2,3 | XL | Library serving + Route-A lessons + script fallback | TC-01..07 pass; reuse/cost reporting live |
| 5 Advanced AI | Multi-agent hardening, practice questions, admin report agent, better evals | 3,4 | M | Evaluated agent suite | Groundedness + intent metrics at target |
| 6 Website QA | Playwright/Lighthouse pipelines, scoring dashboard, issue/fix/verify loop | 2 (needs live UI) | M | QA dashboard + first scored audit | TC-12 demonstrated end-to-end |
| 7 Integrations | GitHub CI/PR flow, MCP dev tools, Cursor/Claude Code workflows, Figma diff pilot, avatar/text-to-video gated pilots, SSO | 4,6 | M-L | Verified integrations only | Each passes its `03 5.5`-style gate |
| 8 Production launch | Hardening, backups/restore drill, monitoring, docs, training, pilot->production cutover | 4,6 | M | Runbooks + launch checklist (`09`) | Readiness checklist green |

**MVP vs later:** MVP = Phases 2-4 core (FR Must-haves in `01 6.1`). Avatar beauty, voice, SSO,
Figma diff, advanced reports = post-MVP. Nothing in Phase 5-7 may destabilise the MVP safety/video rules.

## PART 24 - Infrastructure and Deployment
- **Environments:** local Docker Compose (app+PG+Redis+MinIO+workers) -> staging (same images) ->
  production. IaC-lite: Compose files + GitHub Actions CI (lint/type/test/Lighthouse budget/build).
- **Production shape (pilot->scale):** managed PostgreSQL (PITR backups), managed/self Redis,
  S3-compatible storage + CDN, 2 app replicas behind a load balancer, workers scaled by queue depth,
  TLS via managed certificates, secrets via environment/secret manager.
- **Observability:** structured logs (request/session/agent/job IDs), metrics (latency, queue depth,
  generation cost, reuse rate), error tracking (Sentry-class), uptime checks, audit dashboard.
  **Cost circuit-breakers:** monthly generation budget alerts + hard stop -> script fallback mode.
- **Release:** migrations expand/contract; feature flags for provider gates; rollback = previous image.

## PART 25 - Cost and Business Model (Part estimates vs verified snapshots clearly separated)

### 25.1 Unit economics (from researched Dec-2026 figures - re-verify before budgeting)
- **Internal Route-A lesson:** narration ~4,500 chars/5 min. TTS neural ~US$16/1M chars => ~US$0.07;
  expressive TTS ~US$0.04-0.08/1K chars => US$0.18-0.36. LLM script (strong tier, few K tokens)
  typically cents. Render/storage/compute cents. **Total commonly < US$1 per finished lesson.**
- **Avatar lesson:** at US$0.60-4.83/min (Avatar III-IV class) => US$3-48 per 5-10 min lesson.
- **Text-to-video B-roll:** ~US$0.12-0.40/s => a single 60s clip US$7-24. Hence `03` economics.
- **Reuse math:** one US$20 avatar lesson serving 500 students = US$0.04/student marginal
  (plus bandwidth/storage); regenerating per student = US$20/student. This is why TC-01 exists.
- **Chat:** task-routed models `02 10.2`; a short grounded exchange is fractions of a cent to a few
  cents depending on tier - cache catalogue answers, cap session tokens, log cost per session.
- **Storage/bandwidth (estimates):** 720p lesson ~150-400MB; 1,000 lessons ~0.15-0.4TB storage;
  CDN egress dominates at scale - adaptive ladders + poster-first playback control this.
  Hosting/DB/Redis/monitoring at pilot scale: tens-to-low-hundreds US$/month on small managed
  tiers (estimate - quote at procurement). **No figure here is a provider quote.**

### 25.2 Deployment scenarios
| Scenario | Shape | Indicative monthly opex (excl. staff) |
|----------|-------|----------------------------------------|
| Pilot (1 dept, ~200 students, Route-A, library-first) | Single VM Compose or small managed tier | US$20-80 infra + <US$50 AI/TTS if reuse discipline holds |
| Department (1,000s students, CDN, avatar lessons for hero topics) | Managed services, 2 replicas | US$200-800 + generation budget (capped, approved) |
| University (multi-dept, SSO, support SLA) | HA managed, CDN wide, dedicated support | US$1,000s - negotiated; per-student cost falls with reuse |

### 25.3 Business model (institution-pays; students free)
University/department licence (per FTE student or per lab) · institutional subscription incl.
support/training · sponsored free access · implementation/content-seeding services.
Pricing must be set from measured pilot unit costs (above), not invented here.

## PART 26 - Risk Register
| Risk | Impact | Mitigation (owner phase) |
|------|--------|--------------------------|
| Staff don't seed/approve enough quality content (A2 fails) | Assistant has nothing true to say | Content-owner named per lab pre-pilot; seed sprint Phase 2; gap-disclosure UX makes thin content visible honestly |
| LLM fabricates procedure/safety detail | Student harm; trust collapse | Structured retrieval, deterministic safety checks, TC-08..10 gates, human approval (Phases 3-4) |
| Roman-Urdu TTS/voice unavailable | Language promise broken for audio | Text-first Roman Urdu; audition gate `03 5.5`; Urdu-script TTS verified separately |
| Video provider price/capability/limits change (e.g. model deprecations) | Cost blowout or broken jobs | Adapters, budget circuit-breaker, Route-A default, script fallback (Phases 4,7) |
| Duplicate generation via race/bug | Direct cost leak | Service gate + DB partial unique index + job re-check + TC-01/02 (Phase 4) |
| Stale video reused after safety change | Unsafe instruction served | Safety-hash hard invalidation + audit agent `03 5.3` |
| Low-end phones/lab Wi-Fi | Abandonment | 480p-first, transcripts, script mode, skeleton/empty states (`06`) |
| Prompt injection via uploads/docs | Policy bypass | Untrusted-data doctrine, delimited retrieval, deterministic safety layer (`06 19`) |
| Simulated personas mistaken for real research | False confidence | Labelling everywhere (`07 20.3`); real-user test required pre-launch claims |
| Scope creep to microservices/avatars/SSO | Delay + cost | MVP definition `01 6.1`; phase gates (`08 23`) |

## 9. References (researched 23 Dec 2026; verify all pricing/capabilities before procurement)
Next.js 15 / React 19 release notes (nextjs.org) · Runway Dev API pricing + changelog
(docs.dev.runwayml.com) · HeyGen API pricing help (help.heygen.com) · Synthesia/D-ID comparisons
cited in research · ElevenLabs API pricing/docs (elevenlabs.io) · Google/Azure TTS comparisons
(edesy.in, ttseasy.com) · OpenAI speech-to-text docs incl. whisper-1 deprecation 26 Feb 2027
(developers.openai.com) · Chrome Lighthouse accessibility scoring docs (developer.chrome.com) ·
Floto help/Chrome listing (floto.ai) · pgvector-vs-Qdrant/hybrid-search comparisons
(aimljourney.com, exabase.io, rubrich.com). Full URLs were captured during research; pricing pages
change frequently - the verification gate in `03 5.5` is the control, not any single figure here.
