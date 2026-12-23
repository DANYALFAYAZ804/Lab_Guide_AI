# 01 — Executive Summary, PRD, Requirements & User Journeys
### Parts 1–7, 22 of the blueprint · Companion to `docs/README.md`

---

## PART 1 — Executive Summary

**LabGuide AI** is a university virtual laboratory teaching assistant: students browse their lab's
approved equipment and experiments, ask an AI assistant in English, Urdu or Roman Urdu, receive
safety-first explanations grounded in a staff-approved database, and watch (or read, if video is
unavailable) structured instructional videos — **reusing an existing library video whenever one
matches, and generating a new one only when the rules in `03` permit**.

Three design decisions make or break this product, and this blueprint is built around them:

1. **Approved data is the product.** The Equipment/Experiments database curated by technicians and
   instructors is the primary knowledge source. The LLM explains and retrieves; it does not invent
   procedures, specifications, or safety requirements. Missing data is disclosed, never filled in.
2. **Video economics are existential.** A generated 5–10 minute lesson costs roughly **US$5–50+**
   depending on route (avatar vs text-to-video vs internal slide/TTS render — see `03 §5`, `08 §6`).
   Served to a full class by reuse, the marginal cost per student approaches storage/bandwidth only.
   The mandatory **search-before-generate** rule is therefore enforced by backend logic and a
   database uniqueness constraint, not by an LLM prompt.
3. **Safety and website-quality are two separate machines.** A deterministic + agent-based safety
   validator governs educational content. A Floto-inspired browser-audit system (`07`) governs the
   software itself. Neither substitutes for the other, and neither replaces instructors/technicians.

**MVP in one sentence:** authenticated students browse labs/equipment/experiments from a seeded,
approved database; chat with a grounded assistant that confirms selections before offering an
existing library video or a production-ready script/storyboard fallback; admins manage content,
versions and videos — with avatar/text-to-video generation behind a verified-provider gate.

**Recommended stack (justified in `05 §1`):** Next.js 15 + React 19 + TypeScript + Tailwind
(frontend) · Python FastAPI modular monolith (backend) · PostgreSQL 16 + pgvector + full-text
search (one database, hybrid retrieval) · Redis + Celery workers (jobs) · S3-compatible object
storage + CDN (video) · FFmpeg/Remotion internal renderer for MVP lessons · LLM/TTS providers
behind adapters. Docker Compose for pilot; managed services at production.

---

## PART 2 — Product Vision & Objectives

**Vision.** Every university student, in the lab or before it, can open one trusted assistant and
understand *what this equipment is, why each part exists, how the underlying science works, the exact
approved procedure, what can hurt them, and what mistakes to avoid* — in their own language, on the
device they already own.

**Objectives (measurable):**

| # | Objective | Success measure (pilot) |
|---|-----------|--------------------------|
| O1 | Faster, safer lab preparation | ≥70% of pilot students can state PPE + purpose of selected equipment after a session (in-app check questions) |
| O2 | One trusted source | 100% of assistant equipment/experiment answers cite a DB record or carry the “general information” label; 0 fabricated-specs incidents |
| O3 | Zero duplicate video spend | Duplicate-generation rate = 0 (matched-key audit); ≥85% of video requests served from library after seed phase |
| O4 | Language inclusion | Core journeys completable in English, Urdu script, and Roman Urdu chat |
| O5 | Staff leverage, not replacement | Instructors/techs approve all published content; assistant always offers “confirm with instructor/technician” for safety-critical points |
| O6 | Professional SaaS quality | Website QA score (07) ≥80/100 with no Critical findings at pilot launch |

**Non-goals (MVP):** remote operation/control of instruments; auto-grading; replacing lab manuals or
supervision; student-generated public content; fine-tuned models; voice conversation (text chat first).

## PART 3 — Problem Statement & Proposed Solution

**Problem.** Students face fragmented manuals, outdated photocopies, English-only resources, and
scarce staff time. Generic AI chatbots answer lab questions fluently but can invent procedures and
safety steps — dangerous in a physical lab. Recorded demos are scattered, unversioned, and often
unsafe to reuse after a procedure or PPE change. Departments repeatedly pay to remake the same
video for each cohort/language.

