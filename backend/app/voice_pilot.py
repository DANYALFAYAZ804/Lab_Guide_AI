"""Voice pilot kit (docs/12): audition Edge neural TTS voices BEFORE enabling
production narration (ENABLE_EDGE_TTS=1).

Run on a network that can reach Microsoft's speech service:
    cd backend && python -m app.voice_pilot [--out storage/pilot]

It checks prerequisites (edge-tts installed, ffmpeg, network reachability to
speech.platform.bing.com:443), synthesizes fixed audition lines with the
default + alternate voices per language, analyzes each clip (duration,
integrated loudness, peak/mean volume via ffmpeg), and writes report.md +
report.json. Exit codes: 0 = clips generated, 2 = network blocked,
3 = prerequisites missing. In restricted sandboxes it reports the block
honestly instead of pretending voices were tested.
"""
import argparse
import json
import re
import socket
import ssl
import subprocess
import sys
from pathlib import Path

from . import providers

SPEECH_HOST, SPEECH_PORT = "speech.platform.bing.com", 443

# Fixed audition lines: safety wording, numbers/units (the classic TTS trap),
# and an instruction sentence - per language. `listen_for` is the human check.
AUDITION_LINES = [
    {"id": "safety", "listen_for": "PPE terms pronounced clearly; pauses at punctuation"},
    {"id": "measure", "listen_for": "digits + units read naturally (121 degC, 15 psi, 15 minutes)"},
    {"id": "instruct", "listen_for": "instruction tone; no swallowed word endings"},
]
TEXTS = {
    "en": {
        "safety": "Safety first. Wearing a lab coat, heat-resistant gloves and safety glasses is mandatory.",
        "measure": "Run the autoclave at 121 degrees Celsius for 15 minutes at 15 psi. Add 500 millilitres of water.",
        "instruct": "Point out each labelled part, then switch the equipment on and watch the pressure gauge.",
    },
    "ur": {
        "safety": "حفاظت سب سے پہلے۔ لیب کوٹ، گرمی سے بچاؤ والے دستانے اور حفاظتی چشمہ پہننا لازم ہے۔",
        "measure": "آٹوکلیو کو 121 ڈگری سینٹی گریڈ پر پندرہ منٹ تک، پندرہ پاؤنڈ فی مربع انچ کے دباؤ پر چلائیں۔",
        "instruct": "ہر لیبل والے حصے کی نشاندہی کریں، پھر سامان آن کریں اور دباؤ کے گیج کو دیکھیں۔",
    },
    "roman-ur": {
        "safety": "Safety sab se pehle hai. Lab coat, gloves aur safety glasses pehenna lazmi hai.",
        "measure": "Autoclave ko 121 degree Celsius par 15 minute tak chalao, aur pressure 15 psi par rakho.",
        "instruct": "Har labelled hisse ki nishandahi karo, phir equipment on karo aur pressure gauge dekho.",
    },
}
# Candidate voices per language (default first). Roman Urdu: English voice only (labelled).
CANDIDATES = {
    "en": ["en-US-ChristopherNeural", "en-US-AriaNeural"],
    "ur": ["ur-PK-AsadNeural", "ur-PK-UzmaNeural"],
    "roman-ur": ["en-US-ChristopherNeural"],
}
LANG_LABEL = {"en": "English", "ur": "Urdu (script)", "roman-ur": "Roman Urdu (English voice - no native voice exists)"}


def _network_reachable(host=SPEECH_HOST, port=SPEECH_PORT, timeout=6) -> dict:
    """TCP + TLS + HTTP probe. A bare TCP connect is NOT enough: some proxies
    accept TCP and then kill TLS (observed in the Arena sandbox), which would
    false-positive 'reachable' while every real synthesis fails."""
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, port), timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=host) as tls:
                tls.settimeout(timeout)
                tls.sendall(f"GET / HTTP/1.0\r\nHost: {host}\r\n\r\n".encode())
                resp = tls.recv(128).decode("latin-1", "ignore")
        ok = resp.startswith("HTTP/")
        return {"host": host, "port": port, "reachable": ok,
                "error": None if ok else f"no HTTP response (got {resp[:40]!r})"}
    except Exception as e:
        return {"host": host, "port": port, "reachable": False, "error": f"{type(e).__name__}: {e}"}


