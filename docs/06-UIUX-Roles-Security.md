# 06 - UI/UX Design System, Roles and Permissions, Security and Privacy
### Parts 17-19. Quality reference class: Gemini/ChatGPT/Claude/Linear/Notion/Vercel/Stripe-level polish - original design, no copied branding/layouts.

## PART 17 - UI/UX Specification

### 17.1 Design system
- **Character:** calm, clinical-but-warm "digital lab notebook": off-white/paper surfaces, deep
  ink-teal primary, one safety accent (amber) and one danger (red, always paired with icon+text).
- **Colour tokens:** `--ink:#0F2A2E; --primary:#0E766E; --primary-strong:#0B5C56; --surface:#FBFBF8;
  --surface-2:#F1F4F2; --line:#DCE5E1; --amber:#B45309; --danger:#B3261E; --ok:#16794C` -
  every text pair verified >=4.5:1 (AA), large text >=3:1 (`07` checks this on the real site).
- **Type:** humanist sans (e.g. Inter/source-sans class) for UI; Nastaliq-capable Naskh/Nastaliq
  stack for Urdu (`line-height` generous for Nastaliq); Roman Urdu uses UI font, `dir=ltr`.
  Scale 12/14/16/20/24/32; reading measure for explanations 65-75ch.
- **Layout/spacing:** 4px grid; app shell = topbar + left grouped nav (collapses to bottom nav
  on mobile); cards `--radius:12-16px`, soft shadow; safety card always first on detail pages with
  amber left border + shield icon + level chip.
- **Motion:** 150-250ms ease-out fades/slides only; `prefers-reduced-motion` disables; skeleton
  loaders for catalogue, typing/streaming indicator for chat, progress steps for generation jobs.
- **Icons:** single stroke icon set (Lucide-class), always with text labels on nav/actions.
- **States everywhere:** loading / empty (with next action) / error (with retry + support path) /
  low-connectivity (script + transcript first) defined per page in `17.2`.

### 17.2 Page specifications (26 pages)
P01 Landing (value prop, labs preview, sign-in/up; SEO meta) · P02 Login · P03 Registration ·
P04 Onboarding (department+lab pick) · P05 Student dashboard (continue, labs, recommended,
assistant CTA, history/saved shortcuts) · P06 Laboratory selection (cards w/ counts) ·
P07 Equipment library (filters: lab/dept/category, search incl. aliases, safety badges) ·
P08 Equipment detail (safety-first card, parts table, specs-or-gap, linked experiments) ·
P09 Experiment library · P10 Experiment detail (objective, apparatus checklist, numbered steps
with why+safety callouts, results/calculations, duration) · P11 AI assistant (intent chips,
clarify cards, source chips, confirm dialog before video actions, language selector,
stop-and-notify banner) · P12 Video library (My-lab lessons, language/length filters, status) ·
P13 Video player (captions toggle+language, transcript panel, speed, keyboard shortcuts,
"report a problem") · P14 Generation status (job timeline, honest states, script download) ·
P15 Learning history · P16 Saved resources · P17 Student profile (name, lab, language prefs) ·
P18 Instructor dashboard (review queue, flags in my labs, corrections) · P19 Admin dashboard
(usage, cost, reuse rate, failed jobs, QA score) · P20 Equipment management (CRUD, version,
publish workflow) · P21 Experiment management (steps editor, linking) · P22 Video management
(status, audit vs versions, flag/reactivate) · P23 Content versions (history, diff, safety-change
highlight) · P24 Website QA dashboard (`07` score, findings) · P25 Issue management (fix +
verify loop) · P26 Settings (users/roles, providers/budgets, institution policy).

Permissions per page in `17` table are enforced server-side (UI hiding is never the control).
Mobile rule: every core journey completable one-handed; tables become stacked definition lists;
chat confirmations are large tap targets; videos default 480p on constrained connections.

## PART 18 - Roles and Permissions (RBAC)

| Capability | Student | Instructor | Lab Technician | Content Admin | Platform Admin |
|-----------|:-------:|:----------:|:--------------:|:-------------:|:--------------:|
| Browse published catalogue, chat, watch videos, history/saved | yes | yes | yes | yes | yes |
| Flag video / report error | yes | yes | yes | yes | yes |
| Request generation (subject to `03` decision) | yes* | yes | yes | yes | yes |
| Edit draft equipment/experiment in assigned lab | - | propose/correct | yes | yes | yes |
| Maintain safety/PPE records | - | review | yes (author) | yes | - |
| Approve + publish content | - | yes (assigned labs) | - | yes | - |
| Manage videos (flag/reactivate/retire), version bumps | - | flag + comment | flag | yes | yes |
| Users/roles, settings, provider/budget config, QA sessions | - | - | - | - | yes |
| View cost/usage reports | - | own labs | own labs | dept+ | all |

*Student generation requests still pass budget/provider gates; over-threshold costs need admin approval.
**Approval workflows:** safety-field change = author (tech) -> instructor approval -> publish ->
auto-Outdated cascade (`03 5.3`). Content publish = draft -> in-review -> published (two distinct
users; author cannot self-approve where staffing allows). Code fixes from QA: human approval before
merge (`07 8.10`). All transitions audit-logged with actor + before/after.

## PART 19 - Security, Privacy and Data Integrity

- **AuthN/Z:** Argon2id hashing; short-lived access JWT (<=15 min) + rotating httpOnly/SameSite
  refresh cookies; MFA-ready accounts for admins; RBAC checked in FastAPI dependency per route.
- **Input/file safety:** strict Pydantic schemas; document/video uploads scanned, size/type-capped,
  stored untrusted in quarantine bucket until validated; **all external content (web, uploads,
  provider output) is untrusted input** - never executed, never allowed to override system/safety
  policy (prompt-injection defence: retrieved text is data, delimited, and the safety rules in
  `02 12` are enforced by deterministic checks outside the LLM).
- **SSRF/network:** provider calls through an allowlisted gateway; user-supplied URLs are never
  fetched server-side in MVP; webhook signatures verified.
- **Secrets:** env/secret-manager only, never in repo or returned by APIs; per-provider keys scoped;
  rotation runbook.
- **Abuse/cost:** auth + chat + generation rate limits per user/IP; generation budget caps +
  approval thresholds; failed-login throttling; CAPTCHA on register if abuse appears.
- **Data protection:** TLS everywhere; DB/object encryption at rest (managed-service defaults);
  backups (daily PITR) with restore drills; least-privilege DB roles (app read/write vs migrator);
  audit log append-only; PII minimisation (no requester attribution on videos, aggregate reporting),
  retention per `05 15.2`, user deletion/anonymisation endpoint, export-on-request for admins.
- **AI-specific:** model outputs schema-checked + safety-validated before display; prompt/tool logs
  contain hashes + metadata, not secrets; suspected misinformation path = student flag -> faculty
  queue -> content/video flag state.
