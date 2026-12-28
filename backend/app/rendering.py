"""Route-A lesson renderer (docs/11): approved script -> narrated MP4.

Quality pipeline: Pillow slide per scene (1280x720, safety-first design) ->
per-scene neural TTS audio -> FFmpeg segment encode (H.264 CRF18, AAC,
loudnorm -16 LUFS, fades) -> concat -> duration QA -> subtitle cues timed
from the ACTUAL audio durations. If ffmpeg, Pillow or a verified TTS voice
is unavailable the renderer reports unavailable honestly and the caller
keeps the script/storyboard deliverable - a silent slideshow is never
passed off as a lesson video.
"""
import re
import shutil
import subprocess
import traceback
import uuid
from pathlib import Path

from . import providers

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:  # Pillow is optional (requirements-optional.txt)
    Image = ImageDraw = ImageFont = None

INK = (15, 42, 46)
TEAL = (14, 118, 110)
TEAL_DARK = (11, 92, 86)
SURFACE = (251, 251, 248)
MUTED = (90, 110, 106)
AMBER = (180, 83, 9)
AMBER_BG = (254, 243, 199)
RED = (179, 38, 30)

_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans{bold}.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-{kind}.ttf",
]


def _font(size, bold=False):
    if ImageFont is None:
        return None
    # Prefer full-coverage system TTFs (DejaVu/Liberation have wide glyph
    # coverage); Pillow's bundled default lacks some punctuation glyphs.
    for pat in _FONT_CANDIDATES:
        path = pat.format(bold="-Bold" if bold else "", kind="Bold" if bold else "Regular")
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        pass
    try:
        from PIL import ImageFont as _IF
        return _IF.load_default()
    except Exception:
        return None


def _reshape(text):
    """Arabic-script shaping for Urdu slides when optional libs are installed."""
    if not text or not re.search(r"[\u0600-\u06FF]", text):
        return text
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        return get_display(arabic_reshaper.reshape(text))
    except Exception:
        return text


_GLYPHS = {"→": ">", "—": "-", "–": "-", "“": '"', "”": '"', "‘": "'", "’": "'", "…": "...", "•": "-", "·": "-"}


def _sanitize(text):
    """Replace glyphs missing from common slide fonts (avoids tofu boxes)."""
    if not text:
        return text or ""
    for bad, good in _GLYPHS.items():
        text = text.replace(bad, good)
    return text


def _wrap(draw, text, font, max_width):
    lines = []
    for para in _sanitize(text or "").split("\n"):
        para = _reshape(para)
        words, cur = para.split(), ""
        for w in words:
            trial = (cur + " " + w).strip()
            if draw.textlength(trial, font=font) <= max_width or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
    return lines


