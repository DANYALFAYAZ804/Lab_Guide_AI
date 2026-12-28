# LabGuide AI — Documentation Package

> **Status:** Phase 1 (Research & Product Planning) — **complete blueprint, no application code yet.**
> **Date:** 23 December 2026 · **Branch:** `arena/b22896ef-lab-guide-ai` · **Base:** `main@3aa40a3`
> **Rule enforced throughout:** approved database first, safety first, search the Video Library before any generation, never fabricate equipment/experiment/safety data.

## How to read this package

| # | File | Contains (Final Response Parts) |
|---|------|----------------------------------|
| 01 | [01-Executive-PRD-and-Users.md](01-Executive-PRD-and-Users.md) | Executive summary, vision, problem, personas, **PRD**, functional/non-functional requirements, user journeys, MVP scope (Parts 1–7, 22) |
| 02 | [02-Educational-AI-Knowledge-RAG-Safety.md](02-Educational-AI-Knowledge-RAG-Safety.md) | AI teaching assistant, knowledge hierarchy, RAG strategy, safety architecture (Parts 8–10, 12) |
| 03 | [03-Video-Library-and-Generation.md](03-Video-Library-and-Generation.md) | Video library, duplicate-prevention policy, generation engine evaluation, mandatory video structure (Part 11) |
| 04 | [04-Multi-Agent-Architecture.md](04-Multi-Agent-Architecture.md) | Orchestrator, educational / video / admin agents, inputs-outputs-permissions-failures-metrics, Mermaid (Part 13) |
| 05 | [05-System-Database-API.md](05-System-Database-API.md) | System architecture, full relational schema + ERD + SQL, indexing/versioning, API specification + JSON examples, background jobs (Parts 14–16) |
| 06 | [06-UIUX-Roles-Security.md](06-UIUX-Roles-Security.md) | 26-page UI/UX spec, design system, RBAC, security/privacy (Parts 17–19) |
| 07 | [07-Website-QA-Floto-Inspired.md](07-Website-QA-Floto-Inspired.md) | Autonomous website QA, simulated personas, UI/UX + functionality + accessibility + responsive + performance audits, 100-point scoring, issue/fix/verify loop (Part 20) |
| 08 | [08-Testing-Roadmap-Deployment-Cost-Risk.md](08-Testing-Roadmap-Deployment-Cost-Risk.md) | Testing strategy + 12 critical cases, phased roadmap, DevOps/deployment, cost scenarios, business model, risk register (Parts 21, 23–26) |
| 09 | [09-Appendices-Stories-Checklists.md](09-Appendices-Stories-Checklists.md) | Documentation-package map, user stories/use cases, acceptance criteria, production-readiness & implementation checklists, next steps (Parts 27–29) |
| 10 | [10-BUILD-STATUS.md](10-BUILD-STATUS.md) | As-built status: what is implemented, verified evidence, and what remains external-gated |
| 11 | [11-VIDEO-RENDERING.md](11-VIDEO-RENDERING.md) | High-quality MP4 lesson pipeline: slides → verified TTS → FFmpeg encode → duration QA → timed subtitles → signed playback |
| 12 | [12-VOICE-PILOT.md](12-VOICE-PILOT.md) | Voice pilot kit: audition Edge TTS voices (EN/Urdu/Roman Urdu) with preflight checks, audio analysis, and a human listening checklist before enabling production narration |
| 13 | [13-LLM-TOPIC-VIDEOS.md](13-LLM-TOPIC-VIDEOS.md) | Adding an LLM key (`.env`, Admin test button) + any-topic video generation: approved DB first, LLM-drafted labelled lessons for new topics, guardrails and duplicate prevention |

## Mapping to the 24 requested deliverables (§19 of the master prompt)

PRD → 01 · SRS → 01+05 · BRD → 01+08 · Technical Architecture → 05 · System Design → 04+05 ·
Database Design → 05 · API Specification → 05 · AI Agent Architecture → 04 · Knowledge/RAG → 02 ·
Video Specification → 03 · Safety & Content Integrity → 02+03 · UI/UX → 06 · Auth/Permissions → 06 ·
Security/Privacy → 06 · Testing/QA Strategy → 08 · Website Audit & Scoring → 07 ·
MVP Development Plan → 01+08 · Roadmap → 08 · Deployment/DevOps → 08 · Cost Analysis → 08 ·
Risk Register → 08 · User Stories/Use Cases → 09 · Acceptance Criteria → 08+09 ·
Production Readiness Checklist → 09.

## Non-negotiable product rules (do not weaken in implementation)

1. **Source hierarchy:** (1) approved Equipment/Experiments DB → (2) approved documents via retrieval →
   (3) general scientific knowledge, *labelled* “General educational information, not from the lab database.”
2. **Safety before overview** in every explanation and video; safety changes invalidate old videos.
3. **Video Library search before generation is enforced in backend code + DB constraint**, never by prompt alone.
4. **Never invent** model numbers, specs, readings, formulas/results, procedures, or PPE.
5. **No claim of generation/save/test success without tool/test evidence.**
6. **Human approval** for safety-content changes and for production code fixes from the QA system.
7. Educational AI validation (02) ≠ website UI/UX auditing (07). Simulated personas ≠ human research.

## Assumptions register (explicit; revisit at Phase-1 sign-off)

| # | Assumption | Why / risk if wrong |
|---|------------|---------------------|
| A1 | Single-university pilot first (one institution, ~3–6 labs, 50–300 published equipment/experiment records seeded by staff). Multi-tenancy designed for, not built in MVP. | Avoids premature tenant isolation complexity; seed content quality is the real bottleneck. |
| A2 | Staff (technicians/instructors) author and approve all equipment, experiment and safety content. AI never publishes content autonomously. | Without named content owners, the DB cannot be “approved” and rule 1 collapses. |
| A3 | Languages: English (full), Urdu script (full text; TTS to be verified), Roman Urdu (chat + text; see TTS gate in 03 §5). | Roman-Urdu TTS is not a native offering of the major providers checked — audio may need English/Urdu voice reading Roman text, or text-only delivery. **Pilot gate, not an assumption to ship on.** |
| A4 | Students access via browser on cheap Android phones + lab desktops; low bandwidth tolerated (adaptive video, transcripts, script fallback always available). | Drives mobile-first, poster-frame + 480p first, download-transcript options. |
| A5 | No real lab-control integration (no instrument remote operation). LabGuide AI teaches; it does not operate equipment. | Removes a whole hazard class; keep in scope statement forever unless separately safety-certified. |
| A6 | Pricing/capability figures in 03/08 are point-in-time snapshots (Dec 2026 search) and **must be re-verified with providers before procurement** (see References). | Vendor prices/models change monthly; e.g. OpenAI `whisper-1` is announced deprecated 26 Feb 2027. |

## Research basis & honesty note

Provider capabilities/prices were researched 23 Dec 2026 (see References in 08 §9). Nothing in this package
claims an integration exists. Every external dependency is behind an adapter interface and a **verification
gate** (API key + test generation + rights/pricing check) before it may be enabled in production.
