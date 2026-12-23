# 07 - Floto-Inspired Autonomous Website Quality Assurance
### Part 20 - Capability B: evaluates the LabGuide AI *software*. It is NOT laboratory-safety validation and NOT scientific fact-checking (those are `02`/`04`).

## 20.1 Inspiration and boundary
Floto (floto.ai) offers AI design audits, persona/flow tests and design-vs-live diffs, now including
live-web-page audits via browser extension, on-page issue highlighting and dev-ready fix prompts for
coding agents. LabGuide AI adopts that *workflow pattern* (inspect live UI -> evidence -> prioritised
issues -> fix prompt -> verify) implemented with our own stack (Playwright + Lighthouse/axe +
LLM-assisted review) - no Floto branding/copying, and no claim of Floto integration.

## 20.2 Inspection scope and method
Pages: landing, auth, onboarding, dashboard, lab/equipment/experiment browse+detail, chat, video
library/player/generation-status, history/saved, profile, instructor + admin dashboards, content/
video/version management, QA dashboard, settings. Method per page: (1) real browser visit with
authorized test accounts per role, (2) scripted task flows (Playwright), (3) screenshots at
desktop/laptop/tablet/mobile widths stored as evidence, (4) Lighthouse (performance/accessibility/
best-practices/SEO) where runnable, (5) manual-check list for what automation cannot judge.
Inaccessible/blocked pages are recorded as **"not tested"** - never scored as passing.

## 20.3 Simulated personas (labelled simulated; directional only)
First-time student · engineering student · non-technical student · regular lab student ·
instructor · lab technician · accessibility-focused user (keyboard+screen-reader task scripts) ·
professional UI/UX reviewer · university administrator. Each persona gets task-based prompts
("find the PPE for X", "continue yesterday's lesson", "flag this outdated video") and rates ease/
clarity/discoverability. Output is hypothesis generation; **real-user testing with consent remains
required before launch claims** - persona results can never be reported as human research.

## 20.4 Audit dimensions
- **UI/UX:** palette/contrast tokens, type scale, spacing rhythm, nav/sidebar/card/button/form/icon
  consistency, imagery, gradients/shadows restraint, animation (incl. reduced-motion), loading/
  empty/error states - against the `06` design system, in the polish class of Linear/Notion/Vercel/
  Stripe/Gemini/ChatGPT/Claude without copying them.
- **Functionality:** login/register/reset, search, filters, selection+confirm flows, chat states,
  language switching (en/ur/roman-ur incl. Nastaliq layout + RTL-sensitive components), video
  search/decide outcomes, playback+captions, script fallback, profile, admin CRUD/publish/flag,
  forms validation. Each item verdict = tested-pass / tested-fail / not-tested, with evidence.
- **Accessibility (WCAG 2.2 AA targets):** contrast, focus visible+ordered, keyboard paths, labels,
  landmarks/semantics, alt text, status announcements for chat streaming, captions/transcripts/
  player controls. Automated scores are evidence, not conformance proof.
- **Responsive:** 360/768/1024/1440 widths; overflow, tap targets >=44px, nav collapse, chat and
  player usability on touch.
- **Performance:** Lighthouse traces + field-style timings, JS/image weight, video poster/first-frame
  strategy, API latency, layout shift (CLS), unnecessary re-renders - measured numbers only,
  environment stated; never invented.

## 20.5 Transparent scoring (out of 100)
UI Design 20 · UX and Usability 20 · Functionality 15 · Responsiveness 10 · Accessibility 10 ·
Performance 10 · SEO and Content 5 · Professionalism and Product Readiness 10.
Each category reports: score, assessment, evidence links, problems found, confidence (High/Med/Low
with reason - e.g. Low when a page was untestable), top recommended improvement. Untested areas
cap confidence and are listed under "Not assessed" instead of being silently averaged in.

## 20.6 Issue management and fix loop
Every issue: `ID, title, description, affected page/component, screenshot/evidence, category,
severity (Critical/High/Medium/Low), user impact, root-cause assessment, proposed fix, status,
verification status`. Fix generation (only with repo access + explicit approval):
inspect code -> root-cause -> plan -> approval for significant/risky changes -> apply -> run tests
(`08`) -> before/after screenshots -> re-run affected flow -> update issue (Resolved only after
verification passes). Production code is never modified without authorisation; working features are
preserved - no gratuitous rewrites.

```mermaid
flowchart LR
  A[Schedule audit<br/>pages x personas x widths] --> B[Browser inspection<br/>Playwright + Lighthouse + screenshots]
  B --> C{Page accessible?}
  C -- no --> D[Record Not Tested + reason]
  C -- yes --> E[Score categories<br/>with confidence]
  E --> F[Issues created with evidence]
  F --> G[Fix suggestion<br/>human approval gate]
  G --> H[Apply fix + run tests]
  H --> I[Re-audit affected flow]
  I --> J{Verified?}
  J -- yes --> K[Issue Resolved + score updated]
  J -- no --> F
```
Data model: `website_audit_sessions, website_audit_findings, issue_evidence, fix_suggestions,
verification_results` (`05 15.1`); dashboard at P24/P25 (`06`).
