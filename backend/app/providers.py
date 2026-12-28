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
        reason = "LLM_MODEL not set (or set LLM_MODEL=auto to auto-discover a current model)"
    elif not c["verified"]:
        reason = "provider configured but not pilot-verified (set LLM_VERIFIED=1 only after docs/03 5.5 gate)"
    else:
        reason = "LLM_ENABLED != 1"
    return {"usable": usable, "reason": reason, "model": c["model"] or None,
            "key_configured": c["configured"], "base_url_host": c["base_url"].split("/")[2] if "://" in c["base_url"] else c["base_url"]}


_MODEL_BAD_SUBSTRINGS = ("embed", "image", "tts", "aqa", "robotics", "vision")
_MODEL_PREFERENCE = ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash",
                     "gpt-4o-mini", "gpt-4o", "llama-3.3-70b-versatile", "llama-3.1-8b-instant")


def _list_models() -> list:
    """GET {base_url}/models -> [model ids] ([] on any failure)."""
    c = llm_config()
    try:
        r = httpx.get(f"{c['base_url'].rstrip('/')}/models",
                      headers={"Authorization": f"Bearer {_env('LLM_API_KEY')}"}, timeout=15)
        r.raise_for_status()
        return [m.get("id") for m in (r.json().get("data") or []) if m.get("id")]
    except Exception:
        return []


def _resolve_model(configured: str, exclude=()) -> str | None:
    """Effective model id. 'auto' (or empty) discovers one from the provider's
    /models list - necessary because public model ids get retired regularly
    (observed live: gemini-2.0-flash AND gemini-2.5-flash both 404 with
    'model not found' on the Gemini OpenAI-compatible endpoint)."""
    if configured and configured != "auto":
        return configured
    ids = [i for i in _list_models() if i not in exclude
           and not any(b in i.lower() for b in _MODEL_BAD_SUBSTRINGS)]
    if not ids:
        return None
    for pref in _MODEL_PREFERENCE:
        if pref in ids:
            return pref
    flash = [i for i in ids if "flash" in i.lower()]
    return (flash or ids)[0]


def _chat_once(c: dict, model: str, system: str, user: str, timeout: float, temperature: float) -> dict:
    try:
        r = httpx.post(
            f"{c['base_url'].rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {_env('LLM_API_KEY')}", "Content-Type": "application/json"},
            json={"model": model, "temperature": temperature,
                  "messages": [{"role": "system", "content": system},
                               {"role": "user", "content": user}]},
            timeout=timeout,
        )
        r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"].strip()
        return {"ok": True, "text": text, "model": model, "http_code": 200}
    except httpx.HTTPStatusError as e:
        code = e.response.status_code if e.response is not None else "?"
        hint = {404: "model not found at this endpoint - check LLM_MODEL is a current, exact model id offered at LLM_BASE_URL (providers retire model ids), or set LLM_MODEL=auto to auto-discover",
                401: "API key rejected - check LLM_API_KEY",
                403: "API key forbidden - check LLM_API_KEY and provider permissions"}.get(code, "")
        return {"ok": False, "http_code": code, "model": model,
                "reason": f"LLM provider HTTP {code}: {hint or e}"[:260]}
    except Exception as e:  # provider down/rate-limited -> caller falls back honestly
        return {"ok": False, "http_code": None, "model": model,
                "reason": f"LLM provider unavailable: {type(e).__name__}: {e}"[:200]}


def _llm_chat(system: str, user: str, timeout: float = 60, temperature: float = 0.2) -> dict:
    """Chat-completions call with model self-healing: LLM_MODEL=auto discovers
    a current chat model from the provider's /models list; a configured model
    that 404s (retired id) triggers one discovery retry with a valid model.
    The single transport for Tier-3 answers, topic drafting, the admin test."""
    st = llm_status()
    if not st["usable"]:
        return {"ok": False, "reason": st["reason"]}
    c = llm_config()
    effective = _resolve_model(c["model"])
    if not effective:
        return {"ok": False, "reason": "LLM_MODEL=auto but the provider's /models list returned no usable chat model - set LLM_MODEL to an exact id from your provider dashboard"}
    res = _chat_once(c, effective, system, user, timeout, temperature)
    if res.get("ok"):
        return res
    if res.get("http_code") == 404 and c["model"] != "auto":
        alt = _resolve_model("auto", exclude={effective})
        if alt:
            retry = _chat_once(c, alt, system, user, timeout, temperature)
            if retry.get("ok"):
                retry["note"] = (f"configured model '{effective}' returned 404 (retired?); "
                                 f"auto-resolved to '{alt}' - pin LLM_MODEL={alt} in .env to make it explicit")
                return retry
            res = retry
        ids = [i for i in _list_models() if i != effective][:6]
        if ids:
            res = dict(res, reason=(res["reason"] + f" Available models at provider: {', '.join(ids)}")[:300])
    return res


