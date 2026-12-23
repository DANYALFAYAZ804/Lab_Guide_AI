# 03 - Video Library and Generation Specification
### Part 11 - Depends on 02 (safety/versions) and 04 (video agents)

## 5.1 Video Library record (schema detail in 05)
Fields: `video_id, equipment_id, experiment_id (nullable, see 5.3 note), language (en|ur|roman-ur),
version_type (standard|short|long), kind (video|script_only), video_url/file_ref, script_ref,
storyboard_ref, subtitle_lang + subtitle_ref, content_version_used (equipment+experiment),
status (Active|Outdated|Flagged), provider/backend, duration_seconds, created_at, times_served,
metadata (cost, model, checksum, captions reviewed-by)`.
Standard = 5-10 min lesson; Short = <=2 min concept/safety primer; Long = full walkthrough + Q&A.
**Subtitles are mandatory** for `kind=video`; a `script_only` record serves the identical matching
rules and is a first-class deliverable, not an error state.

## 5.2 Mandatory duplicate-prevention policy (exact, non-negotiable)

**Matching key = Equipment ID + Experiment ID + Language + Version Type.**

```mermaid
flowchart TD
  A[Student confirms equipment+experiment+language+length] --> B[Library Search by exact key]
  B --> C{Exact Active match?}
  C -- YES --> D[Serve it. Increment times_served. NEVER generate.]
  C -- NO --> E{Similar Active? same pair, other language/length}
  E -- YES --> F[Offer existing + generate-new choice]
  F --> G{Student chooses existing?}
  G -- YES --> D
  G -- new --> H
  E -- NO --> H{Generation allowed? provider verified+enabled, budget ok, content complete+safe}
  H -- NO --> I[Deliver script+storyboard fallback, honest status]
  H -- YES --> J[Script/Storyboard -> Safety+QA -> render -> store -> subtitle QA -> save Active]
  J --> K{Save succeeded?}
  K -- YES --> L[Serve + summary + questions]
  K -- NO --> I2[Deliver script; do NOT claim saved]
  B -.-> M[Outdated/Flagged matches are NEVER served]
```

Enforcement layers (defence in depth):
1. **Service layer:** `VideoDecisionService` is the *only* path to generation; it queries the library
   first and refuses duplicates.
2. **Database layer:** partial unique index -
   `UNIQUE (equipment_id, experiment_id, language, version_type) WHERE status='Active'`
   (expression index with `COALESCE(experiment_id, sentinel)`; see 05), so even a buggy caller
   cannot create two Active versions of one key.
3. **Job layer:** generation jobs re-check the key at execution time (two simultaneous requests:
   one job wins, the other attaches to its result).
4. **Privacy:** `times_served` is an aggregate counter; requester identity is never stored on the
   video record nor revealed.

## 5.3 Content-version integrity
Each video stores the equipment and experiment content versions it was built from. On publish of a
new content version: affected Active videos become **Outdated** (unservable; visible to admins).
**Any safety field change (PPE, hazards, level, emergency notes) hard-invalidates** regardless of
version arithmetic. Script/storyboard records follow the same cascade. The Video Version Audit
agent (`04`) continuously reconciles `video.content_version_used` vs current Published version.

Equipment-only overview lessons have no single experiment: `experiment_id` is NULL and matching uses
the sentinel expression above. This is an explicit design decision recorded here and in `05`.

## 5.4 Mandatory lesson structure (every generated lesson, any backend)
| Segment | Content | Duration |
|---------|---------|----------|
| 1 Introduction | Equipment name, purpose, lab, learning outcomes | 30-60s |
| 2 **Safety First** | PPE, hazards, emergency, supervision (**before overview, always**) | 60-90s |
| 3 Equipment Overview | Labelled components and functions | 1-2 min |
| 4 Working Principle | Science, formulas/diagrams from DB | 1-2 min |
| 5 Experiment Walkthrough | Objective, apparatus, procedure, calculations, results | 2-4 min |
| 6 Common Mistakes | Cause + prevention | 30-60s |
| 7 Summary | Key takeaways | ~30s |
| 8 Review Questions | From DB-grounded Q&A | 30-60s |

Standard total 5-10 min. Short/Long re-cut the same approved script; segments 2 and 7 are never cut.
Per scene: scene no., title, duration, visual description, exact narration, on-screen text,
transition, production notes, safety callouts. Diagrams come from the DB parts list (labelled
stills), never from a text-to-video model's imagination.

## 5.5 Generation engine evaluation (researched 23 Dec 2026 - verify before procurement)

**Reality check:** current text-to-video models generate *short clips* (typically 3-45s per call) -
they cannot reliably produce a coherent, accurate 5-10 minute procedure with correct labels, and
per-second pricing makes minutes expensive. Avatar services produce a talking head reading a script -
good narration, but the *lab demonstration* still needs slides/diagrams/clips. Therefore:

| Route | What Dec-2026 sources show | Fit |
|-------|------------------------------|-----|
| **A. Internal render (MVP default)** Script -> TTS -> designed slides/diagrams from DB -> FFmpeg/Remotion -> subtitles -> MP4 | TTS ~US$4-16 per 1M chars (Google/Azure neural class) or ~US$0.04-0.08 per 1K chars (ElevenLabs API class); a 5-min narration ~4,500 chars = **US$0.02-0.36** | **Adopt for MVP.** Verifiable scenes; typically <US$1/lesson |
| **B. Avatar presenter** (HeyGen/Synthesia/D-ID class) | Examples found: HeyGen API Avatar III ~US$0.60-0.99/min, Avatar IV ~US$2.31-4.83/min, Avatar V ~US$7.20/min; Synthesia/D-ID bundle minutes / cap duration (D-ID API <=5 min reported). Re-verify. | Optional intro/outro enhancement behind gate; cost x5-10 for standard lessons |
| **C. Text/image-to-video clips** (Runway Dev; US$0.01/credit, e.g. Gen-4.5 ~US$0.12/s, Veo class ~US$0.20-0.40/s with audio) | 60s B-roll = ~US$7-24; short clips only; text/labels in generated video unreliable for safety | Non-safety B-roll only, if pilot proves value; never safety/procedure scenes |

**Verification gate before any provider is called "integrated":** (1) real test generation via API,
(2) commercial rights + limits confirmed, (3) Urdu/Roman-Urdu voices actually auditioned
(warning: some major TTS catalogues checked for this blueprint did not list Urdu; Google/Azure-class
catalogues do list Urdu - verify per voice), (4) measured cost per finished minute. Until then the
adapter returns `unavailable` and the system delivers Route-A or script/storyboard. No provider
capability is claimed in UI copy before this gate.

**Subtitles:** narration text is already time-aligned by scene (Route-A/TTS) -> WebVTT/SRT per
language -> timing QA. Managed transcription (Whisper-class, ~US$0.006/min reported for `whisper-1`,
announced deprecated 26 Feb 2027 - plan migration) is only a fallback for external videos.

## 5.6 Fallback doctrine
Generation unavailable/disabled/over-budget/blocked/failed => deliver the **complete production-ready
script + storyboard** (all scenes, 5.4 spec), labelled honestly. Saving follows evidence rules:
store-then-confirm (checksum + playback probe) before marking Active or telling the student.
