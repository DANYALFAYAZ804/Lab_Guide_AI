# 13 — LLM Keys + Any-Topic Video Generation

Status: **implemented and test-verified** (28 tests: `tests/test_llm_topics.py`).
Live-verified in the sandbox for DB-delegation and honest failure paths; a
real LLM endpoint call requires your network + key (steps below).

## Adding your LLM key (30 seconds)

The key lives **only** on the server — never in frontend code, never returned
by any API (Admin shows `key_configured: true/false`, never the value).

1. Copy the LLM block from `.env.example` into `backend/.env`:
   ```
   LLM_API_KEY=sk-...your-key...
   LLM_MODEL=gpt-4o-mini
   LLM_BASE_URL=https://api.openai.com/v1
   LLM_ENABLED=1
   LLM_VERIFIED=1
   ```
   (`backend/.env` is loaded automatically at startup; real environment
   variables override it. Restart the backend after editing.)
2. Any **OpenAI-compatible** API works by changing base URL + model — e.g.
   OpenAI, Groq, Together, or a local Ollama (`LLM_BASE_URL=http://localhost:11434/v1`, `LLM_MODEL=llama3.1`).
3. Verify: **Admin → Provider status → Test LLM connection** (platform_admin)
   runs a live probe and reports model + latency, or the exact failure.

`LLM_VERIFIED=1` is the pilot gate from the blueprint: set it only after the
test button succeeds once. Without all of KEY + MODEL + ENABLED + VERIFIED,
the LLM features stay off and the app says why.

## How any-topic videos work

Entry points: Video Library → "Any topic lesson" form, or ask the assistant
*"make a video on X"*.

1. **Approved database first.** The topic is resolved against published
   equipment (names + aliases). One match → the normal approved-lesson flow
   (library check → serve or generate the official record; no LLM involved).
   Several matches → the assistant asks which one (never silently assumes).
2. **Only if there is no DB match**, the LLM drafts an 8-scene script
   (safety-first order, strict JSON schema) under hard prompt rules: no
   invented model numbers, brands, prices, specifications, readings or
   expected results; quantities stay generic; lab-specific rules deferred
   to the official SOP/instructor.
3. **Structural validation** (`validate_topic_scenes`): schema complete,
   safety scene first, no unsafe directives, real narration length.
   Failures are rejected and logged — nothing is served.
4. **Labelled storage.** The draft is stored against a `GEN-…` **draft**
   equipment stub (staff can later review/promote it into the approved
   catalogue via the normal content workflow). The video's provider reads
   `llm-draft:<model>; …`, the library shows an **AI draft** badge, the
   lesson page shows a warning banner, and a disclaimer is injected into
   the safety callout *and* the final scene (so it is also narrated and
   subtitled): *"AI-drafted general lesson — not from the approved lab
   database. Always follow your official lab SOP and your instructor's guidance."*
5. **Rendering** uses the exact docs/11 pipeline: real MP4 when
   ffmpeg+Pillow+verified TTS are ready, otherwise script/storyboard —
   labelled either way. Repeat requests for the same topic serve the
   existing lesson (duplicate prevention, LLM not called again).

Honest limit: structural validation is **not** database safety verification
(impossible for unknown topics). That is precisely why these lessons are
labelled drafts with the SOP/instructor deferral, while approved-database
lessons remain the only "official" records.

## "Why written scenes instead of a video?" + getting the exact experiment

A lesson page showing **Script / storyboard** (`kind="script_only"`) means the
MP4 renderer was not ready on the server at generation time. A narrated MP4
needs **all three**: ffmpeg, Pillow, and a pilot-verified TTS voice
(`ENABLE_EDGE_TTS=1`, docs/11–12; install `requirements-optional.txt`, listen
to the voice pilot clips, then enable). Admin → Provider status shows exactly
what is missing. When rendering later becomes ready, regenerating the same
topic **upgrades the existing lesson to MP4 in place**
(`_try_upgrade_existing_render`) — no need to delete anything. Note what an
MP4 here *is*: narrated scene slides with timed subtitles (docs/11), not
filmed footage of hands performing the experiment — no part of this stack
fabricates documentary footage.

