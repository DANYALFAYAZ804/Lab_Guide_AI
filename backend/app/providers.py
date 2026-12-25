"""External provider gateway (docs/02 10.2, docs/03 5.5, docs/08 Phase 7).

Hard rule from the blueprint: a provider is only *used* when it is configured
AND marked verified (LLM_VERIFIED=1 / ENABLE_EDGE_TTS=1 after a real pilot test).
Until then every function reports unavailable honestly and callers fall back to
the deterministic local engine / script delivery. Secrets never leave the server
and are never returned by status endpoints.
"""
import os
import shutil

import httpx

STORAGE_DIR = os.environ.get("STORAGE_DIR", "storage")


def _env(name, default=""):
    return os.environ.get(name, default).strip()


# ---------------------------------------------------------------- LLM gateway
def llm_config() -> dict:
    return {
        "enabled": _env("LLM_ENABLED") == "1",
        "verified": _env("LLM_VERIFIED") == "1",
        "configured": bool(_env("LLM_API_KEY")),
        "base_url": _env("LLM_BASE_URL", "https://api.openai.com/v1"),
        "model": _env("LLM_MODEL", ""),
    }


def llm_status() -> dict:
    c = llm_config()
    usable = c["enabled"] and c["verified"] and c["configured"] and bool(c["model"])
    if usable:
        reason = "configured and verified"
    elif not c["configured"]:
        reason = "no LLM_API_KEY set; using rule-based local engine"
    elif not c["model"]:
        reason = "LLM_MODEL not set"
    elif not c["verified"]:
        reason = "provider configured but not pilot-verified (set LLM_VERIFIED=1 only after docs/03 5.5 gate)"
    else:
        reason = "LLM_ENABLED != 1"
    return {"usable": usable, "reason": reason, "model": c["model"] or None,
            "base_url_host": c["base_url"].split("/")[2] if "://" in c["base_url"] else c["base_url"]}


def llm_general_answer(question: str, language: str) -> dict:
    """Tier-3 general-knowledge answer via any OpenAI-compatible API. Never for
    lab-specific procedure/safety facts - callers label it accordingly."""
    st = llm_status()
    if not st["usable"]:
        return {"ok": False, "reason": st["reason"]}
    c = llm_config()
    system = (
        "You are LabGuide AI, a university lab teaching assistant. Answer general scientific "
        "concepts only, in simple language, defining technical terms. Never invent lab-specific "
        "procedures, specifications, model numbers, readings or safety requirements. If the "
        "question needs those, say so and advise asking an instructor/lab technician."
    )
    try:
        r = httpx.post(
            f"{c['base_url'].rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {_env('LLM_API_KEY')}", "Content-Type": "application/json"},
            json={"model": c["model"], "temperature": 0.2,
                  "messages": [{"role": "system", "content": system},
                               {"role": "user", "content": f"Language: {language}. Question: {question}"}]},
            timeout=30,
        )
        r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"].strip()
        return {"ok": True, "text": text, "model": c["model"]}
    except Exception as e:  # provider down/rate-limited -> caller falls back honestly
        return {"ok": False, "reason": f"LLM provider unavailable: {type(e).__name__}"}


# ---------------------------------------------------------------- TTS
def tts_status() -> dict:
    enabled = _env("ENABLE_EDGE_TTS") == "1"
    try:
        import edge_tts  # noqa: F401
        installed = True
    except Exception:
        installed = False
    usable = enabled and installed
    if usable:
        reason = "edge-tts enabled"
    else:
        missing = []
        if not installed:
            missing.append("edge-tts not installed (requirements-optional.txt)")
        if not enabled:
            missing.append("ENABLE_EDGE_TTS != 1 (set after the voice pilot, docs/12)")
        reason = "; ".join(missing)
    return {"usable": usable, "installed": installed, "reason": reason,
            "browser_fallback": "window.speechSynthesis in the web UI"}


# Default Edge voices. Urdu: ur-PK-AsadNeural (alt ur-PK-UzmaNeural). Roman
# Urdu has NO native voice - it is read with an English voice and labelled.
_TTS_VOICE_DEFAULTS = {"ur": "ur-PK-AsadNeural", "roman-ur": "en-US-ChristopherNeural",
                       "en": "en-US-ChristopherNeural"}
_TTS_VOICE_ENV = {"ur": "TTS_VOICE_UR", "roman-ur": "TTS_VOICE_ROMAN_UR", "en": "TTS_VOICE_EN"}


def tts_voice_for(language: str) -> str:
    """Configured voice for a language (env override wins; used by the pilot)."""
    lang = language if language in _TTS_VOICE_DEFAULTS else "en"
    return _env(_TTS_VOICE_ENV[lang]) or _TTS_VOICE_DEFAULTS[lang]


def _edge_synthesize(text: str, voice: str, out_path: str) -> dict:
    """Direct Edge synthesis (no production gate). OPERATOR/PILOT USE ONLY -
    the serving path must go through synthesize_tts() and its gate."""
    import asyncio
    import edge_tts
    async def _run():
        comm = edge_tts.Communicate(text, voice)
        await comm.save(out_path)
    try:
        asyncio.run(_run())
        return {"ok": True, "path": out_path, "voice": voice}
    except Exception as e:
        return {"ok": False, "reason": f"TTS failed: {type(e).__name__}: {e}"[:300]}


def synthesize_tts(text: str, language: str, out_path: str) -> dict:
    """Optional free Edge neural TTS (requirements-optional.txt), production-gated."""
    st = tts_status()
    if not st["usable"]:
        return {"ok": False, "reason": st["reason"]}
    return _edge_synthesize(text, tts_voice_for(language), out_path)


# ---------------------------------------------------------------- rendering / storage
def ffmpeg_path():
    p = shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def render_status() -> dict:
    ff = ffmpeg_path()
    # A rendered lesson needs narration audio (TTS) - silent slideshows are not lessons.
    import importlib.util
    pillow = importlib.util.find_spec("PIL") is not None
    ready = bool(ff) and tts_status()["usable"] and pillow
    missing = [n for n, ok in [("ffmpeg", bool(ff)), ("verified TTS voice", tts_status()["usable"]),
                               ("Pillow", pillow)] if not ok]
    return {"ffmpeg_available": bool(ff), "pillow_available": pillow,
            "tts_usable": tts_status()["usable"], "mp4_render_usable": ready,
            "reason": ("ready" if ready else
                       f"MP4 rendering unavailable: missing {', '.join(missing)}; script/storyboard delivery is used until then")}


def storage_status() -> dict:
    backend = _env("STORAGE_BACKEND", "local")
    return {"backend": backend, "dir": STORAGE_DIR if backend == "local" else None,
            "s3_configured": bool(_env("S3_BUCKET") and _env("AWS_ACCESS_KEY_ID"))}


def providers_status() -> dict:
    return {"llm": llm_status(), "tts": tts_status(), "render": render_status(),
            "storage": storage_status(),
            "note": "Providers are used only when configured AND pilot-verified (docs/03 5.5). No capability is claimed otherwise."}
