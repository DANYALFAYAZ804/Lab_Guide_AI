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
    "C:\\Windows\\Fonts\\arial{ab}.ttf",
    "C:\\Windows\\Fonts\\segoeui{sb}.ttf",
]


def _font(size, bold=False):
    if ImageFont is None:
        return None
    # Prefer full-coverage system TTFs (DejaVu/Liberation have wide glyph
    # coverage); Pillow's bundled default lacks some punctuation glyphs.
    for pat in _FONT_CANDIDATES:
        path = pat.format(bold="-Bold" if bold else "", kind="Bold" if bold else "Regular",
                          ab="bd" if bold else "", sb="b" if bold else "")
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


_GLASS = (168, 205, 214)
_GLASS_FILL = (219, 238, 242)
_LIQUID = (147, 197, 220)
_MERCURY = (138, 150, 162)
_METAL = (105, 118, 124)
_AMBER_LIQ = (250, 214, 140)

_VISUAL_RULES = [
    ("boyle", r"boyle|isothermic|trapped air|gas law"),
    ("microscope", r"microscope|eyepiece|objective lens"),
    ("centrifuge", r"centrifuge|rotor"),
    ("spectrophotometer", r"spectrophotometer|cuvette|absorbance"),
    ("autoclave", r"autoclave|sterilis|steam"),
    ("phmeter", r"\bph\b|electrode"),
    ("thermometer", r"thermometer"),
    ("burner", r"burner|flame|bunsen|heating"),
    ("gauge", r"gauge|pressure|manometer"),
    ("glassware", r"flask|beaker|burette|titration|test tube|solution|thermometer"),
]

_VISUAL_CAPTIONS = {
    "boyle": "Boyle's law apparatus (schematic)",
    "boylegraph": "Boyle's law graph: P vs 1/V (schematic)",
    "microscope": "Optical microscope (schematic)",
    "centrifuge": "Laboratory centrifuge (schematic)",
    "spectrophotometer": "Spectrophotometer (schematic)",
    "autoclave": "Autoclave (schematic)",
    "phmeter": "pH meter and electrode (schematic)",
    "ppe": "Wear the right PPE - follow your SOP",
    "thermometer": "Thermometer in liquid (schematic)",
    "burner": "Heating setup (schematic)",
    "gauge": "Pressure gauge (schematic)",
    "glassware": "Laboratory glassware (schematic)",
    "generic": "Laboratory setup (schematic)",
}


def _visual_kind(scene, components=None):
    """Classify a scene into a drawn-visual kind by keyword over its text."""
    title = (scene.get("title") or "").lower()
    if title.startswith("safety") or "safety first" in title:
        return "ppe"
    blob = " ".join(str(scene.get(k) or "") for k in ("title", "visual", "on_screen_text", "narration")).lower()
    if components:
        blob += " " + " ".join((c.get("name", "") if isinstance(c, dict) else str(c)) for c in components).lower()
    # Boyle principle/results scenes teach better with the P vs 1/V graph
    # than with the apparatus repeated. Trigger on an explicit Boyle cue
    # plus graph wording, or on the P1V1=P2V2 / P vs 1/V statement itself
    # (that equation is Boyle's law, so the caption stays honest).
    _graph_cue = bool(re.search(r"graph|plot|p1\s*v1|p\s*x\s*v|against 1/", blob))
    _boyle_cue = bool(re.search(r"boyle|isothermic|trapped air|gas law", blob))
    _pv_strong = bool(re.search(
        r"p1\s*v1\s*=\s*p2\s*v2|p\s*vs\s*1\s*/\s*v|p1\s*v1\s*=\s*constant|p\s*x\s*v\s*=\s*constant", blob))
    if _graph_cue and (_boyle_cue or _pv_strong):
        return "boylegraph"
    if _boyle_cue and title.strip() in ("working principle", "summary"):
        return "boylegraph"
    for kind, pat in _VISUAL_RULES:
        if re.search(pat, blob):
            return kind
    return "generic"


