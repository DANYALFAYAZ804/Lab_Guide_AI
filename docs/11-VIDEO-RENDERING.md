# 11 — High-Quality Lesson Video Rendering (Route-A MP4 pipeline)

Status: **implemented and test-verified** (backend `app/rendering.py`,
`tests/test_rendering.py`). Real neural narration still requires the
provider pilot gate below — the system never labels a silent slideshow
as a narrated lesson.

## How a lesson becomes a high-quality MP4

1. **Approved script first.** Generation only starts from the approved
   database record (equipment/experiment, safety block, content version,
   safety hash) — same rules as script delivery (docs/03). The 8-segment
   storyboard is built and safety-validated *before* any rendering.
2. **Designed slides (Pillow, 1280×720).** One 16:9 slide per scene:
   header band (amber for the safety scene), title + on-screen teaching
   points in the left column, component name boxes on the overview scene,
   amber safety callout box, footer with scene progress bar. Urdu
   (Arabic script) text is reshaped/bidi-ordered when `arabic-reshaper` +
   `python-bidi` are installed; otherwise text is drawn as-is (documented
   limitation). On Windows the slide fonts use Arial/Segoe UI when present
   (Linux hosts use DejaVu/Liberation).
   **Apparatus visuals (right panel, every slide).** Each slide draws a
   labelled textbook-style schematic of the scene's apparatus in a panel
   on the right — selected by keywords from the scene title/visual/text
   (`rendering._visual_kind`): Boyle's law apparatus (trapped-air column,
   mercury levels/reservoir, L and h arrows), a P vs 1/V graph for Boyle
   principle/results scenes (unnumbered ticks — no invented data), PPE
   (glasses/lab coat/gloves) on safety scenes, and microscope, centrifuge,
   spectrophotometer, autoclave, pH meter, thermometer, burner/heating,
   pressure gauge, glassware, or a generic bench setup otherwise. These
   are honest **drawn schematics** (captioned "(schematic)"), selected
   from the prompt/topic text — never photographs of a specific institute
   apparatus. A drawing failure never fails the render (guarded call).
3. **Per-scene neural narration (TTS).** Each scene's narration is
   synthesized separately (`providers.synthesize_tts`, Edge neural voices:
   `ur-PK-AsadNeural` for Urdu, `en-US-ChristopherNeural` for English;
   Roman Urdu has no native voice and is read with an English voice —
   labelled, not hidden). Per-scene audio is what makes timing accurate.
4. **Segment encode (FFmpeg).** H.264 **CRF 18** (visually lossless-ish),
   AAC 128 kbps, fade-in/out 0.4 s, audio fades, and
   `loudnorm=I=-16:TP=-1.5:LRA=11` so scenes have consistent,
   podcast-standard loudness. Each segment is measured with ffprobe-style
   duration probing.
5. **Concat + duration QA.** Segments are concatenated (stream-copy with
   re-encode fallback). The rendered total must match the expected sum of
   segment durations (tolerance max(3 s, 8%)) or the render is rejected.
6. **Timed subtitles.** WebVTT cues are generated from the *actual probed
   segment durations*, not estimates — cue N+1 starts exactly where cue N
   ends.
7. **Persistence + playback.** The MP4 is stored under
   `STORAGE_DIR/videos/<uuid>/lesson.mp4`; the `Video` row flips to
   `kind="video"` with `file_ref`, real `duration_seconds`, and the timed
   VTT. Playback uses a **10-minute signed token** scoped to that one video
   (`GET /api/videos/{id}/playback-url` → `/file?token=…`), because browser
   `<video>` elements cannot send Authorization headers. The lesson page
   renders an HTML5 player with a `<track>` subtitle stream and an MP4
   download button. Status history records which path was taken.

## Honest fallback (dev / unconfigured environments)

If **any** of ffmpeg, Pillow, or a verified TTS voice is missing,
`try_render_lesson` returns unavailable with a specific reason and the
*same* generation still succeeds as a script/storyboard record labelled
`kind="script_only"` with the reason in its status history and provider
field. Admin → Provider status shows exactly what is missing
(`render_status`: ffmpeg / Pillow / TTS). The assistant chat message also
distinguishes "narrated video rendered" from "script/storyboard delivered".

## How to enable real MP4 lessons

```bash
cd backend
pip install -r requirements-optional.txt   # Pillow, imageio-ffmpeg, edge-tts
# system ffmpeg works too (apt/brew install ffmpeg) and is preferred there
ENABLE_EDGE_TTS=1 python -m uvicorn app.main:app --port 8000
```

Notes:

- `imageio-ffmpeg` bundles an ffmpeg binary, so no system package is
  required. `ffmpeg_path()` prefers a system ffmpeg.
- Edge TTS needs outbound access to Microsoft's speech service and a
  short **pilot listen** for Urdu/Roman Urdu quality before
  `ENABLE_EDGE_TTS=1` in production (docs/03 §5.5). Until then it stays off.
- Rendering runs inside the generation job. With the local thread runner a
  lesson takes tens of seconds; use the Celery path (`requirements-optional`)
  for production throughput. Work directories under
  `STORAGE_DIR/videos/<uuid>/work` are kept with the MP4 for audit; add a
  retention/cleanup job before scale-out.
- Storage is local-disk by default (`STORAGE_DIR`); S3/MinIO via
  `storage_status()` is the production path (docs/08) — `file_ref` is a
  relative key, so the same rows work unchanged.
- Starlette `FileResponse` streams the file; if the deployment needs
  HTTP-range seeking behind a CDN, serve `file_ref` keys from object
  storage with signed URLs instead (same token concept).

## Troubleshooting: generation must never 500 because of the renderer

Live-observed on Windows (Boyle's Law, `ENABLE_EDGE_TTS=1`): Generate returned
**HTTP 500** instead of the honest script-only lesson. Cause class: a
renderer-environment failure (ffmpeg binary/path resolution, subprocess,
filesystem) escaping `try_render_lesson` — `render_lesson`'s own loop already
caught exceptions, but the wrapper's pre-flight (`render_status`, paths,
`mkdir`) did not. Hardening now guarantees the contract at every layer:

- `try_render_lesson` **never raises**: any failure returns
  `{ok: False, reason: "renderer error <Type>: <msg>"}` and prints the full
  traceback to the server log (check the backend terminal for the exact line).
- `_persist_generation` and `_try_upgrade_existing_render` also guard their
  renderer calls, so a renderer crash degrades to `script_only` creation /
  continued script serving — never a failed request.
- The reason is **visible in the UI**: `video_out.render_reason` (parsed from
  the provider label) is shown on the lesson page ("Renderer unavailable
  reason: …"). If a lesson stays script-only after enabling TTS, that line —
  plus the backend terminal traceback — names the exact environment fix
  (reinstall optional requirements in the active venv, ffmpeg path, storage
  permissions, TTS network reachability).

## Verification evidence

- `tests/test_rendering.py` (6 tests): end-to-end render with a **test-only
  tone TTS** (validates slides/ffmpeg/loudnorm/concat/VTT-timing honestly —
  not a claim about voice quality), VTT duration accuracy, honest
  unavailable-without-TTS, generation persistence (`kind=video`,
  `has_file`), and signed-token playback auth (401 without/with bad token,
  200 + `video/mp4` with token).
- Full suite: **38 passed**; frontend build: **19 routes** (includes the
  MP4 player on `/videos/[id]`).