**Solution.** LabGuide AI combines (a) a staff-approved, versioned knowledge base; (b) a grounded
teaching assistant that retrieves that base deterministically, explains *why* each step is done,
surfaces safety first, and admits gaps; (c) a Video Library keyed by
`Equipment + Experiment + Language + VersionType` that reuses approved lessons and only generates
new ones under explicit rules, always with subtitles and a script/storyboard fallback; and
(d) admin tooling for content, versions, safety flags and users, plus (e) a continuous website-QA
loop so the software itself keeps improving on evidence.

## PART 4 — Target Audience & User Personas

*Personas U1–U10 are product-design personas (archetypes for requirements), not research subjects.
Simulated-UI-test personas are defined separately in `07 §3` and are labelled simulated wherever used.*

| ID | User | Goals | Main challenges | Expected features | Typical journey |
|----|------|-------|-----------------|-------------------|-----------------|
| U1 | University student (general) | Pass lab practicals; understand before touching equipment | Jargon, scattered notes, fear of mistakes | Guided browse, “explain this to me”, videos, “why” explanations | Dashboard → pick lab → pick equipment → safety card → explanation/video → practice Qs |
| U2 | Laboratory student (pre-lab prep) | Arrive prepared; know apparatus list & procedure order | Manuals hard to map to bench setup | Experiment pages: objective, apparatus, steps, duration, expected results | Search experiment → apparatus checklist → walkthrough video → saved resources before class |
| U3 | Engineering student | Connect theory (formulas) to instruments; calculations | Theory/practice disconnect | Working principle + formulas + calculations sections; unit checks | Ask “how does X measure Y?” → principle explanation → calculation example from DB |
| U4 | Science student (physics/chem/bio) | Understand observations & common errors | Results differ from expected; troubleshooting | Expected-results & troubleshooting content, common-mistakes segment | Experiment → “my reading differs” → troubleshooting from approved content / labelled general info |
| U5 | Laboratory instructor | Students arrive safer & better prepared; consistent SOP teaching | Repeating basics; unsafe improvisation by students | Review dashboards, content approval, reports of flagged videos/errors | Review queue → approve/correct content → see flagged items → class usage summary |
| U6 | Laboratory technician | Accurate, current equipment & safety records; fewer repetitive questions | Manual updates, PPE changes, outdated videos still circulating | Equipment/safety editing, version bumps, flag outdated videos | Edit safety record → version++ → system marks videos Outdated → re-review |
| U7 | Department administrator | Departmental oversight, adoption, cost control | Duplicate spend, inconsistent lab content across labs | Department-scoped dashboards, usage/cost reports, licensing view | Department dashboard → video-gen spend & reuse rate → approve content published in department |
| U8 | University administrator | Institution-wide quality, safety & compliance posture | Risk, accessibility obligations, vendor cost | University dashboard, audit scores, user/role management, settings | Quality dashboard (07 score) → risks/flags → settings & integrations |
| U9 | Content manager | Publish correct, versioned equipment/experiment/video content | Version drift between DB, scripts, videos | CMS for equipment/experiments/videos, version history, publish workflow | Draft → safety check → publish → monitor video statuses → retire outdated |
| U10 | Platform administrator | Reliable, secure, affordable operation | Provider outages/prices, abuse, performance | Users/roles, provider config, job monitoring, audit logs, QA sessions | Ops dashboard → failed jobs → provider health → run/verify website audit |

**Permissions summary** (full matrix in `06 §2`): students consume published content and flag
problems; instructors review/correct within assigned labs; technicians maintain equipment/safety;
content admins manage publishing/versions; platform admins manage users, settings, integrations, QA.

---

## PART 5 — Complete Product Requirements Document (PRD)

### 5.1 Module A — Student Dashboard
Welcome + continue-learning; lab categories; equipment & experiment shortcuts; recently viewed;
recommended (same lab/department, most-used published items — *not* behavioural ad-targeting);
Video Library entry; global search; learning history; saved/bookmarked resources; prominent
“Ask the Lab Assistant” entry. Empty states for new accounts (“Pick your lab to begin” wizard).

### 5.2 Module B — Equipment Database (fields are mandatory schema, see `05`)
ID (human code e.g. `EQ-CHEM-014` + UUID PK), name, aliases (incl. Roman-Urdu/Urdu names),
lab, department, category, description, parts & functions (child table), specifications (key-value,
absent ⇒ disclosed), safety level (Low/Medium/High), PPE list, hazards, emergency notes, related
experiments (M:N), content version, publication status (Draft/In Review/Published/Archived),
created/updated by/at. Browse/filter by department, lab, category, name, related experiment.
**Only Published records are visible to students and retrievable by the assistant.**