def _draw_visual(draw, scene, components, box, F, scale):
    """Draw a labelled apparatus schematic inside the slide visual panel.
    These are honest Pillow-drawn diagrams (like a textbook line figure),
    never photographs or fabricated footage. Returns the visual kind."""
    x0, y0, x1, y1 = [int(v) for v in box]
    draw.rounded_rectangle(box, radius=int(16 * scale), fill=(255, 255, 255),
                           outline=TEAL, width=max(2, int(3 * scale)))
    kind = _visual_kind(scene, components)
    ix0, iy0, ix1, iy1 = x0 + int(18 * scale), y0 + int(16 * scale), x1 - int(18 * scale), y1 - int(56 * scale)
    cx, bench_y = (ix0 + ix1) // 2, iy1 - int(26 * scale)
    W3 = max(2, int(3 * scale))

    def txt(x, y, text, size=17, bold=True, color=TEAL_DARK, center=True):
        text = _sanitize(str(text))
        f = F(size, bold)
        if center:
            x = x - draw.textlength(text, font=f) / 2
        draw.text((x, y), text, font=f, fill=color)

    def line(pts, fill=INK, width=3):
        draw.line(pts, fill=fill, width=max(2, int(width * scale)))

    def rrect(b, fill=None, outline=INK, width=3, radius=8):
        draw.rounded_rectangle(b, radius=int(radius * scale), fill=fill, outline=outline,
                               width=max(2, int(width * scale)))

    def label(x, y, text, size=16):
        txt(x, y, text, size=size)

    # bench line
    line([(ix0 + 8, bench_y), (ix1 - 8, bench_y)], fill=MUTED, width=3)
    for hx in range(ix0 + 24, ix1 - 20, 42):
        line([(hx, bench_y + 4), (hx - 10, bench_y + int(14 * scale))], fill=MUTED, width=2)

    if kind == "ppe":
        # three icons in equal thirds of the panel (no overlap, no clipping),
        # vertically centred on a soft backdrop so the panel looks designed.
        _pw = ix1 - ix0
        centers = [ix0 + int(_pw * 0.18), ix0 + int(_pw * 0.50), ix0 + int(_pw * 0.82)]
        cy = iy0 + int(96 * scale)
        ih = int(168 * scale)  # icon height
        rrect([ix0 + int(14 * scale), cy - int(34 * scale), ix1 - int(14 * scale), cy + ih + int(58 * scale)],
              fill=(233, 245, 246), outline=None, radius=18)
        # safety goggles (compact: two lenses + bridge, vertically centred, label aligned with the others)
        gx = centers[0]
        for sgn in (-1, 1):
            rrect([gx + sgn * int(36 * scale) - int(33 * scale), cy + int(58 * scale),
                   gx + sgn * int(36 * scale) + int(33 * scale), cy + int(110 * scale)],
                  fill=_GLASS_FILL, outline=INK, width=4, radius=12)
        line([(gx - int(9 * scale), cy + int(80 * scale)), (gx + int(9 * scale), cy + int(80 * scale))], width=5)
        label(gx, cy + ih + int(12 * scale), "Safety glasses", size=16)
        # lab coat
        lx = centers[1]
        draw.polygon([(lx - int(44 * scale), cy), (lx + int(44 * scale), cy),
                      (lx + int(54 * scale), cy + ih), (lx - int(54 * scale), cy + ih)],
                     fill=(255, 255, 255), outline=INK, width=W3)
        draw.line([(lx - int(18 * scale), cy), (lx, cy + int(40 * scale)), (lx + int(18 * scale), cy)], fill=INK, width=W3)
        line([(lx, cy + int(40 * scale)), (lx, cy + ih)])
        for by in (0.52, 0.70, 0.88):
            draw.ellipse([lx - 4, cy + ih * by - 4, lx + 4, cy + ih * by + 4], fill=INK)
        rrect([lx - int(50 * scale), cy + int(10 * scale), lx - int(26 * scale), cy + int(88 * scale)], outline=TEAL_DARK, width=3)
        rrect([lx + int(26 * scale), cy + int(10 * scale), lx + int(50 * scale), cy + int(88 * scale)], outline=TEAL_DARK, width=3)
        label(lx, cy + ih + int(12 * scale), "Lab coat", size=16)
        # gloves: thumb bump drawn first, then the mitten body over it
        for sgn in (-1, 1):
            gx2 = centers[2] + sgn * int(34 * scale)
            thumb_cx = gx2 - sgn * int(16 * scale)  # thumbs face inward, small bump clear of the pair gap
            draw.ellipse([thumb_cx - int(12 * scale), cy + int(56 * scale),
                          thumb_cx + int(12 * scale), cy + int(104 * scale)],
                         fill=_AMBER_LIQ, outline=INK, width=W3)
            rrect([gx2 - int(24 * scale), cy, gx2 + int(24 * scale), cy + int(148 * scale)],
                  fill=_AMBER_LIQ, outline=INK, width=3, radius=20)
            rrect([gx2 - int(26 * scale), cy + int(144 * scale), gx2 + int(26 * scale), cy + ih],
                  fill=(240, 200, 120), outline=INK, width=3, radius=4)
        label(centers[2], cy + ih + int(12 * scale), "Gloves", size=16)

    elif kind == "boylegraph":
        # Axes + straight-line-through-origin graph (P proportional to 1/V).
        # Ticks are unnumbered scale marks - no invented readings are shown.
        ox, oy = ix0 + int(72 * scale), bench_y - int(36 * scale)
        ex, ey_top = ix1 - int(56 * scale), iy0 + int(70 * scale)
        ex2, ey2 = ex - int(18 * scale), ey_top + int(18 * scale)
        for i in range(1, 5):  # faint gridlines
            gx_ = ox + (ex - ox) * i // 5
            line([(gx_, ey_top), (gx_, oy)], fill=(226, 236, 238), width=2)
            gy_ = oy - (oy - ey_top) * i // 5
            line([(ox, gy_), (ex, gy_)], fill=(226, 236, 238), width=2)
        line([(ox, ey_top), (ox, oy)], width=4)   # y axis
        line([(ox, oy), (ex, oy)], width=4)       # x axis
        draw.polygon([(ox, ey_top), (ox - 7, ey_top + int(14 * scale)), (ox + 7, ey_top + int(14 * scale))], fill=INK)
        draw.polygon([(ex, oy), (ex - int(14 * scale), oy - 7), (ex - int(14 * scale), oy + 7)], fill=INK)
        for i in range(1, 5):  # unnumbered tick marks
            tx_ = ox + (ex - ox) * i // 5
            line([(tx_, oy), (tx_, oy + int(8 * scale))], width=2)
            ty_ = oy - (oy - ey_top) * i // 5
            line([(ox - int(8 * scale), ty_), (ox, ty_)], width=2)
        line([(ox, oy), (ex2, ey2)], fill=TEAL_DARK, width=5)
        for i in range(1, 5):  # plotted points on the line (schematic, not data)
            px = int(ox + (ex2 - ox) * i / 5)
            py = int(oy + (ey2 - oy) * i / 5)
            draw.ellipse([px - 8, py - 8, px + 8, py + 8], fill=_AMBER_LIQ, outline=INK, width=W3)
        txt(ox - int(34 * scale), ey_top + int(2 * scale), "P", size=18, center=False)
        label(ex - int(30 * scale), oy + int(14 * scale), "1/V", size=17)
        label(cx, iy0 + int(8 * scale), "P x V = constant", size=17)

    elif kind == "boyle":
        tube_cx, res_cx = ix0 + int(150 * scale), ix0 + int(300 * scale)
        tube_top, tube_bot = iy0 + int(44 * scale), bench_y - int(58 * scale)
        air_bot = tube_top + int(122 * scale)
        # scale ticks beside the closed tube
        for ty in range(tube_top + 8, tube_bot, int(26 * scale)):
            line([(tube_cx - int(52 * scale), ty), (tube_cx - int(36 * scale), ty)], width=2)
        # clamp stand (base, rod, arm)
        rrect([ix0 + int(8 * scale), bench_y - int(2 * scale), ix0 + int(118 * scale), bench_y + int(14 * scale)],
              fill=_METAL, radius=4)
        line([(ix0 + int(62 * scale), bench_y), (ix0 + int(62 * scale), tube_top + int(30 * scale))], width=6)
        midway = tube_top + int(150 * scale)
        line([(ix0 + int(62 * scale), midway), (tube_cx, midway)], width=5)
        rrect([tube_cx - int(34 * scale), midway - int(9 * scale), tube_cx + int(34 * scale), midway + int(9 * scale)], fill=_METAL, radius=4)
        # closed tube (glass) with trapped air at the top, mercury below
        rrect([tube_cx - int(27 * scale), tube_top, tube_cx + int(27 * scale), tube_bot], fill=_GLASS_FILL, outline=INK, width=3, radius=10)
        draw.rectangle([tube_cx - int(24 * scale), tube_top + 3, tube_cx + int(24 * scale), air_bot],
                       fill=(168, 214, 233))
        draw.rectangle([tube_cx - int(24 * scale), air_bot, tube_cx + int(24 * scale), tube_bot - 3],
                       fill=_MERCURY)
        # reservoir tube with a different mercury level (difference = h)
        res_top, res_level = iy0 + int(104 * scale), air_bot + int(58 * scale)
        rrect([res_cx - int(32 * scale), res_top, res_cx + int(32 * scale), tube_bot + int(42 * scale)],
              fill=_GLASS_FILL, outline=INK, width=3, radius=10)
        draw.rectangle([res_cx - int(29 * scale), res_level, res_cx + int(29 * scale), tube_bot + int(39 * scale)],
                       fill=_MERCURY)
        line([(res_cx - int(32 * scale), res_top), (res_cx + int(32 * scale), res_top)], width=4)  # open rim
        # bottom connection
        line([(tube_cx, tube_bot), (tube_cx, tube_bot + int(40 * scale)),
              (res_cx, tube_bot + int(40 * scale)), (res_cx, tube_bot + int(42 * scale))], fill=_MERCURY, width=9)
        # length L double-arrow beside the air column; h arrow between levels
        ax = tube_cx + int(44 * scale)
        line([(ax, tube_top), (ax, air_bot)], fill=AMBER, width=3)
        for ay, sgn in ((tube_top, -1), (air_bot, 1)):
            draw.polygon([(ax, ay), (ax - 6, ay + 10 * sgn), (ax + 6, ay + 10 * sgn)], fill=AMBER)
        label(ax + int(20 * scale), (tube_top + air_bot) // 2 - int(10 * scale), "L")
        hx = (tube_cx + res_cx) // 2
        line([(hx, air_bot), (hx, res_level)], fill=RED, width=3)
        for ay, sgn in ((air_bot, -1), (res_level, 1)):
            draw.polygon([(hx, ay), (hx - 6, ay + 10 * sgn), (hx + 6, ay + 10 * sgn)], fill=RED)
        txt(hx + int(14 * scale), air_bot + int(12 * scale), "h", size=18, color=RED, center=False)
        # up/down adjust arrow by the reservoir
        ux = res_cx + int(52 * scale)
        line([(ux, res_top + int(30 * scale)), (ux, res_top + int(96 * scale))], fill=TEAL_DARK, width=3)
        draw.polygon([(ux, res_top + int(16 * scale)), (ux - 7, res_top + int(32 * scale)), (ux + 7, res_top + int(32 * scale))], fill=TEAL_DARK)
        draw.polygon([(ux, res_top + int(110 * scale)), (ux - 7, res_top + int(94 * scale)), (ux + 7, res_top + int(94 * scale))], fill=TEAL_DARK)
        label(tube_cx, iy0 + int(6 * scale), "trapped air")
        label(res_cx, res_top - int(30 * scale), "reservoir")
        label(ix0 + int(62 * scale), bench_y + int(18 * scale), "stand", size=15)

    elif kind == "microscope":
        base_y = bench_y
        # foot
        rrect([ix0 + int(52 * scale), base_y - int(24 * scale), ix1 - int(52 * scale), base_y], fill=_GLASS_FILL, radius=6)
        # pillar rising from the foot to the head joint
        draw.polygon([(cx + int(66 * scale), base_y - int(22 * scale)), (cx + int(52 * scale), iy0 + int(86 * scale)),
                      (cx + int(126 * scale), iy0 + int(64 * scale)), (cx + int(148 * scale), base_y - int(22 * scale))],
                     fill=_GLASS_FILL, outline=INK, width=W3)
        # inclined body tube: head (top-right) down-left to the objective.
        # Drawn as a thick ink line under a thinner pale line = outlined tube.
        _a = (cx - int(140 * scale), bench_y - int(172 * scale))   # objective end (axis)
        _h = (cx + int(78 * scale), iy0 + int(78 * scale))          # head joint centre
        line([_a, _h], fill=INK, width=44)
        line([_a, _h], fill=(205, 228, 238), width=34)
        # head joint connecting tube to pillar
        draw.ellipse([cx + int(66 * scale), iy0 + int(58 * scale), cx + int(110 * scale), iy0 + int(102 * scale)],
                     fill=_METAL, outline=INK, width=W3)
        # eyepiece: short thick stub continuing the tube axis past the head
        _ex, _ey = _h[0] + int(42 * scale), _h[1] - int(24 * scale)
        line([_h, (_ex, _ey)], fill=INK, width=24)
        # nosepiece/objective pointing down at the slide
        draw.polygon([(_a[0] - int(24 * scale), _a[1] - int(12 * scale)), (_a[0] + int(26 * scale), _a[1] - int(20 * scale)),
                      (_a[0] + int(16 * scale), _a[1] + int(14 * scale)), (_a[0] - int(16 * scale), _a[1] + int(20 * scale))],
                     fill=_METAL, outline=INK, width=W3)
        # stage (extends right into the pillar) + slide + mirror below
        stage_y = bench_y - int(138 * scale)
        rrect([cx - int(202 * scale), stage_y, cx + int(96 * scale), stage_y + int(12 * scale)], fill=_METAL, radius=4)
        rrect([cx - int(176 * scale), stage_y - int(10 * scale), cx - int(66 * scale), stage_y], fill=(255, 255, 255), outline=INK, width=2, radius=3)
        draw.ellipse([cx - int(148 * scale), stage_y + int(20 * scale), cx - int(84 * scale), stage_y + int(48 * scale)],
                     outline=INK, width=W3)  # mirror/light
        # focus knob mounted on the pillar
        kx, ky, kr = cx + int(122 * scale), bench_y - int(118 * scale), int(24 * scale)
        draw.ellipse([kx - kr, ky - kr, kx + kr, ky + kr], fill=(255, 255, 255), outline=INK, width=W3)
        draw.ellipse([kx - 5, ky - 5, kx + 5, ky + 5], fill=INK)
        label(cx - int(6 * scale), iy0 + int(14 * scale), "eyepiece", size=15)
        label(ix0 + int(58 * scale), bench_y - int(216 * scale), "objective", size=15)
        label(cx - int(10 * scale), stage_y + int(24 * scale), "stage", size=15)
        label(kx, bench_y - int(80 * scale), "focus knob", size=15)

    elif kind == "centrifuge":
        body = [ix0 + int(56 * scale), bench_y - int(176 * scale), ix1 - int(56 * scale), bench_y]
        rrect(body, fill=_GLASS_FILL, radius=18)
        lid = [ix0 + int(76 * scale), bench_y - int(248 * scale), ix1 - int(76 * scale), bench_y - int(176 * scale)]
        rrect(lid, fill=(186, 214, 222), radius=18)
        # handle on top of the lid (two posts + grip)
        hy = bench_y - int(248 * scale)
        line([(cx - int(52 * scale), hy), (cx - int(52 * scale), hy - int(26 * scale))], width=4)
        line([(cx + int(52 * scale), hy), (cx + int(52 * scale), hy - int(26 * scale))], width=4)
        line([(cx - int(52 * scale), hy - int(26 * scale)), (cx + int(52 * scale), hy - int(26 * scale))], width=5)
        # rotor + tubes as a compact top-view inset, centred inside the lid band
        rcx, rcy, rr = cx, bench_y - int(212 * scale), int(30 * scale)
        draw.ellipse([rcx - rr, rcy - rr, rcx + rr, rcy + rr], fill=(255, 255, 255), outline=INK, width=W3)
        for dx, dy, horiz in ((0, -1, False), (0, 1, False), (-1, 0, True), (1, 0, True)):
            tx, ty = rcx + dx * int(17 * scale), rcy + dy * int(17 * scale)
            if horiz:
                rrect([tx - int(13 * scale), ty - int(6 * scale), tx + int(13 * scale), ty + int(6 * scale)], fill=_AMBER_LIQ, radius=4)
            else:
                rrect([tx - int(6 * scale), ty - int(13 * scale), tx + int(6 * scale), ty + int(13 * scale)], fill=_AMBER_LIQ, radius=4)
        rrect([ix0 + int(86 * scale), bench_y - int(120 * scale), ix0 + int(190 * scale), bench_y - int(66 * scale)], fill=INK, radius=8)
        txt(ix0 + int(138 * scale), bench_y - int(108 * scale), "rpm", size=17, color=(255, 255, 255))
        dialx, dialy, dialr = ix1 - int(140 * scale), bench_y - int(94 * scale), int(36 * scale)
        draw.ellipse([dialx - dialr, dialy - dialr, dialx + dialr, dialy + dialr], fill=(255, 255, 255), outline=INK, width=W3)
        import math as _math
        for k in range(7):
            a = _math.pi * (0.75 + 0.25 * k)
            line([(dialx + int(dialr * 0.72) * _math.cos(a), dialy - int(dialr * 0.72) * _math.sin(a)),
                  (dialx + dialr * _math.cos(a), dialy - dialr * _math.sin(a))], width=2)
        na = _math.pi * 1.1
        line([(dialx, dialy), (dialx + int(dialr * 0.8) * _math.cos(na), dialy - int(dialr * 0.8) * _math.sin(na))], fill=RED, width=3)
        label(cx, hy - int(48 * scale), "lid", size=16)
        label(rcx + int(78 * scale), rcy + int(4 * scale), "rotor + tubes", size=15)
        label(dialx, bench_y - int(24 * scale), "speed control", size=15)

    elif kind == "spectrophotometer":
        rrect([ix0 + int(36 * scale), bench_y - int(196 * scale), ix1 - int(36 * scale), bench_y], fill=_GLASS_FILL, radius=16)
        line([(ix0 + int(36 * scale), bench_y - int(150 * scale)), (ix1 - int(36 * scale), bench_y - int(150 * scale))], width=3)
        rrect([ix0 + int(64 * scale), bench_y - int(182 * scale), ix0 + int(168 * scale), bench_y - int(158 * scale)], fill=INK, radius=6)
        txt(ix0 + int(116 * scale), bench_y - int(178 * scale), "ABS", size=16, color=(255, 255, 255))
        beam_y = bench_y - int(118 * scale)
        for k in range(3):
            line([(ix0 + int(70 * scale), beam_y - int(16 * scale) + k * int(16 * scale)),
                  (ix0 + int(102 * scale), beam_y - int(22 * scale) + k * int(22 * scale))], fill=AMBER, width=3)
        label(ix0 + int(104 * scale), beam_y - int(58 * scale), "light source", size=15)
        for bx in range(int(cx) - 2, int(cx) + int(120 * scale), int(16 * scale)):
            line([(bx, beam_y), (bx + int(8 * scale), beam_y)], fill=AMBER, width=3)
        rrect([cx - int(16 * scale), beam_y - int(64 * scale), cx + int(16 * scale), beam_y + int(34 * scale)],
              fill=_AMBER_LIQ, outline=INK, width=3, radius=4)
        detx = ix1 - int(104 * scale)
        draw.ellipse([detx - int(30 * scale), beam_y - int(30 * scale), detx + int(30 * scale), beam_y + int(30 * scale)],
                     fill=(255, 255, 255), outline=INK, width=W3)
        draw.ellipse([detx - 5, beam_y - 5, detx + 5, beam_y + 5], fill=INK)
        label(detx, beam_y - int(58 * scale), "detector", size=15)
        label(cx, beam_y + int(46 * scale), "cuvette", size=15)
        knobx = ix1 - int(100 * scale)
        draw.ellipse([knobx - int(24 * scale), bench_y - int(70 * scale), knobx + int(24 * scale), bench_y - int(22 * scale)],
                     outline=INK, width=W3)

    elif kind == "autoclave":
        # body lower so the domed lid, valve and labels fit inside the panel
        rrect([ix0 + int(70 * scale), bench_y - int(190 * scale), ix1 - int(70 * scale), bench_y - int(16 * scale)],
              fill=_GLASS_FILL, radius=22)
        draw.arc([cx - int(80 * scale), bench_y - int(260 * scale), cx + int(80 * scale), bench_y - int(170 * scale)],
                 start=180, end=360, fill=INK, width=max(2, int(5 * scale)))
        rrect([cx - int(10 * scale), bench_y - int(212 * scale), cx + int(10 * scale), bench_y - int(190 * scale)], fill=_METAL, radius=4)
        for sx in (-34, 0, 34):  # steam wisps from the safety valve
            pts = [(px, bench_y - int(220 * scale) - i * int(11 * scale) + (int(8 * scale) if i % 2 else -int(8 * scale)))
                   for i, px in enumerate([cx + sx * scale] * 5)]
            line(pts, fill=_LIQUID, width=3)
        gx, gy, gr = ix0 + int(150 * scale), bench_y - int(128 * scale), int(34 * scale)
        draw.ellipse([gx - gr, gy - gr, gx + gr, gy + gr], fill=(255, 255, 255), outline=INK, width=W3)
        import math as _m2
        for k in range(7):
            a = _m2.pi * (0.75 + 0.25 * k)
            line([(gx + int(gr * 0.7) * _m2.cos(a), gy - int(gr * 0.7) * _m2.sin(a)),
                  (gx + gr * _m2.cos(a), gy - gr * _m2.sin(a))], width=2)
        line([(gx, gy), (gx + int(gr * 0.75), gy - int(gr * 0.75))], fill=RED, width=3)
        label(gx, gy - gr - int(24 * scale), "gauge", size=15)
        label(cx, bench_y - int(272 * scale), "safety valve", size=15)
        label(cx + int(60 * scale), bench_y - int(104 * scale), "chamber", size=17)
        for fx in (ix0 + int(110 * scale), ix1 - int(150 * scale)):
            rrect([fx, bench_y - int(16 * scale), fx + int(44 * scale), bench_y], fill=_METAL, radius=4)

    elif kind == "phmeter":
        rrect([ix0 + int(30 * scale), iy0 + int(30 * scale), ix0 + int(210 * scale), iy0 + int(176 * scale)],
              fill=_GLASS_FILL, radius=14)
        rrect([ix0 + int(56 * scale), iy0 + int(54 * scale), ix0 + int(184 * scale), iy0 + int(106 * scale)],
              fill=TEAL_DARK, radius=8)
        txt(ix0 + int(120 * scale), iy0 + int(68 * scale), "pH", size=26, color=(255, 255, 255))
        for bx in (0, 1, 2):
            bx0 = ix0 + int(66 * scale) + bx * int(48 * scale)
            draw.ellipse([bx0, iy0 + int(126 * scale), bx0 + int(26 * scale), iy0 + int(152 * scale)],
                         outline=INK, width=W3)
        label(ix0 + int(120 * scale), iy0 + int(186 * scale), "meter", size=15)
        # cable down to the probe, then the electrode into the beaker
        cable = [(ix0 + int(210 * scale), iy0 + int(150 * scale)), (cx - int(10 * scale), iy0 + int(196 * scale)),
                 (cx + int(30 * scale), bench_y - int(190 * scale))]
        line(cable, fill=INK, width=3)
        line([(cx + int(30 * scale), bench_y - int(190 * scale)), (cx + int(86 * scale), bench_y - int(96 * scale))], fill=_GLASS_FILL, width=13)
        line([(cx + int(86 * scale), bench_y - int(96 * scale)), (cx + int(104 * scale), bench_y - int(70 * scale))], fill=AMBER, width=10)
        label(cx + int(86 * scale), bench_y - int(212 * scale), "electrode", size=15)
        bk = [cx + int(40 * scale), bench_y - int(150 * scale), ix1 - int(36 * scale), bench_y]
        draw.polygon([(bk[0], bk[1]), (bk[2], bk[1]), (bk[2] - int(18 * scale), bk[3]), (bk[0] + int(18 * scale), bk[3])],
                     fill=(255, 255, 255), outline=INK, width=W3)
        draw.rectangle([bk[0] + int(10 * scale), bench_y - int(84 * scale), bk[2] - int(14 * scale), bench_y - 3], fill=_LIQUID)
        label((bk[0] + bk[2]) // 2, bench_y - int(56 * scale), "sample", size=16)

    elif kind == "thermometer":
        # beaker first, then the thermometer with its bulb inside the liquid
        bk = [cx + int(10 * scale), bench_y - int(140 * scale), ix1 - int(36 * scale), bench_y]
        draw.polygon([(bk[0], bk[1]), (bk[2], bk[1]), (bk[2] - int(16 * scale), bk[3]), (bk[0] + int(16 * scale), bk[3])],
                     fill=(255, 255, 255), outline=INK, width=W3)
        draw.rectangle([bk[0] + int(10 * scale), bench_y - int(84 * scale), bk[2] - int(12 * scale), bench_y - 3], fill=_LIQUID)
        label((bk[0] + bk[2]) // 2, bench_y - int(52 * scale), "liquid", size=15)
        # thermometer: centred over the beaker; stem exits the top, bulb dips into the liquid
        tx = (bk[0] + bk[2]) // 2
        liq_top = bench_y - int(84 * scale)
        bulb_cy = liq_top + int(26 * scale)
        rrect([tx - int(15 * scale), iy0 + int(30 * scale), tx + int(15 * scale), bulb_cy], fill=_GLASS_FILL, radius=14)
        draw.rectangle([tx - int(7 * scale), iy0 + int(120 * scale), tx + int(7 * scale), bulb_cy], fill=RED)
        draw.ellipse([tx - int(24 * scale), bulb_cy - int(24 * scale), tx + int(24 * scale), bulb_cy + int(24 * scale)],
                     fill=RED, outline=INK, width=W3)
        for ty in range(iy0 + int(46 * scale), bulb_cy - int(24 * scale), int(24 * scale)):
            line([(tx + int(15 * scale), ty), (tx + int(27 * scale), ty)], width=2)
        label(tx, iy0 + int(2 * scale), "thermometer", size=16)

    elif kind == "burner":
        # tripod + wide flask over a Bunsen-style flame (flame below the flask base)
        fx = cx + int(30 * scale)
        ring_y = bench_y - int(52 * scale)
        line([(fx - int(98 * scale), ring_y), (fx + int(98 * scale), ring_y)], width=5)
        for lx in (fx - int(98 * scale), fx + int(98 * scale)):
            line([(lx, ring_y), (lx + (int(14 * scale) if lx < fx else -int(14 * scale)), bench_y)], width=4)
        # wide conical flask sitting on the tripod ring
        draw.polygon([(fx - int(46 * scale), ring_y), (fx - int(18 * scale), bench_y - int(160 * scale)),
                      (fx + int(18 * scale), bench_y - int(160 * scale)), (fx + int(46 * scale), ring_y)],
                     fill=_GLASS_FILL, outline=INK, width=W3)
        rrect([fx - int(19 * scale), bench_y - int(202 * scale), fx + int(19 * scale), bench_y - int(158 * scale)],
              fill=_GLASS_FILL, outline=INK, width=3, radius=4)
        draw.polygon([(fx - int(34 * scale), bench_y - int(96 * scale)), (fx + int(34 * scale), bench_y - int(96 * scale)),
                      (fx + int(46 * scale), ring_y - 3), (fx - int(46 * scale), ring_y - 3)],
                     fill=_LIQUID)
        # burner: base + barrel on the bench, flame rising under the tripod ring
        rrect([fx - int(54 * scale), bench_y - int(16 * scale), fx + int(54 * scale), bench_y], fill=_METAL, radius=8)
        rrect([fx - int(15 * scale), bench_y - int(34 * scale), fx + int(15 * scale), bench_y - int(14 * scale)], fill=_METAL, radius=4)
        draw.polygon([(fx, bench_y - int(66 * scale)), (fx - int(15 * scale), bench_y - int(32 * scale)),
                      (fx + int(15 * scale), bench_y - int(32 * scale))], fill=(247, 147, 29))
        draw.polygon([(fx, bench_y - int(52 * scale)), (fx - int(8 * scale), bench_y - int(33 * scale)),
                      (fx + int(8 * scale), bench_y - int(33 * scale))], fill=(252, 211, 77))
        label(fx, bench_y - int(228 * scale), "flask", size=16)
        label(fx - int(122 * scale), bench_y - int(34 * scale), "burner", size=15)

    elif kind == "gauge":
        # vessel + pipe up to a round pressure gauge
        gx, gy, gr = cx + int(70 * scale), iy0 + int(110 * scale), int(66 * scale)
        line([(cx + int(70 * scale), bench_y - int(120 * scale)), (gx, gy + gr)], width=7)
        draw.ellipse([gx - gr, gy - gr, gx + gr, gy + gr], fill=(255, 255, 255), outline=INK, width=4)
        import math as _m3
        for k in range(11):
            a = _m3.pi * (0.75 + 0.25 * k)
            line([(gx + int(gr * 0.78) * _m3.cos(a), gy - int(gr * 0.78) * _m3.sin(a)),
                  (gx + gr * _m3.cos(a), gy - gr * _m3.sin(a))], width=2)
        na = _m3.pi * 1.15
        line([(gx, gy), (gx + int(gr * 0.82) * _m3.cos(na), gy - int(gr * 0.82) * _m3.sin(na))], fill=RED, width=4)
        draw.ellipse([gx - 6, gy - 6, gx + 6, gy + 6], fill=INK)
        label(gx, gy - gr - int(28 * scale), "pressure gauge", size=16)
        draw.polygon([(cx - int(60 * scale), bench_y - int(120 * scale)), (cx + int(70 * scale), bench_y - int(120 * scale)),
                      (cx + int(46 * scale), bench_y), (cx - int(36 * scale), bench_y)], fill=_GLASS_FILL, outline=INK, width=W3)
        draw.polygon([(cx - int(44 * scale), bench_y - int(70 * scale)), (cx + int(54 * scale), bench_y - int(70 * scale)),
                      (cx + int(46 * scale), bench_y - 3), (cx - int(36 * scale), bench_y - 3)], fill=_LIQUID)
        label(cx, bench_y - int(44 * scale), "vessel", size=15)

    elif kind == "glassware":
        # Erlenmeyer flask (left) + beaker (right) on the bench
        fx = ix0 + int(130 * scale)
        draw.polygon([(fx - int(30 * scale), bench_y - int(210 * scale)), (fx + int(30 * scale), bench_y - int(210 * scale)),
                      (fx + int(96 * scale), bench_y), (fx - int(96 * scale), bench_y)], fill=_GLASS_FILL, outline=INK, width=W3)
        draw.polygon([(fx - int(58 * scale), bench_y - int(96 * scale)), (fx + int(58 * scale), bench_y - int(96 * scale)),
                      (fx + int(96 * scale), bench_y - 3), (fx - int(96 * scale), bench_y - 3)], fill=_LIQUID)
        label(fx, bench_y - int(238 * scale), "flask", size=16)
        bx = ix1 - int(130 * scale)
        draw.polygon([(bx - int(70 * scale), bench_y - int(190 * scale)), (bx + int(70 * scale), bench_y - int(190 * scale)),
                      (bx + int(56 * scale), bench_y), (bx - int(56 * scale), bench_y)], fill=_GLASS_FILL, outline=INK, width=W3)
        draw.rectangle([bx - int(58 * scale), bench_y - int(104 * scale), bx + int(58 * scale), bench_y - 3], fill=(168, 214, 180))
        label(bx, bench_y - int(218 * scale), "beaker", size=16)
        # test-tube rack behind
        for i, tx in enumerate((cx - int(70 * scale), cx, cx + int(70 * scale))):
            rrect([tx - int(17 * scale), bench_y - int(150 * scale), tx + int(17 * scale), bench_y - int(40 * scale)],
                  fill=_GLASS_FILL, outline=TEAL_DARK, width=2, radius=12)
            draw.rectangle([tx - int(13 * scale), bench_y - int(96 * scale), tx + int(13 * scale), bench_y - int(52 * scale)],
                           fill=_AMBER_LIQ if i % 2 else _LIQUID)

    else:  # generic bench setup: stand + flask + beaker
        sx = ix0 + int(80 * scale)
        rrect([sx - int(60 * scale), bench_y - int(2 * scale), sx + int(60 * scale), bench_y + int(12 * scale)], fill=_METAL, radius=4)
        line([(sx, bench_y), (sx, iy0 + int(60 * scale))], width=6)
        fx = cx + int(20 * scale)
        line([(sx, bench_y - int(180 * scale)), (fx, bench_y - int(180 * scale))], width=5)
        rrect([fx - int(13 * scale), bench_y - int(206 * scale), fx + int(13 * scale), bench_y - int(160 * scale)],
              fill=_GLASS_FILL, outline=INK, width=3, radius=4)
        draw.polygon([(fx - int(13 * scale), bench_y - int(160 * scale)), (fx + int(13 * scale), bench_y - int(160 * scale)),
                      (fx + int(76 * scale), bench_y), (fx - int(76 * scale), bench_y)], fill=_GLASS_FILL, outline=INK, width=W3)
        draw.polygon([(fx - int(42 * scale), bench_y - int(84 * scale)), (fx + int(42 * scale), bench_y - int(84 * scale)),
                      (fx + int(76 * scale), bench_y - 3), (fx - int(76 * scale), bench_y - 3)], fill=_LIQUID)
        bx = ix1 - int(96 * scale)
        draw.polygon([(bx - int(54 * scale), bench_y - int(150 * scale)), (bx + int(54 * scale), bench_y - int(150 * scale)),
                      (bx + int(44 * scale), bench_y), (bx - int(44 * scale), bench_y)], fill=_GLASS_FILL, outline=INK, width=W3)
        draw.rectangle([bx - int(44 * scale), bench_y - int(82 * scale), bx + int(44 * scale), bench_y - 3], fill=(168, 214, 180))
        label(sx, bench_y + int(18 * scale), "stand", size=15)
        label(fx, bench_y - int(234 * scale), "apparatus", size=16)

    caption = _VISUAL_CAPTIONS.get(kind, _VISUAL_CAPTIONS["generic"])
    for j, ln in enumerate(_wrap(draw, caption, F(18, True), (x1 - x0) - int(40 * scale))[:2]):
        txt(cx, y1 - int(44 * scale) + j * int(24 * scale), ln, size=18)
    return kind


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
    CW = int(W * 0.54)  # left content column width (right side = visual panel)
    # header band
    band_h = int(14 * scale) + int(64 * scale)
    draw.rectangle([0, 0, W, band_h], fill=AMBER if is_safety else TEAL_DARK)
    draw.text((int(36 * scale), int(18 * scale)), "LabGuide AI", font=F(26, True), fill=(255, 255, 255))
    scene_label = f"Scene {scene.get('scene', '?')} · {scene.get('duration', '')}"
    tw = draw.textlength(scene_label, font=F(18))
    draw.text((W - tw - int(36 * scale), int(26 * scale)), scene_label, font=F(18), fill=(255, 255, 255))
    y = band_h + int(28 * scale)
    # title
    for line in _wrap(draw, scene.get("title", ""), F(44, True), CW - int(72 * scale))[:2]:
        draw.text((int(36 * scale), y), line, font=F(44, True), fill=INK)
        y += int(56 * scale)
    y += int(10 * scale)
    # component diagram boxes for the overview scene
    if components:
        cols = 2
        box_w, box_h = int((CW - int(72 * scale) - (cols - 1) * int(16 * scale)) / cols), int(92 * scale)
        x0, y0 = int(36 * scale), y
        for i, c in enumerate(components[:4]):
            name = c["name"] if isinstance(c, dict) else getattr(c, "name", str(c))
            r, col = divmod(i, cols)
            x, yy = x0 + col * (box_w + int(16 * scale)), y0 + r * (box_h + int(14 * scale))
            draw.rounded_rectangle([x, yy, x + box_w, yy + box_h], radius=int(12 * scale),
                                   outline=TEAL, width=max(2, int(3 * scale)), fill=(255, 255, 255))
            for j, line in enumerate(_wrap(draw, name, F(20, True), box_w - int(20 * scale))[:2]):
                draw.text((x + int(12 * scale), yy + int(12 * scale) + j * int(26 * scale)),
                          line, font=F(20, True), fill=TEAL_DARK)
        y = y0 + ((min(len(components), 4) - 1) // cols + 1) * (box_h + int(14 * scale)) + int(8 * scale)
    # on-screen text (the slide's teaching points - not the full narration dump);
    # sparse slides get larger type so they don't look empty.
    body = scene.get("on_screen_text") or scene.get("visual") or ""
    lines = _wrap(draw, body, F(26), CW - int(72 * scale))[:5]
    body_size, leading = (34, 46) if len(lines) <= 2 else ((30, 42) if len(lines) <= 4 else (26, 36))
    if body_size != 26:
        lines = _wrap(draw, body, F(body_size), CW - int(72 * scale))[:5]
    for line in lines:
        draw.text((int(36 * scale), y), line, font=F(body_size), fill=INK)
        y += int(leading * scale)
    # visual panel: drawn apparatus schematic (labelled diagram, never a fabricated photo);
    # a drawing glitch must never fail the render, hence the guard.
    _callout_h = int(86 * scale) if (scene.get("safety_callout") or "") else 0
    _panel_y1 = H - int(56 * scale) - (_callout_h + int(14 * scale) if _callout_h else int(20 * scale))
    try:
        _draw_visual(draw, scene, components,
                     [int(W * 0.575), band_h + int(24 * scale), W - int(36 * scale), _panel_y1], F, scale)
    except Exception:
        pass
    # safety callout box
    callout = scene.get("safety_callout") or ""
    if callout:
        box_h = int(86 * scale)
        by = H - box_h - int(56 * scale)
        draw.rounded_rectangle([int(36 * scale), by, CW - int(36 * scale), by + box_h],
                               radius=int(14 * scale), fill=AMBER_BG, outline=AMBER,
                               width=max(2, int(3 * scale)))
        draw.text((int(54 * scale), by + int(10 * scale)), "SAFETY", font=F(18, True), fill=AMBER)
        cy = by + int(36 * scale)
        for line in _wrap(draw, callout, F(20), CW - int(120 * scale))[:2]:
            draw.text((int(54 * scale), cy), line, font=F(20), fill=INK)
            cy += int(26 * scale)
    # footer + scene progress bar (scene/total passed in by render_lesson)
    draw.text((int(36 * scale), H - int(34 * scale)), "Approved lab record · Safety first",
              font=F(16), fill=MUTED)
    try:
        _cur, _tot = int(scene.get("scene") or 0), int(scene.get("_total_scenes") or 0)
    except (TypeError, ValueError):
        _cur, _tot = 0, 0
    if _tot > 1 and _cur >= 1:
        bw = int(280 * scale)
        bx0, by0 = W - int(36 * scale) - bw, H - int(30 * scale)
        draw.rounded_rectangle([bx0, by0, bx0 + bw, by0 + int(9 * scale)], radius=int(5 * scale),
                               fill=(220, 232, 228))
        draw.rounded_rectangle([bx0, by0, bx0 + int(bw * min(1.0, _cur / _tot)), by0 + int(9 * scale)],
                               radius=int(5 * scale), fill=TEAL)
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
            slide_scene = dict(scene, duration=f"{dur:.0f} sec", _total_scenes=len(scenes))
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
