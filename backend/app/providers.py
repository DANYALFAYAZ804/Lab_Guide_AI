"""External provider gateway (docs/02 10.2, docs/03 5.5, docs/08 Phase 7).

Hard rule from the blueprint: a provider is only *used* when it is configured
AND marked verified (LLM_VERIFIED=1 / ENABLE_EDGE_TTS=1 after a real pilot test).
Until then every function reports unavailable honestly and callers fall back to
the deterministic local engine / script delivery. Secrets never leave the server
and are never returned by status endpoints.
"""
import ast
import json
import os
import re
import shutil
import time

import httpx

_sleep = time.sleep  # patch point for tests (503 retry backoff)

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


def _ranked_models(ids) -> list:
    """Order discovered model ids best-first: known-good preference list,
    then stable Flash/Lite ids, then preview Flash ids, then anything else.
    Non-chat models (embedding/image/tts/...) are filtered out. Preview ids
    rank low because they are capacity-limited - observed live returning
    HTTP 503 'model overloaded' while stable ids served fine."""
    usable, seen = [], set()
    for i in ids or []:
        if not i or i in seen or any(b in i.lower() for b in _MODEL_BAD_SUBSTRINGS):
            continue
        seen.add(i)
        usable.append(i)

    def tier(m: str) -> int:
        low = m.lower()
        if m in _MODEL_PREFERENCE:
            return 0
        preview = "preview" in low or "-exp" in low
        if "flash" in low and "lite" in low and not preview:
            return 1
        if "flash" in low and not preview:
            return 2
        if "flash" in low and "lite" in low:
            return 3
        if "flash" in low:
            return 4
        return 5

    pref_index = {m: n for n, m in enumerate(_MODEL_PREFERENCE)}
    return sorted(usable, key=lambda m: (tier(m), pref_index.get(m, 99)))


def _resolve_model(configured: str, exclude=()) -> str | None:
    """Effective model id. 'auto' (or empty) discovers one from the provider's
    /models list - necessary because public model ids get retired regularly
    (observed live: gemini-2.0-flash AND gemini-2.5-flash both 404 with
    'model not found' on the Gemini OpenAI-compatible endpoint)."""
    if configured and configured != "auto":
        return configured
    ranked = [m for m in _ranked_models(_list_models()) if m not in exclude]
    return ranked[0] if ranked else None


# HTTP codes where trying another model (or a short same-model retry) can
# plausibly succeed: retired model (404), quota (429), plus transient
# provider errors / overloaded models (observed live: Gemini preview
# models return 503 while overloaded). 401/403/400 are NOT here - those
# fail identically on every model, so we surface them immediately.
_RETRYABLE_CODES = {429, 500, 502, 503, 504}
_FALLBACK_CODES = _RETRYABLE_CODES | {404}
_MAX_MODELS = 6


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
                403: "API key forbidden - check LLM_API_KEY and provider permissions",
                429: "rate/quota limit exceeded - the app retries other models automatically; if all fail, wait a minute or check the provider quota for this key",
                500: "provider internal error - the app retries other models automatically; retry shortly if all fail",
                502: "provider gateway error - the app retries other models automatically; retry shortly if all fail",
                503: "provider temporarily unavailable / model overloaded - the app retries and tries other models automatically; retry in a minute if all fail",
                504: "provider gateway timeout - the app retries other models automatically; retry shortly if all fail"}.get(code, "")
        return {"ok": False, "http_code": code, "model": model,
                "reason": f"LLM provider HTTP {code}: {hint or e}"[:280]}
    except httpx.TimeoutException as e:
        # Treat a hung model like a 504 so the caller can fall to another model.
        return {"ok": False, "http_code": 504, "model": model,
                "reason": f"LLM provider HTTP 504: request timed out - the app retries other models automatically ({type(e).__name__})"[:280]}
    except Exception as e:  # provider down/rate-limited -> caller falls back honestly
        return {"ok": False, "http_code": None, "model": model,
                "reason": f"LLM provider unavailable: {type(e).__name__}: {e}"[:200]}


