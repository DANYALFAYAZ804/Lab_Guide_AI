# 12 — Voice Pilot: auditioning TTS voices before production narration

Status: kit **built and test-verified** (`backend/app/voice_pilot.py`,
`tests/test_voice_pilot.py`, 7 tests). The human listening step itself must
run on a network that can reach Microsoft's speech service — see below.

## Why a pilot?

Production MP4 lessons (docs/11) are gated on `ENABLE_EDGE_TTS=1` precisely
so no unverified voice ships to students. Known risks the pilot must answer
with ears, not assumptions:

- **Urdu script** (`ur-PK-AsadNeural` vs `ur-PK-UzmaNeural`): loanwords such
  as آٹوکلیو, digits inside Urdu text ("121 ڈگری…"), and sentence pauses.
- **Numbers/units in English**: "121 degrees Celsius", "15 psi", "500
  millilitres" — the classic TTS trap.
- **Roman Urdu has no native voice.** It is read with an English voice
  (`en-US-ChristopherNeural`) and labelled as such everywhere. The pilot
  decides whether Roman-Urdu narration is intelligible enough to ship, or
  whether Roman Urdu stays script + browser-voice only.
- **Levels**: raw clips that peak at ~0 dBFS will clip; very quiet sources
  are a warning. (The renderer loudnorms to −16 LUFS afterwards regardless.)

## How to run it (on the lab/server network, ~2 minutes)

```bash
cd backend
pip install -r requirements-optional.txt    # edge-tts, imageio-ffmpeg, Pillow
python -m app.voice_pilot                    # -> storage/pilot/report.md + 15 mp3s
```

Exit codes: `0` clips generated · `2` network blocked · `3` prerequisites
missing (edge-tts/ffmpeg). The pilot never flips `ENABLE_EDGE_TTS`; it calls
the operator-only `_edge_synthesize` with each candidate voice:

| language | candidate voices | lines each |
|---|---|---|
| English (`en`) | `en-US-ChristopherNeural` (default), `en-US-AriaNeural` | safety · measure · instruct |
| Urdu (`ur`) | `ur-PK-AsadNeural` (default), `ur-PK-UzmaNeural` | same 3, in Urdu script |
| Roman Urdu (`roman-ur`) | `en-US-ChristopherNeural` (labelled, non-native) | same 3, Roman Urdu text |

Each clip is auto-analyzed (duration, integrated loudness LUFS, peak/mean
volume via ffmpeg) into `report.md`/`report.json` with flags (peak > −1 dBFS,
LUFS < −30). Then **listen to all 15 clips** on phone speakers and fill the
checklist in the report. Record the decision in this file.

## After the pilot passes

```bash
# in the server environment (.env / systemd / compose):
TTS_VOICE_UR=ur-PK-AsadNeural        # or the pilot winner
TTS_VOICE_EN=en-US-ChristopherNeural # or the pilot winner
ENABLE_EDGE_TTS=1
```

Then generate one lesson, play the MP4 end-to-end (loudness ≈ −16 LUFS,
subtitle cues in sync with speech, Urdu slide text shaped correctly), and
confirm Admin → Provider status shows `render.mp4_render_usable: true`.

## Honest evidence from the Arena sandbox (23 Dec 2026)

The pilot was run inside the agent sandbox, whose egress proxy accepts raw
TCP to `speech.platform.bing.com:443` but kills the TLS handshake
(`SSLZeroReturnError`). The preflight now probes TCP+TLS+HTTP precisely
because a bare TCP test false-positived during development. Sandbox result:
`network BLOCKED`, exit code `2`, 0 clips — reported honestly, no voice
quality claimed. 5 of 7 pilot behaviours (analysis, report, exit codes,
voice config) are covered by tests with mocked network/synthesis; the one
thing tests cannot prove is how the voices actually sound — that's the
human step above.

## Caveat: Edge voices are unofficial

`edge-tts` uses Microsoft's consumer speech endpoint, not a billed Azure
Speech contract. It is free and good for a pilot, but Microsoft can change
or block it without notice. If the pilot proves the voice approach and the
university wants a contractual SLA, port `providers._edge_synthesize` to
Azure Speech (Urdu included) — the gate, voices-config, and renderer stay
unchanged; docs/03 §5.5 already compared the options.