def preflight() -> dict:
    st = providers.tts_status()
    ff = providers.ffmpeg_path()
    net = _network_reachable()
    problems = []
    if not st["installed"]:
        problems.append("edge-tts not installed (pip install -r requirements-optional.txt)")
    if not ff:
        problems.append("ffmpeg not found (system ffmpeg or imageio-ffmpeg)")
    if not net["reachable"]:
        problems.append(f"cannot reach {SPEECH_HOST}:{SPEECH_PORT} ({net['error']}) - run on an unrestricted network")
    return {"edge_tts_installed": st["installed"], "ffmpeg": ff, "network": net,
            "production_gate": st, "problems": problems,
            "ready": not problems, "network_blocked": not net["reachable"] and st["installed"] and bool(ff)}


def _ffmpeg_stderr(args):
    r = subprocess.run(args, capture_output=True, text=True, timeout=180)
    return r.stderr or ""


def analyze_audio(path) -> dict:
    """Duration + loudness/peak analysis of one clip via ffmpeg. Honest Nones on failure."""
    ff = providers.ffmpeg_path()
    out = {"path": str(path)}
    if not ff or not Path(path).exists():
        out.update(duration_s=None, loudness_lufs=None, peak_db=None, mean_db=None)
        return out
    from .rendering import probe_duration
    out["duration_s"] = probe_duration(ff, path)
    err = _ffmpeg_stderr([ff, "-i", str(path), "-af", "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json",
                          "-f", "null", "-"])
    m = re.search(r'"input_i"\s*:\s*"(-?[\d.]+)"', err)
    out["loudness_lufs"] = float(m.group(1)) if m else None
    err2 = _ffmpeg_stderr([ff, "-i", str(path), "-af", "volumedetect", "-f", "null", "-"])
    for key, pat in (("mean_db", r"mean_volume:\s*(-?[\d.]+) dB"), ("peak_db", r"max_volume:\s*(-?[\d.]+) dB")):
        m2 = re.search(pat, err2)
        out[key] = float(m2.group(1)) if m2 else None
    return out


def _verdict(a: dict) -> str:
    notes = []
    if a.get("peak_db") is not None and a["peak_db"] > -1.0:
        notes.append("PEAK near 0 dBFS - clipping risk, check on headphones")
    if a.get("loudness_lufs") is not None and a["loudness_lufs"] < -30:
        notes.append("very quiet source (render loudnorm will lift it, but check intelligibility)")
    return "; ".join(notes) if notes else "levels look fine (renderer normalizes to -16 LUFS anyway)"