def llm_general_answer(question: str, language: str) -> dict:
    """Tier-3 general-knowledge answer via any OpenAI-compatible API. Never for
    lab-specific procedure/safety facts - callers label it accordingly."""
    system = (
        "You are LabGuide AI, a university lab teaching assistant. Answer general scientific "
        "concepts only, in simple language, defining technical terms. Never invent lab-specific "
        "procedures, specifications, model numbers, readings or safety requirements. If the "
        "question needs those, say so and advise asking an instructor/lab technician."
    )
    return _llm_chat(system, f"Language: {language}. Question: {question}", timeout=30)


def llm_draft_scenes(topic: str, language: str, version_type: str = "standard") -> dict:
    """Draft an 8-scene lesson script for a topic NOT in the approved database.

    Strict rules (enforced again by services.validate_topic_scenes): safety
    scene first; NO invented model numbers, specifications, readings,
    prices or expected results - quantities stay generic; defer to the
    official lab SOP/instructor for anything lab-specific. Output must be
    pure JSON: {"scenes":[{title,duration,visual,narration,on_screen_text,
    safety_callout,transition,production_notes} x8]} in the target language
    (roman-ur = Roman Urdu text)."""
    st = llm_status()
    if not st["usable"]:
        return {"ok": False, "reason": st["reason"]}
    length_note = {"short": "Keep narration concise (short lesson).",
                   "long": "Narration may be fuller, add one deeper-dive scene."}.get(version_type, "")
    system = (
        "You are LabGuide AI's lesson-script writer for a university lab. Write a safety-first "
        "educational lesson script about the given topic as strict JSON only - no markdown, no "
        "explanation outside the JSON. Schema: "
        '{"scenes":[{"scene":1,"title":"...","duration":"...","visual":"...","narration":"...",'
        '"on_screen_text":"...","safety_callout":"...","transition":"fade","production_notes":"..."}]} '
        "with EXACTLY 8 scenes in this order: 1 Safety First, 2 Introduction/purpose, 3 Overview of "
        "parts/concepts, 4 Working principle, 5 General procedure walkthrough, 6 Common mistakes, "
        "7 Summary, 8 Review questions. HARD RULES: scene 1 is safety (generic PPE + supervision + "
        "'follow your official lab SOP and instructor'); never invent model numbers, brands, prices, "
        "specifications, sensor readings or expected results - keep quantities generic ('a few "
        "minutes', 'until steady'); never present lab-specific rules as facts; write all text in the "
        "requested language (roman-ur means Roman Urdu in Latin script). " + length_note)
    user = f"Topic: {topic}\nLanguage: {language}\nVersion: {version_type}\nReturn only the JSON object."
    res = _llm_chat(system, user, timeout=180, temperature=0.3)
    if not res.get("ok"):
        return res
    import json
    import re as _re
    text = res["text"].strip()
    text = _re.sub(r"^```(?:json)?|```$", "", text, flags=_re.M).strip()
    start, end = text.find("{"), text.rfind("}")
    payload = None
    if start >= 0 and end > start:
        try:
            payload = json.loads(text[start:end + 1])
        except Exception:
            payload = None
    if payload is None and text.startswith("["):
        try:
            payload = {"scenes": json.loads(text)}
        except Exception:
            payload = None
    scenes = payload.get("scenes") if isinstance(payload, dict) else None
    if not isinstance(scenes, list) or not scenes:
        return {"ok": False, "reason": "LLM returned malformed lesson JSON (no scenes array)",
                "model": res.get("model")}
    return {"ok": True, "scenes": scenes, "model": res.get("model")}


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