For the **exact experiment** (e.g. Boyle's Law): the topic `To demonstrate
Boyle's Law (Isothermic Expansion) Equipment: BOYLE'S LAW Apparatus` resolves
to the approved catalogue record **EQ-PHY-021 / EXP-PHY-021** (seeded standard
textbook method — fixed trapped air, vary pressure slowly at constant
temperature, record P vs column length, test P·V = constant — with *no*
invented specs or readings; adapt the steps to your institute's SOP for the
apparatus actually fitted). `create_topic_video` passes the single linked
experiment into generation, so the lesson teaches the experiment's own steps,
expected results and calculations, labelled **approved_db**, with no LLM
draft involved. Existing databases gain the record automatically on the next
startup (`seed()` backfill, idempotent). Real MP4 for it follows the same
renderer gate as above.

## Troubleshooting

- **HTTP 404 from the provider** (observed live with Gemini): the request
  reached the provider and the key was accepted — 404 means the **model id
  does not exist**. Providers retire model IDs often (`gemini-2.0-flash`
  *and* `gemini-2.5-flash` both 404ed in Dec 2026). Robust fix:
  **`LLM_MODEL=auto`** — the app discovers current chat models from the
  provider's `/models` list (preferring known/stable Flash ids over
  capacity-limited preview ids, filtering out embedding/image/TTS models).
  Even with a pinned model set, a 404 triggers auto-discovery and falls
  through the candidate chain; persistent failures list the tried/available
  ids. The Admin test button reports the model actually used. `_llm_chat`
  also turns 401/403 into plain-language key hints.
- **HTTP 503 from the provider** (observed live next, once auto-discovery
  worked): the model exists and the key is fine, but the model is
  **temporarily overloaded** — Gemini preview models are capacity-limited
  and return 503 under load. Fix built into `_llm_chat`: one short
  same-model retry, then fall through to the next candidate model (up to
  6–7), preferring stable Flash-Lite ids over previews. A good error (now
  impossible to hide) reads `…503: provider temporarily unavailable /
  model overloaded… Tried models: …`. If *every* model 503s, wait a minute
  and retry — that is provider capacity, not your configuration. 429
  (quota) follows the same fallback chain; 401/403 never do (a bad key
  fails on every model, so it is surfaced immediately).
- **"LLM returned malformed lesson JSON"** (observed live with Gemini after
  the 404/503 chain worked): the provider *answered* — the reply just was
  not parseable as the strict JSON the first parser demanded (markdown
  fences/prose around the JSON, literal line breaks inside strings,
  trailing commas, single-quoted JSON, or output truncated mid-scene).
  `_extract_scenes` now tolerates all of these (balanced extraction →
  tolerant parse → Python-literal fallback → truncated-reply repair), the
  prompt carries explicit JSON-hygiene rules, and `llm_draft_scenes` makes
  **one automatic corrective retry** (stricter + shorter) before failing.
  A persistent failure message includes the reply's opening text — share
  that exact message. The endpoint also no longer appends `.env`
  instructions to non-configuration errors.
- **401/403**: key rejected — re-copy `LLM_API_KEY` (no spaces/quotes).
- **"LLM provider unavailable … TLS/ConnectError"**: network/proxy cannot
  reach the provider host from the server machine.

## Verification evidence

- `tests/test_llm_topics.py` (28 tests): topic extraction, scene validation,
  LLM model discovery/404/503 fallback chain, tolerant JSON parsing +
  corrective retry, Urdu-script prompt enforcement, word-boundary catalogue
  resolution, Boyle's Law seed backfill + exact-experiment delegation, and
  script-only→MP4 in-place upgrade when the renderer becomes ready;
  rules, labelled draft creation + disclaimer injection, duplicate-serve
  without a second LLM call, DB-match delegation (LLM never called),
  LLM-off creates nothing, endpoint 503-with-instructions when unconfigured,
  llm-test endpoint (admin-only, key never echoed).
- Live sandbox smoke: topic "Centrifuge" matched approved alias → official
  EQ-PHY-003 lesson generated; "Autoclave" → EQ-CHEM-002. With a fake key
  set, Admin's LLM test reported the sandbox's TLS block honestly
  (`LLM provider unavailable …` in 45 ms) instead of pretending success.
- Also fixed en route: nullable FK guid columns no longer receive random
  UUID defaults (`models.guid_col`) — equipment-only lessons now store a
  true NULL `experiment_id` (previously a garbage UUID that would violate
  the FK on Postgres).
- Generation endpoints never bare-500 (live-observed repeatedly on
  Windows): renderer failures degrade to script-only with `render_reason`
  (docs/11); unexpected errors in `/api/videos/topic` or
  `/api/videos/generate` return an honest 503; and an app-wide exception
  handler converts *any* remaining unhandled API error into a JSON 503
  naming the failure (traceback logged server-side). `/api/health`
  reports a `build` stamp (short git commit of the running code) — if
  failures still look like the old bare 500, the serving process is stale
  code: fully stop it (close its terminal; a leftover process holding
  port 8000 makes the new one fail to bind) and start fresh, then verify
  the build stamp. Share the exact message/server-console traceback.