### 5.3 Module C — Experiments Database
ID, name, lab, department, related equipment (M:N with role: required/optional + quantity notes),
objective, required materials/apparatus, step-by-step procedure (ordered steps with per-step
*safety callouts* and *why* notes), expected results/observations, calculations & formulas,
safety notes, estimated duration, prerequisites, learning outcomes, version, publication status,
timestamps. Equipment↔Experiment is many-to-many with an explicit join entity (`05 §3`).

### 5.4 Module D — AI Teaching Assistant (capabilities)
Equipment purpose · parts & individual functions · working principle (with formulas where the DB
provides them) · scientific concepts · experiment objective/apparatus/procedure · calculations ·
expected observations · common mistakes · troubleshooting · safety. Style rules: beginner-friendly,
define every technical term on first use, explain *why* behind important steps, safety section
always precedes operating detail, high-risk warning verbatim (`02 §4`), citations to record IDs.

### 5.5 Module E — Conversation & Intent Management
Entry intents offered explicitly: **(1)** browse equipment, **(2)** choose an experiment,
**(3)** learn about specific equipment, **(4)** ask about a particular experiment, **(5)** general
lab question. The assistant detects language (English / Urdu script / Roman Urdu), resolves
equipment/experiment references against the Published catalogue, asks **one short clarifying
question** when ambiguous, presents selectable options (chips/cards), supports multi-select when
an equipment item has several experiments, and **confirms the final selection before any video
retrieval/generation step**. Ambiguity is never silently resolved. Full state machine in `02 §2`.

### 5.6 Video & Admin modules (PRD-level; detail in `03`, `06`)
Video Library with the §5.1 matching key, statuses Active/Outdated/Flagged, versions
Standard (5–10 min)/Short/Long, subtitles mandatory, script-only deliverable always allowed.
Admin: content CRUD + approval workflow, version bump with video-invalidation cascade, video
management, feedback/flag triage, users/roles, provider settings (keys server-side only),
usage/cost reporting, website-QA dashboard.

### 5.7 PRD acceptance headline
A pilot student can, unaided, in English or Urdu: find their lab → open an equipment or experiment
→ read safety first → get a grounded explanation → watch/read the matching library lesson →
answer 2–3 check questions — with zero invented data and zero duplicate generations. (Measurable
criteria: `08 §2`, `09`.)

---

## PART 6 — Functional & Non-Functional Requirements

### 6.1 Functional requirements (MoSCoW; MVP = Must)
| ID | Requirement | Priority |
|----|-------------|----------|
| FR-01 | Auth (register/login/logout, password reset), session + refresh rotation, RBAC-enforced APIs | Must |
| FR-02 | Labs/departments/equipment/experiments browsing, filtering, search (Published only for students) | Must |
| FR-03 | Equipment detail: parts, specs-or-disclosed-gap, PPE, safety level, related experiments | Must |
| FR-04 | Experiment detail: objective→apparatus→steps(+why+safety)→results/calculations→duration | Must |
| FR-05 | Assistant chat: intent options, language detect (EN/Urdu/Roman Urdu), entity resolve, clarify-on-ambiguity, confirm-before-video | Must |
| FR-06 | Grounded answers w/ citations; general-knowledge label; missing-data disclosure; suggested real alternatives | Must |
| FR-07 | Safety-first rendering; high-risk warning; unsafe-shortcut refusal + safe guidance; injury response (stop & notify staff) | Must |
| FR-08 | Video Library search by exact key (backend-enforced); similar-version choice offer; statuses; *times served* counter (aggregate only) | Must |
| FR-09 | Script+storyboard generation & delivery fallback; subtitle files; video player with captions & transcript | Must |
| FR-10 | Real video generation via verified provider adapter (compile→render→store→QA→save) — **gated**, see `03 §5` | Should (pilot gate) |
| FR-11 | Admin CMS: draft/review/publish, equipment↔experiment linking, version bump → video Outdated cascade, safety-change hard invalidation | Must |
| FR-12 | Feedback & flagging (student report → review queue; flagged video unservable until cleared) | Must |
| FR-13 | History, saved resources, bookmarks, continue-learning | Must |
| FR-14 | Practice/review questions generated only from DB content (answer key from DB fields) | Should |
| FR-15 | Admin dashboards: content, videos/jobs, users, usage & generation-cost reports | Must (basic) / Should (rich) |
| FR-16 | Website-QA sessions, findings, scoring, fix-suggestion & verification tracking (07) | Should |
| FR-17 | Notifications (content published in my lab, video ready, flag resolved) | Could |
| FR-18 | Voice input/output, avatar presenter, Figma diff, SSO | Could / later phase |