def run_pilot(out_dir, languages=("en", "ur", "roman-ur")) -> tuple[dict, int]:
    pf = preflight()
    out = Path(out_dir)
    clips = []
    if pf["ready"]:
        out.mkdir(parents=True, exist_ok=True)
        for lang in languages:
            for voice in CANDIDATES.get(lang, []):
                for line in AUDITION_LINES:
                    text = TEXTS[lang][line["id"]]
                    fname = f"{lang}__{voice}__{line['id']}.mp3"
                    r = providers._edge_synthesize(text, voice, str(out / fname))
                    rec = {"language": lang, "voice": voice, "line": line["id"],
                           "text": text, "listen_for": line["listen_for"],
                           "ok": bool(r.get("ok")), "reason": r.get("reason"), "file": fname}
                    if rec["ok"]:
                        rec["analysis"] = analyze_audio(out / fname)
                        rec["verdict"] = _verdict(rec["analysis"])
                    clips.append(rec)
        # Preflight can pass a proxy that accepts TCP/TLS but blocks the real
        # speech WebSocket; if EVERY attempt failed to connect, say so honestly.
        if clips and not any(c["ok"] for c in clips):
            reasons = " ".join(c.get("reason") or "" for c in clips)
            if any(k in reasons for k in ("Connect", "ssl", "SSL", "NameResolution", "timed out", "403", "Forbidden")):
                pf["network_blocked"] = True
                pf["problems"] = list(pf["problems"]) + [
                    "all synthesis attempts failed to connect to the speech service "
                    "(network/proxy blocks it) - rerun on an unrestricted network"]
    report = {"preflight": pf, "clips": clips,
              "note": ("Pilot clips must be listened to by a human before ENABLE_EDGE_TTS=1 (docs/12). "
                       "Roman Urdu uses an English voice - labelled, not native.")}
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "report.md").write_text(_render_md(report), encoding="utf-8")
    code = 2 if pf["network_blocked"] else (0 if pf["ready"] else 3)
    return report, code


def _render_md(report: dict) -> str:
    pf = report["preflight"]
    lines = ["# Voice pilot report (docs/12)", "",
             f"- edge-tts installed: {pf['edge_tts_installed']} · ffmpeg: {pf['ffmpeg'] or 'MISSING'}",
             f"- network {pf['network']['host']}:{pf['network']['port']} reachable: {pf['network']['reachable']}"
             + (f" ({pf['network']['error']})" if pf['network']['error'] else ""),
             f"- production gate (ENABLE_EDGE_TTS): {'ON' if pf['production_gate']['usable'] else 'off'} — pilot does not change it", ""]
    if pf["problems"]:
        lines += ["## Blockers"] + [f"- {p}" for p in pf["problems"]] + [""]
    if report["clips"]:
        lines += ["## Clips — listen and score each (pronunciation, digits/units, pauses)", "",
                  "| lang | voice | line | s | LUFS | peak dB | verdict |",
                  "|---|---|---|---|---|---|---|"]
        for c in report["clips"]:
            if c["ok"]:
                a = c["analysis"]
                lines.append(f"| {c['language']} | {c['voice']} | {c['line']} | {a['duration_s']} | "
                             f"{a['loudness_lufs']} | {a['peak_db']} | {c['verdict']} |")
            else:
                lines.append(f"| {c['language']} | {c['voice']} | {c['line']} | FAILED | | | {c['reason']} |")
        lines.append("")
    lines += ["## Human listening checklist (fill in per voice)",
              "- [ ] Urdu: loanwords (آٹوکلیو) and digits pronounced correctly",
              "- [ ] Numbers/units (121 °C, 15 psi, 500 ml) natural in all languages",
              "- [ ] Safety line sounds firm and clear; no clipped/swallowed endings",
              "- [ ] Roman Urdu with English voice: intelligible enough, or keep script-only + browser TTS",
              "- [ ] Overall pace comfortable for students listening on phone speakers", "",
              report["note"], ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="LabGuide AI voice pilot (docs/12)")
    ap.add_argument("--out", default="storage/pilot")
    ap.add_argument("--lang", default="en,ur,roman-ur", help="comma list: en,ur,roman-ur")
    args = ap.parse_args(argv)
    langs = tuple(x.strip() for x in args.lang.split(",") if x.strip())
    report, code = run_pilot(args.out, langs)
    pf = report["preflight"]
    print(f"preflight: edge_tts={pf['edge_tts_installed']} ffmpeg={'yes' if pf['ffmpeg'] else 'NO'} "
          f"network={'yes' if pf['network']['reachable'] else 'BLOCKED'}")
    for p in pf["problems"]:
        print(f"  blocker: {p}")
    ok = sum(1 for c in report["clips"] if c["ok"])
    print(f"clips: {ok}/{len(report['clips'])} generated -> {args.out}/report.md")
    return code


if __name__ == "__main__":
    sys.exit(main())