def render_slide(scene, out_path, size=(1280, 720), components=None):
    """Render one 16:9 lesson slide PNG from a script scene dict."""
    if Image is None:
        return {"ok": False, "reason": "Pillow not installed (requirements-optional.txt)"}
    W, H = size
    img = Image.new("RGB", (W, H), SURFACE)
    draw = ImageDraw.Draw(img)
    is_safety = scene.get("title", "").lower().startswith("safety")
    # vertical gradient wash (subtle, professional)
    for y in range(H):
        t = y / max(H - 1, 1)
        draw.line([(0, y), (W, y)], fill=(int(SURFACE[0] * (1 - t) + 230 * t),
                                          int(SURFACE[1] * (1 - t) + 242 * t),
                                          int(SURFACE[2] * (1 - t) + 240 * t)))
    scale = W / 1280.0
    def F(sz, bold=False):
        return _font(max(10, int(sz * scale)), bold)
    # header band
    band_h = int(14 * scale) + int(64 * scale)
    draw.rectangle([0, 0, W, band_h], fill=AMBER if is_safety else TEAL_DARK)
    draw.text((int(36 * scale), int(18 * scale)), "LabGuide AI", font=F(26, True), fill=(255, 255, 255))
    scene_label = f"Scene {scene.get('scene', '?')} · {scene.get('duration', '')}"
    tw = draw.textlength(scene_label, font=F(18))
    draw.text((W - tw - int(36 * scale), int(26 * scale)), scene_label, font=F(18), fill=(255, 255, 255))
    y = band_h + int(28 * scale)
    # title
    for line in _wrap(draw, scene.get("title", ""), F(44, True), W - int(72 * scale))[:2]:
        draw.text((int(36 * scale), y), line, font=F(44, True), fill=INK)
        y += int(56 * scale)
    y += int(10 * scale)
    # component diagram boxes for the overview scene
    if components:
        cols = 3
        box_w, box_h = int((W - int(72 * scale) - (cols - 1) * int(16 * scale)) / cols), int(92 * scale)
        x0, y0 = int(36 * scale), y
        for i, c in enumerate(components[:6]):
            name = c["name"] if isinstance(c, dict) else getattr(c, "name", str(c))
            r, col = divmod(i, cols)
            x, yy = x0 + col * (box_w + int(16 * scale)), y0 + r * (box_h + int(14 * scale))
            draw.rounded_rectangle([x, yy, x + box_w, yy + box_h], radius=int(12 * scale),
                                   outline=TEAL, width=max(2, int(3 * scale)), fill=(255, 255, 255))
            for j, line in enumerate(_wrap(draw, name, F(20, True), box_w - int(20 * scale))[:2]):
                draw.text((x + int(12 * scale), yy + int(12 * scale) + j * int(26 * scale)),
                          line, font=F(20, True), fill=TEAL_DARK)
        y = y0 + ((min(len(components), 6) - 1) // cols + 1) * (box_h + int(14 * scale)) + int(8 * scale)
    # on-screen text (the slide's teaching points - not the full narration dump);
    # sparse slides get larger type so they don't look empty.
    body = scene.get("on_screen_text") or scene.get("visual") or ""
    lines = _wrap(draw, body, F(26), W - int(72 * scale))[:7]
    body_size, leading = (34, 46) if len(lines) <= 2 else ((30, 42) if len(lines) <= 4 else (26, 36))
    if body_size != 26:
        lines = _wrap(draw, body, F(body_size), W - int(72 * scale))[:7]
    for line in lines:
        draw.text((int(36 * scale), y), line, font=F(body_size), fill=INK)
        y += int(leading * scale)
    # safety callout box
    callout = scene.get("safety_callout") or ""
    if callout:
        box_h = int(86 * scale)
        by = H - box_h - int(56 * scale)
        draw.rounded_rectangle([int(36 * scale), by, W - int(36 * scale), by + box_h],
                               radius=int(14 * scale), fill=AMBER_BG, outline=AMBER,
                               width=max(2, int(3 * scale)))
        draw.text((int(54 * scale), by + int(10 * scale)), "SAFETY", font=F(18, True), fill=AMBER)
        cy = by + int(36 * scale)
        for line in _wrap(draw, callout, F(20), W - int(120 * scale))[:2]:
            draw.text((int(54 * scale), cy), line, font=F(20), fill=INK)
            cy += int(26 * scale)
    # footer
    draw.text((int(36 * scale), H - int(34 * scale)), "Approved lab record · Safety first",
              font=F(16), fill=MUTED)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, "PNG")
    return {"ok": True, "path": str(out_path)}


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        tail = (r.stderr or "")[-1500:]
        raise RuntimeError(f"command failed ({' '.join(cmd[:2])}...): {tail}")
    return r


def probe_duration(ffmpeg, media) -> float | None:
    r = subprocess.run([ffmpeg, "-i", str(media)], capture_output=True, text=True, timeout=60)
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", r.stderr or "")
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def _fmt_ts(sec):
    sec = max(0.0, sec)
    return f"{int(sec // 3600):02d}:{int(sec // 60) % 60:02d}:{int(sec % 60):02d}.{int(round((sec % 1) * 1000)):03d}"


def build_vtt(scenes, offsets, durations, language, total=None):
    """WebVTT cues timed from the ACTUAL rendered segment durations."""
    lines = ["WEBVTT", ""]
    for i, (sc, start, dur) in enumerate(zip(scenes, offsets, durations)):
        end = start + max(float(dur), 0.5)
        if total is not None and i == len(scenes) - 1:
            end = max(end, float(total))
        lines.append(f"{_fmt_ts(start)} --> {_fmt_ts(end)}")
        lines.append(f"[{sc.get('title','')}] {sc.get('narration','')}")
        lines.append("")
    return "\n".join(lines)