def _llm_chat(system: str, user: str, timeout: float = 60, temperature: float = 0.2) -> dict:
    """Chat-completions call with model self-healing across a candidate chain:

    - ``LLM_MODEL=auto``: candidates are discovered from the provider's
      /models list, best-first (stable ids before capacity-limited previews).
    - A pinned model is tried first; on 404 (retired id) or a transient
      429/5xx (e.g. an overloaded model returning live-observed HTTP 503),
      the chain discovers the provider's models and falls through them,
      with one short same-model retry for transient codes.
    - 401/403/400 fail immediately - another model cannot fix a bad key.

    The single transport for Tier-3 answers, topic drafting, the admin test.
    Success via a fallback model carries a ``note`` naming the resolved id
    (the Admin test button shows the model actually used)."""
    st = llm_status()
    if not st["usable"]:
        return {"ok": False, "reason": st["reason"]}
    c = llm_config()
    configured = c["model"]
    discovered = False
    if configured and configured != "auto":
        candidates = [configured]
    else:
        candidates = _ranked_models(_list_models())[:_MAX_MODELS]
        discovered = True
        if not candidates:
            return {"ok": False, "reason": "LLM_MODEL=auto but the provider's /models list returned no usable chat model - set LLM_MODEL to an exact id from your provider dashboard"}
    tried = []  # [(model, http_code)] in failure order
    res = None
    idx = 0
    while idx < len(candidates):
        model = candidates[idx]
        for attempt in range(2):
            res = _chat_once(c, model, system, user, timeout, temperature)
            if res.get("ok"):
                break
            if res.get("http_code") in _RETRYABLE_CODES and attempt == 0:
                _sleep(0.5)  # transient blip: one short same-model retry
                continue
            break
        if res.get("ok"):
            if idx > 0:
                first_code = tried[0][1] if tried else "?"
                res = dict(res)
                res["note"] = (f"configured model '{candidates[0]}' unavailable (HTTP {first_code}); "
                               f"auto-resolved to '{model}' - pin LLM_MODEL={model} in .env to make it explicit")
            return res
        code = res.get("http_code")
        tried.append((model, code))
        if code not in _FALLBACK_CODES:
            return res  # bad key / bad request: other models fail the same way
        if not discovered:
            discovered = True
            for m in _ranked_models(_list_models()):
                if m not in candidates:
                    candidates.append(m)
            candidates = candidates[:_MAX_MODELS + 1]
            if len(candidates) == 1:
                break  # pinned model failed and provider lists no alternatives
        idx += 1
    # Every candidate failed with a fallback-eligible code: say what was tried.
    if res is not None and len(tried) > 1:
        summary = ", ".join(f"{m} HTTP {code}" for m, code in tried)
        res = dict(res, reason=(res["reason"] + f" Tried models: {summary}")[:340])
    if res is not None and res.get("http_code") == 404:
        tried_set = {t[0] for t in tried}
        avail = [m for m in candidates if m not in tried_set]
        if not avail and len(candidates) > 1:
            avail = candidates  # every discovered id was tried; list them all
        if avail:
            res = dict(res, reason=(res["reason"] + f" Available models at provider: {', '.join(avail[:6])}")[:360])
    return res if res is not None else {"ok": False, "reason": "LLM provider unavailable: no model attempted"}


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


def _try_parse_jsonish(candidate: str):
    """Parse a candidate reply: JSON allowing literal control characters in
    strings (a very common LLM slip), trailing-comma-repaired JSON, then
    Python-literal (single-quoted dicts). Returns (ok, value)."""
    variants = [candidate]
    repaired = re.sub(r",(\s*[}\]])", r"\1", candidate)
    if repaired != candidate:
        variants.append(repaired)
    for v in variants:
        try:
            return True, json.loads(v, strict=False)
        except Exception:
            pass
    for v in variants:
        try:
            val = ast.literal_eval(v)
            if isinstance(val, (dict, list)):
                return True, val
        except Exception:
            pass
    return False, None


def _balanced_slice(text: str, start: int):
    """Substring from `start` to its matching close-brace/bracket, respecting
    JSON strings (so prose before/after the JSON is ignored). Returns the
    incomplete tail if the reply was truncated."""
    stack, in_str, esc = [], False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if not stack:
                return None
            opener = stack.pop()
            if (opener == "{" and ch != "}") or (opener == "[" and ch != "]"):
                return None
            if not stack:
                return text[start:i + 1]
    return text[start:]


def _close_truncated(s: str) -> str:
    """Close a reply truncated mid-string/mid-object (output-token limit):
    terminate the dangling string, drop a dangling comma, close brackets."""
    stack, in_str, esc = [], False, False
    for ch in s:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]" and stack:
            stack.pop()
    out = s + ('"' if in_str else "")
    out = re.sub(r",\s*$", "", out)
    while stack:
        out += "}" if stack.pop() == "{" else "]"
    return out


def _scenes_from_payload(payload):
    if isinstance(payload, list):
        return payload if payload else None
    if isinstance(payload, dict):
        for k, v in payload.items():
            if isinstance(k, str) and k.lower() == "scenes" and isinstance(v, list) and v:
                return v
    return None