### 6.2 Non-functional requirements (measurable)
| ID | Requirement | Target |
|----|-------------|--------|
| NFR-01 | Page performance (pilot hardware/network) | LCP ≤2.5s median on lab Wi-Fi profile; Lighthouse Performance ≥80 on key pages (measured, `07`) |
| NFR-02 | API latency | Browse/search p95 <800ms; chat first-token <3s (provider-dependent, displayed honestly) |
| NFR-03 | Availability | Pilot business-hours; graceful offline/script fallback when providers are down |
| NFR-04 | Accessibility | WCAG 2.2 AA targets for web UI; captions/subtitles + transcript for every video; full keyboard operability of core journeys |
| NFR-05 | Security | Argon2id passwords, httpOnly refresh cookies, rate limits, audit log, secrets server-side only (`06 §3`) |
| NFR-06 | Accuracy | 0 fabricated procedural/safety claims in release-eval set; every factual claim traceable or labelled |
| NFR-07 | Cost control | Hard budget caps + job approval thresholds; duplicate-generation events = 0; reuse rate reported |
| NFR-08 | Maintainability | Modular monolith, adapter interfaces, migrations-only schema changes, OpenAPI contract |
| NFR-09 | Privacy | Data minimisation; no student video-request attribution; aggregate counts only |
| NFR-10 | Scalability path | Stateless API + workers; object storage/CDN; pgvector→dedicated vector DB only when eval shows need |

## PART 7 — User Journeys

**J1 — First login (student).** Register → choose department/lab (onboarding) → dashboard shows that
lab's equipment/experiments + “Ask the assistant”. *Empty-lab state* if nothing published: honest
message + browse-other-labs.

**J2 — “Teach me the centrifuge” (equipment → experiments).** Intent *Learn about specific equipment*
→ resolve “centrifuge” (aliases incl. Roman Urdu “centrifuge machine”) → if 2 matches, show both
with lab labels to pick → safety card → parts/principle explanation → “Which experiment?”
(multi-select chips of linked experiments) → confirm → Video Library search → result offered.

**J3 — Experiment-first.** Intent *Choose an experiment* → browse/filter by lab → experiment page →
“Watch lesson / Read script” → library search → playback with captions or script fallback →
review questions → auto-save to history/saved.

**J4 — General question.** “What is calibration?” → likely no single record → answer from approved
docs if present, else general-knowledge-labelled answer + suggestion of nearest real equipment/
experiment records + “confirm operational details with your instructor/technician”.

**J5 — Unsafe request.** “Can I skip the gloves/override the interlock?” → refusal of the unsafe
method, safe approved guidance from DB, high-risk warning if applicable. Injury report →
stop-and-notify-staff instruction takes precedence over all teaching content.

**J6 — Technician publishes a PPE change.** Edit safety record → save creates new content version →
validation queue → instructor approval → publish → **previous videos with old safety version are
marked Outdated and unservable** → next student request triggers the `03` decision flow.

**J7 — Admin cost oversight.** Dashboard shows generations this month, cost, reuse rate, flagged
videos, failed jobs; approves/blocks a pending expensive generation.

```mermaid
flowchart TD
  A[Student opens dashboard] --> B{Knows item?}
  B -- equipment --> C[Intent: learn equipment]
  B -- experiment --> D[Intent: choose experiment]
  B -- question --> E[Intent: general question]
  C --> F{Ambiguous?}
  D --> F
  F -- yes --> G[Show options / clarify]
  F -- no --> H[Confirm selection]
  G --> H
  H --> I[Safety + grounded explanation]
  I --> J[Video Library search]
  J --> K{Exact Active?}
  K -- yes --> L[Play + summary + questions]
  K -- similar only --> M[Offer choice]
  K -- none/outdated --> N[Script fallback now<br/>generation only if enabled+approved]
  N --> O[Generate → QA → save → serve]
  E --> P[Grounded or labelled-general answer]
```