def render_lesson(scenes, language, work_dir, out_path, tts_fn=None,
                  assume_tts_ready=False, slide_size=(1280, 720), components=None) -> dict:
    """Full Route-A render. Returns {ok, path, duration_seconds, vtt, provider, reason}."""
    ffmpeg = providers.ffmpeg_path()
    if not ffmpeg:
        return {"ok": False, "reason": "ffmpeg not available (install system ffmpeg or imageio-ffmpeg)"}
    if Image is None:
        return {"ok": False, "reason": "Pillow not installed (requirements-optional.txt)"}
    tts_fn = tts_fn or providers.synthesize_tts
    if not assume_tts_ready and not providers.tts_status()["usable"]:
        return {"ok": False, "reason": providers.tts_status()["reason"]}
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    segments = []
    offsets = []
    durations = []
    cursor = 0.0
    try:
        for i, scene in enumerate(scenes, 1):
            # Narration first: the slide label shows the ACTUAL spoken scene
            # length, and component boxes appear only on overview-style scenes.
            audio = work / f"audio_{i:02d}.mp3"
            t = tts_fn(scene.get("narration", ""), language, str(audio))
            if not t.get("ok"):
                return {"ok": False, "reason": f"TTS failed on scene {i}: {t.get('reason')}"}
            dur = probe_duration(ffmpeg, audio)
            if not dur or dur <= 0:
                return {"ok": False, "reason": f"Could not probe narration duration on scene {i}"}
            title_l = (scene.get("title") or "").lower()
            show_components = components if any(k in title_l for k in ("overview", "introduction", "component")) else None
            slide_scene = dict(scene, duration=f"{dur:.0f} sec")
            slide = work / f"slide_{i:02d}.png"
            r = render_slide(slide_scene, slide, size=slide_size, components=show_components)
            if not r["ok"]:
                return {"ok": False, "reason": r["reason"]}
            seg = work / f"seg_{i:02d}.mp4"
            fade_out_st = max(0.0, dur - 0.4)
            fc = (f"[0:v]fade=t=in:st=0:d=0.4,fade=t=out:st={fade_out_st:.2f}:d=0.4,"
                  f"format=yuv420p[v];"
                  f"[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=in:st=0:d=0.2,"
                  f"afade=t=out:st={max(0.0, dur - 0.3):.2f}:d=0.3[a]")
            _run([ffmpeg, "-y", "-loop", "1", "-framerate", "30", "-i", str(slide),
                  "-i", str(audio), "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
                  "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                  "-c:a", "aac", "-b:a", "128k", "-shortest", str(seg)])
            seg_dur = probe_duration(ffmpeg, seg) or dur
            offsets.append(cursor)
            durations.append(seg_dur)
            cursor += seg_dur
            segments.append(seg)
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        list_file = work / "concat.txt"
        list_file.write_text("".join(f"file '{s.resolve()}'\n" for s in segments), encoding="utf-8")
        try:
            _run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
                  "-c", "copy", str(out_path)])
        except RuntimeError:
            _run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(list_file),
                  "-c:v", "libx264", "-crf", "18", "-preset", "medium",
                  "-c:a", "aac", "-b:a", "128k", str(out_path)])
        total = probe_duration(ffmpeg, out_path)
        if not total or abs(total - cursor) > max(3.0, cursor * 0.08):
            return {"ok": False, "reason": f"QA duration check failed: rendered {total}s vs expected {cursor:.1f}s"}
        return {"ok": True, "path": str(out_path), "duration_seconds": int(round(total)),
                "vtt": build_vtt(scenes, offsets, durations, language, total=total),
                "provider": "internal-render-v1 (Pillow slides + ffmpeg + verified TTS)"}
    except Exception as e:
        return {"ok": False, "reason": f"{type(e).__name__}: {e}"}


def try_render_lesson(scenes, language, components=None) -> dict:
    """Services entry point: honest unavailable unless ffmpeg+Pillow+TTS are ready.

    NEVER raises. Live-observed on Windows: a renderer-environment failure
    (ffmpeg binary/path, subprocess, filesystem) escaping this wrapper
    turned lesson generation into an HTTP 500. The contract is now total:
    any failure degrades to {ok: False, reason: "renderer error ..."} so
    callers deliver the honest script-only lesson, and the traceback is
    printed to the server log for diagnosis."""
    try:
        st = providers.render_status()
        if not st["mp4_render_usable"]:
            return {"ok": False, "reason": st["reason"]}
        root = Path(providers.STORAGE_DIR)
        job_dir = root / "videos" / uuid.uuid4().hex
        out = job_dir / "lesson.mp4"
        result = render_lesson(scenes, language, job_dir / "work", out, components=components)
        if result.get("ok"):
            result["path"] = str(Path("videos") / out.parent.name / "lesson.mp4")
        return result
    except Exception as e:
        traceback.print_exc()
        return {"ok": False, "reason": f"renderer error {type(e).__name__}: {str(e)[:160]}"}