def _extract_scenes(text: str):
    """Best-effort extraction of a scenes list from a raw LLM reply.
    Tolerates markdown fences, surrounding prose, a bare array root,
    literal line breaks inside strings, trailing commas, single-quoted
    JSON, and truncated output. Returns the scenes list or None."""
    if not text:
        return None
    cleaned = re.sub(r"```(?:json)?", "", text, flags=re.I).strip()
    candidates = []

    def _add(c):
        if c and c not in candidates:
            candidates.append(c)

    _add(cleaned)
    starts = [i for i, ch in enumerate(cleaned) if ch in "{["]
    if starts:
        _add(_balanced_slice(cleaned, starts[0]))
    if "{" in cleaned and "}" in cleaned:
        _add(cleaned[cleaned.find("{"):cleaned.rfind("}") + 1])
    if "[" in cleaned and "]" in cleaned:
        _add(cleaned[cleaned.find("["):cleaned.rfind("]") + 1])
    for cand in candidates:
        ok, val = _try_parse_jsonish(cand)
        if ok:
            scenes = _scenes_from_payload(val)
            if scenes:
                return scenes
    for cand in candidates:  # last resort: truncated reply
        repaired = _close_truncated(cand)
        if repaired != cand:
            ok, val = _try_parse_jsonish(repaired)
            if ok:
                scenes = _scenes_from_payload(val)
                if scenes:
                    return scenes
    return None


def _scenes_complete_enough(scenes) -> bool:
    """Caller-side sanity (mirrors the validator's core): 6-10 scene objects
    each with title+narration. Prevents a salvaged-but-partial truncated
    reply from short-circuiting the corrective retry."""
    return (isinstance(scenes, list) and 6 <= len(scenes) <= 10
            and all(isinstance(s, dict) and str(s.get("title") or "").strip()
                    and str(s.get("narration") or "").strip() for s in scenes))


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
    length_note = {"short": "Keep narration concise (short lesson): at most 2 short sentences per scene.",
                   "long": "Narration may be fuller, add one deeper-dive scene."}.get(version_type, "")
    # Script enforcement (live-observed: an Urdu request returned Roman Urdu
    # narration with English visual/production fields). ALL fields, in the
    # requested script; Scene 1 keeps the exact English words "Safety First"
    # so the structural safety-first validation can recognise it.
    lang_note = {
        "ur": ("LANGUAGE/SCRIPT (critical): write ALL text fields (title, visual, narration, "
               "on_screen_text, safety_callout, production_notes) in Urdu script only (Arabic/"
               "Nastaliq characters) - never Roman Urdu, never Latin transliteration. Technical "
               "names like Boyle's Law may stay in English. EXCEPTION: the Scene 1 title must "
               "begin with the exact English words Safety First, followed by its Urdu rendering "
               "in parentheses."),
        "roman-ur": ("LANGUAGE/SCRIPT (critical): write ALL text fields (title, visual, narration, "
                     "on_screen_text, safety_callout, production_notes) in Roman Urdu (Latin "
                     "script) only - never Urdu script."),
        "en": ("LANGUAGE (critical): write ALL text fields (title, visual, narration, "
               "on_screen_text, safety_callout, production_notes) in English."),
    }.get(language, "")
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
        "requested language (roman-ur means Roman Urdu in Latin script). "
        "JSON HYGIENE (critical): the reply must be parseable JSON - double quotes only for keys and "
        "strings, escape any double quote inside a string, never put a literal line break inside a "
        "string value, no trailing commas, no markdown fences. " + lang_note + " " + length_note)
    user = f"Topic: {topic}\nLanguage: {language}\nVersion: {version_type}\nReturn only the JSON object."
    res = _llm_chat(system, user, timeout=180, temperature=0.3)
    if not res.get("ok"):
        return res
    scenes = _extract_scenes(res.get("text") or "")
    if _scenes_complete_enough(scenes):
        return {"ok": True, "scenes": scenes, "model": res.get("model")}
    # Live-observed failure: the provider answered but the reply was not
    # parseable/complete JSON. One corrective retry (stricter + shorter)
    # usually fixes slider-layer formatting slips without user involvement.
    retry_system = (system + " IMPORTANT: your previous reply could not be parsed as JSON. Reply with "
                    'ONLY the JSON object {"scenes":[...]} - no markdown fences, no commentary before '
                    "or after. Double-quoted keys/strings only, escape inner double quotes, no literal "
                    "line breaks inside string values, no trailing commas, and keep every narration to "
                    "at most 3 short sentences.")
    res2 = _llm_chat(retry_system, user, timeout=180, temperature=0.1)
    if not res2.get("ok"):
        return {"ok": False,
                "reason": f"LLM returned malformed lesson JSON and the automatic retry failed: {res2.get('reason')}",
                "model": res.get("model")}
    scenes = _extract_scenes(res2.get("text") or "")
    if _scenes_complete_enough(scenes):
        return {"ok": True, "scenes": scenes, "model": res2.get("model")}
    snippet = re.sub(r"\s+", " ", res2.get("text") or "").strip()[:200]
    reason = "LLM returned malformed lesson JSON (no complete scenes array) even after an automatic retry"
    if snippet:
        reason += f"; model reply starts: {snippet!r}"
    return {"ok": False, "reason": reason, "model": res2.get("model")}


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
