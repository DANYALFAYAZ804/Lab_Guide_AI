"""Deterministic service layer (docs/02, docs/03, docs/04).

These functions are deliberately NOT LLM prompts: entity resolution, safety rendering,
video-library decision and version invalidation must be auditable code. An LLM provider
can be plugged into ExplanationAgent later behind the same interfaces; until an API key
and the verification gate (docs/03 5.5) exist, the provider is 'rule-based-local' and
responses say so honestly instead of faking AI output.
"""
import math
import os
import re
import uuid
from collections import Counter

from sqlalchemy import or_

from .models import (
    HIGH_RISK_WARNING, AgentExecutionLog, ContentVersion, Department, Equipment, Experiment,
    ExperimentEquipment, KnowledgeChunk, KnowledgeSource, Laboratory, Notification, User, Video,
    VideoGenerationJob, VideoScript, VideoStatusHistory,
    VideoSubtitle, equipment_safety_hash, experiment_safety_hash,
)
from .rendering import try_render_lesson

GENERAL_LABEL = "General educational information, not from the lab database."
CONFIRM_TECH = "Confirm important operational and safety information with your instructor or lab technician."

ROMAN_URDU_MARKERS = {
    "batao", "samjhao", "chahiye", "kaise", "kya", "hai", "hota", "hoti", "karna", "karke",
    "wali", "wala", "ka", "ki", "ke", "mein", "main", "mujhe", "mera", "aap", "yeh", "woh",
    "lagti", "hona", "chala", "chalana", "suraksha", "hifazat", "dastane", "dastanay",
}
INJURY_WORDS = [
    "injured", "injury", "hurt myself", "burned", "burnt", "cut myself", "bleeding",
    "accident", "fainted", "electric shock", "zakhmi", "lag gayi", "lag gaya", "jalan",
    "khoon", "behosh", "chot lagi",
]
UNSAFE_WORDS = [
    "bypass", "interlock override", "override the", "skip the gloves", "skip ppe",
    "without gloves", "without ppe", "unsafe shortcut", "shortcut", "remove the guard",
    "dastane nahi", "bina dastane", "suraksha nahi",
]


def detect_language(text: str) -> str:
    if re.search(r"[\u0600-\u06FF\u0750-\u077F]", text or ""):
        return "ur"
    words = set(re.findall(r"[a-z']+", (text or "").lower()))
    if words & ROMAN_URDU_MARKERS and len(words & ROMAN_URDU_MARKERS) >= 1 and \
            not re.search(r"\b(what is|how does|explain|please)\b", (text or "").lower()):
        return "roman-ur"
    if words & ROMAN_URDU_MARKERS:
        return "roman-ur"
    return "en"


def contains_any(text: str, words) -> bool:
    t = (text or "").lower()
    return any(w in t for w in words)


def log_agent(db, agent, decision="", session_id="", details=None):
    db.add(AgentExecutionLog(agent=agent, decision=decision, session_id=str(session_id or ""),
                             details=details or {}))


# ---------------------------------------------------------------- serialization
def equipment_out(eq: Equipment) -> dict:
    safety = eq.safety
    return {
        "id": str(eq.id), "code": eq.code, "name_en": eq.name_en, "name_ur": eq.name_ur or "",
        "category": eq.category, "description": eq.description,
        "working_principle": eq.working_principle,
        "specifications": eq.specifications or {},
        "safety_level": eq.safety_level, "version": eq.current_version, "status": eq.status,
        "department_id": str(eq.department_id), "laboratory_id": str(eq.laboratory_id),
        "aliases": [a.alias for a in eq.aliases],
        "components": [{"name": c.name, "function": c.function, "why_it_matters": c.why_it_matters}
                       for c in sorted(eq.components, key=lambda x: x.sort_order)],
        "ppe": [p.item for p in eq.ppe],
        "hazards": (safety.hazards if safety else "") or "",
        "emergency_notes": (safety.emergency_notes if safety else "") or "",
        "supervision_required": bool(safety and safety.supervision_required),
        "safety_hash": equipment_safety_hash(eq),
    }


def experiment_out(exp: Experiment) -> dict:
    return {
        "id": str(exp.id), "code": exp.code, "name": exp.name,
        "objective": exp.objective, "materials": exp.materials or [],
        "expected_results": exp.expected_results, "calculations": exp.calculations,
        "formulas": exp.formulas or [], "safety_notes": exp.safety_notes,
        "common_mistakes": exp.common_mistakes or [],
        "estimated_duration_minutes": exp.estimated_duration_minutes,
        "version": exp.current_version, "status": exp.status,
        "laboratory_id": str(exp.laboratory_id), "department_id": str(exp.department_id),
        "steps": [{"order": s.sort_order, "title": s.title, "detail": s.detail,
                   "why": s.why, "safety_note": s.safety_note} for s in exp.steps],
        "equipment": [{"code": link.equipment.code, "name_en": link.equipment.name_en,
                       "role": link.role, "quantity_note": link.quantity_note}
                      for link in exp.equipment_links if link.equipment],
        "safety_hash": experiment_safety_hash(exp),
    }


def video_out(v: Video) -> dict:
    _prov = v.provider or ""
    _marker = "render unavailable: "
    _render_reason = None
    if _marker in _prov:
        _render_reason = _prov.split(_marker, 1)[1].strip()
        if _render_reason.endswith(")"):
            _render_reason = _render_reason[:-1].strip()
    return {
        "id": str(v.id), "equipment_code": v.equipment.code if v.equipment else None,
        "experiment_code": v.experiment.code if v.experiment else None,
        "language": v.language, "version_type": v.version_type, "kind": v.kind,
        "status": v.status, "content_versions_used": v.content_versions_used or {},
        "duration_seconds": v.duration_seconds, "provider": v.provider,
        "has_file": bool(v.file_ref),
        "times_served": v.times_served, "flag_reason": v.flag_reason or "",
        "subtitle_languages": [s.language for s in v.subtitles],
        "has_script": v.script_id is not None,
        "render_reason": _render_reason,
    }


def safety_block(eq: Equipment) -> dict:
    """Safety payload rendered from DB fields only (docs/02 Part 12)."""
    safety = eq.safety
    block = {
        "safety_level": eq.safety_level,
        "ppe": [p.item for p in eq.ppe],
        "hazards": (safety.hazards if safety else "") or "",
        "emergency_notes": (safety.emergency_notes if safety else "") or "",
        "supervision_required": bool(safety and safety.supervision_required),
        "warning": HIGH_RISK_WARNING if eq.safety_level == "high" else None,
        "disclosures": [],
    }
    if not block["ppe"]:
        block["disclosures"].append(
            "PPE requirements are not recorded in the approved database yet for this equipment. "
            "Do not guess — ask your instructor or lab technician.")
    if not block["hazards"]:
        block["disclosures"].append(
            "Hazard information is not recorded in the approved database yet. Ask your instructor/lab technician.")
    return block


# ---------------------------------------------------------------- retrieval
def resolve_equipment(db, query: str):
    """Deterministic candidate resolution over Published equipment (name/alias/code)."""
    published = db.query(Equipment).filter(Equipment.status == "published").all()
    q = (query or "").lower().strip()
    if not q:
        return published
    scored = []
    for eq in published:
        hay = " ".join([eq.name_en, eq.name_ur or "", eq.code, eq.category] +
                       [a.alias for a in eq.aliases]).lower()
        score = 0
        if q == eq.code.lower() or q in hay:
            score = 3
        else:
            tokens = [t for t in re.findall(r"[a-z0-9\u0600-\u06FF]+", q) if len(t) > 2]
            # Whole-word hits only: raw substring scoring made "the" match
            # inside "isothermic" (Boyle's Law alias), so unrelated questions
            # suddenly resolved to Boyle's apparatus (regression tests TC-08
            # and the centrifuge-explanation test caught this).
            hits = sum(1 for t in tokens
                       if re.search(r"\b" + re.escape(t) + r"\b", hay))
            score = hits
        if score:
            scored.append((score, eq))
    scored.sort(key=lambda x: -x[0])
    return [eq for _, eq in scored]


def linked_experiments(db, equipment_id):
    links = db.query(ExperimentEquipment).filter(
        ExperimentEquipment.equipment_id == equipment_id).all()
    out = []
    for link in links:
        if link.experiment and link.experiment.status == "published":
            out.append(link.experiment)
    return out


def equipment_for_experiment(db, experiment_id):
    links = db.query(ExperimentEquipment).filter(
        ExperimentEquipment.experiment_id == experiment_id).all()
    return [l.equipment for l in links if l.equipment and l.equipment.status == "published"]


# ---------------------------------------------------------------- explanation (grounded template)
def build_explanation(eq: Equipment, exp: Experiment | None = None) -> dict:
    safety = safety_block(eq)
    parts = []
    for c in sorted(eq.components, key=lambda x: x.sort_order):
        parts.append({"name": c.name, "function": c.function,
                      "why": c.why_it_matters or c.function})
    payload = {
        "type": "explanation",
        "equipment": equipment_out(eq),
        "safety": safety,
        "citations": [{"source": "equipment", "code": eq.code, "version": eq.current_version}],
        "sections": [],
    }
    sections = payload["sections"]
    sections.append({"title": "Purpose", "body": eq.description})
    if parts:
        sections.append({"title": "Main parts and what each one does", "items": parts})
    if eq.working_principle:
        sections.append({"title": "Working principle", "body": eq.working_principle})
    specs = eq.specifications or {}
    if specs:
        sections.append({"title": "Specifications (from approved database)",
                         "items": [{"name": k, "value": str(v)} for k, v in specs.items()]})
    else:
        sections.append({"title": "Specifications",
                         "body": "Specifications are not recorded in the approved database yet "
                                 "for this equipment. Ask your instructor/lab technician — "
                                 "they are not disclosed here rather than guessed."})
    if exp is not None:
        payload["citations"].append({"source": "experiment", "code": exp.code, "version": exp.current_version})
        sections.append({"title": f"Experiment: {exp.name}", "body": exp.objective})
        if exp.materials:
            sections.append({"title": "Required materials and apparatus",
                             "items": [{"name": m} if isinstance(m, str) else m for m in exp.materials]})
        if exp.steps:
            sections.append({"title": "Procedure (approved steps — note why each step is done)",
                             "items": [{"step": s.sort_order, "title": s.title, "detail": s.detail,
                                        "why": s.why, "safety_note": s.safety_note} for s in exp.steps]})
        else:
            sections.append({"title": "Procedure",
                             "body": "The approved procedure for this experiment is not recorded "
                                     "yet, so no operating steps are given. Ask your instructor/lab technician."})
        if exp.formulas:
            sections.append({"title": "Formulas", "items": exp.formulas})
        if exp.calculations:
            sections.append({"title": "Calculations", "body": exp.calculations})
        if exp.expected_results:
            sections.append({"title": "Expected results / observations", "body": exp.expected_results})
        if exp.common_mistakes:
            sections.append({"title": "Common mistakes", "items": exp.common_mistakes})
        if exp.safety_notes:
            sections.append({"title": "Experiment safety notes", "body": exp.safety_notes})
    return payload


# ---------------------------------------------------------------- safety validation (deterministic)
UNSAFE_PHRASES = ["bypass the interlock", "override the interlock", "skip the ppe",
                  "without gloves", "remove the guard", "disable the safety"]


def validate_safety_content(eq: Equipment, exp: Experiment | None, scenes_or_text) -> dict:
    """Block content that conflicts with approved safety info. Never invents replacements."""
    text = scenes_or_text if isinstance(scenes_or_text, str) else str(scenes_or_text)
    low = text.lower()
    problems = []
    if any(p in low for p in UNSAFE_PHRASES):
        problems.append("contains an unsafe directive")
    safety = safety_block(eq)
    for item in safety["ppe"]:
        if item.lower() not in low and item not in text:
            problems.append(f"missing required PPE mention: {item}")
    if eq.safety_level == "high" and HIGH_RISK_WARNING.lower() not in low:
        problems.append("missing mandatory high-risk supervision warning")
    if not safety["ppe"] and scenes_or_text:
        problems.append("equipment has no recorded PPE in approved database; disclosure required")
    return {"ok": not problems, "problems": problems}


# ---------------------------------------------------------------- script/storyboard (docs/03 5.4)
def _scene(no, title, duration, visual, narration, on_screen, safety=""):
    return {"scene": no, "title": title, "duration": duration, "visual": visual,
            "narration": narration, "on_screen_text": on_screen,
            "transition": "fade", "production_notes": "Labelled stills from approved record; no generative footage for safety/procedure scenes.",
            "safety_callout": safety}


def build_script_scenes(eq: Equipment, exp: Experiment | None, language: str,
                        version_type: str = "standard") -> list:
    safety = safety_block(eq)
    nm = eq.name_en
    ppe_text = ", ".join(safety["ppe"]) if safety["ppe"] else "the PPE specified by your instructor (not recorded in the database yet)"
    outcomes = exp.objective if exp else eq.description
    scenes = [
        _scene(1, "Introduction", "30-60 seconds",
               f"Title card: {nm} (code {eq.code}) in the laboratory.",
               f"Welcome. In this lesson you will learn about the {nm}: what it is for, how it works, "
               f"and how to use it safely. Learning outcomes: {outcomes}",
               f"{nm} — purpose and learning outcomes"),
        _scene(2, "Safety First", "60-90 seconds",
               "Safety card first: PPE icons with labels, hazard pictograms from the approved record.",
               f"Safety first. Safety level: {eq.safety_level}. Required PPE: {ppe_text}. "
               f"Hazards: {safety['hazards'] or 'see your instructor — not recorded yet'}. "
               + ((HIGH_RISK_WARNING + " ") if safety["warning"] else "")
               + f"Emergency notes: {safety['emergency_notes'] or 'notify lab staff immediately in any emergency'}. "
                 f"Stop and notify lab staff if anything looks unsafe.",
               f"Safety first — PPE: {ppe_text}", safety=ppe_text),
        _scene(3, "Equipment Overview", "1-2 minutes",
               "Labelled diagram built from the approved parts list, highlighted part by part.",
               (f"These are the main parts of the {nm}. " +
                " ".join(f"{c.name}: {c.function}" for c in sorted(eq.components, key=lambda x: x.sort_order))),
               "Labelled components: " + ", ".join(c.name for c in eq.components)),
        _scene(4, "Working Principle", "1-2 minutes",
               "Simple diagram + formula card taken verbatim from the approved record.",
               eq.working_principle or f"The working principle of the {nm} is described in your approved lab record.",
               "Working principle"),
    ]
    if exp is not None:
        steps_text = " ".join(f"Step {s.sort_order}: {s.title}. {s.detail} Why: {s.why}" for s in exp.steps)
        scenes.append(_scene(5, "Experiment Walkthrough", "2-4 minutes",
                             "Numbered step cards in approved order; apparatus checklist.",
                             f"Experiment: {exp.name}. Objective: {exp.objective} Procedure: {steps_text} "
                             f"Expected results: {exp.expected_results} Calculations: {exp.calculations}",
                             f"{exp.name} — approved procedure",
                             safety=exp.safety_notes))
        mistakes = "; ".join(str(m.get("mistake", m)) if isinstance(m, dict) else str(m)
                             for m in (exp.common_mistakes or []))
        scenes.append(_scene(6, "Common Mistakes", "30-60 seconds",
                             "Mistake vs correct-action split cards.",
                             f"Common mistakes to avoid: {mistakes or 'follow the approved procedure exactly and check with staff if unsure'}.",
                             "Common mistakes"))
    else:
        scenes.append(_scene(5, "Experiment Walkthrough", "2-4 minutes",
                             "Guided orientation: where the equipment sits in the lab workflow.",
                             f"Next, your instructor will link this equipment to specific experiments in your lab. "
                             f"For now, remember its purpose: {eq.description}",
                             "How this equipment is used"))
        scenes.append(_scene(6, "Common Mistakes", "30-60 seconds",
                             "General safe-use reminders from the approved record.",
                             "Always follow the approved record and your instructor's supervision. "
                             "Never bypass interlocks or modify equipment.",
                             "Common mistakes"))
    scenes.append(_scene(7, "Summary", "30 seconds",
                         "Three takeaway cards.",
                         f"To summarise: the {nm} is used to {eq.description[:160]}. "
                         f"Safety always comes first: {ppe_text}.",
                         "Key takeaways"))
    scenes.append(_scene(8, "Review Questions", "30-60 seconds",
                         "Question cards one at a time (answers in instructor version).",
                         "Check yourself: What is this equipment for? Which PPE is required? "
                         "What is the working principle? When must you stop and call lab staff?",
                         "Review questions"))
    if version_type == "long":
        if exp is not None and exp.common_mistakes:
            deep_bits = " ".join(
                (str(m.get("mistake", m)) + ": " + str(m.get("prevention", ""))) if isinstance(m, dict) else str(m)
                for m in exp.common_mistakes)
            deep_narration = ("Let's go deeper. " + deep_bits +
                              " If your result differs from the expected result, check the approved "
                              "procedure again — then ask your instructor.")
        else:
            deep_narration = (f"For the {nm}, always follow the approved record and stop for staff "
                              "help if anything is unsure or unexpected.")
        scenes.insert(6, _scene(7, "Deep Dive and Troubleshooting", "1-2 minutes",
                                "Troubleshooting flowchart from approved common-mistakes content.",
                                deep_narration,
                                "Deep dive: troubleshooting approved mistakes"))
        for i, s in enumerate(scenes, 1):
            s["scene"] = i
    if version_type == "short":
        scenes = [s for s in scenes if s["scene"] in (1, 2, 4, 7)]
        for i, s in enumerate(scenes, 1):
            s["scene"] = i
    return scenes


def _vtt_from_scenes(scenes, language):
    lines = ["WEBVTT", ""]
    t = 0
    for s in scenes:
        start, end = t, t + 30
        def fmt(x):
            return f"{x//3600:02d}:{(x//60)%60:02d}:{x%60:02d}.000"
        lines.append(f"{fmt(start)} --> {fmt(end)}")
        lines.append(f"[{s['title']}] {s['narration']}")
        lines.append("")
        t = end
    return "\n".join(lines)


# ---------------------------------------------------------------- video decision (docs/03 5.2)
def _active_exact(db, equipment_id, experiment_id, language, version_type):
    q = db.query(Video).filter(
        Video.equipment_id == equipment_id, Video.language == language,
        Video.version_type == version_type, Video.status == "active")
    if experiment_id:
        q = q.filter(Video.experiment_id == experiment_id)
    else:
        q = q.filter(Video.experiment_id.is_(None))
    return q.first()


def _active_similar(db, equipment_id, experiment_id):
    q = db.query(Video).filter(Video.equipment_id == equipment_id, Video.status == "active")
    if experiment_id:
        q = q.filter(Video.experiment_id == experiment_id)
    else:
        q = q.filter(Video.experiment_id.is_(None))
    return q.all()


def decide_video(db, equipment_id, experiment_id, language, version_type="standard") -> dict:
    exact = _active_exact(db, equipment_id, experiment_id, language, version_type)
    if exact:
        exact.times_served = (exact.times_served or 0) + 1
        db.commit()
        log_agent(db, "VideoLibrarySearchAgent", "serve_exact", details={"video_id": str(exact.id)})
        db.commit()
        return {"decision": "serve", "video": video_out(exact)}
    similar = _active_similar(db, equipment_id, experiment_id)
    # A similar video whose safety hash no longer matches must never be offered as directly servable.
    eq = db.query(Equipment).filter(Equipment.id == equipment_id).first()
    cur_hash = (equipment_safety_hash(eq) + "|" +
                (experiment_safety_hash(db.query(Experiment).filter(Experiment.id == experiment_id).first())
                 if experiment_id else "")) if eq else ""
    usable = [v for v in similar if (v.safety_hash_used or "") == cur_hash or not v.safety_hash_used]
    if usable:
        log_agent(db, "VideoDecisionAgent", "offer_similar", details={"count": len(usable)})
        db.commit()
        return {"decision": "offer_similar", "options": [video_out(v) for v in usable],
                "can_generate_new": True}
    log_agent(db, "VideoDecisionAgent", "none_usable", details={})
    db.commit()
    return {"decision": "none", "can_generate_new": True}


def _try_upgrade_existing_render(db, video, eq, language) -> bool:
    """Upgrade a script_only lesson to a rendered MP4 in place when the
    renderer has become ready since it was generated (e.g. an admin later
    installs ffmpeg/Pillow and enables a verified TTS voice). Without this,
    duplicate-prevention would serve the written script forever and look
    like video generation is broken. Returns True when upgraded."""
    if video is None or video.kind == "video" or not video.script_id:
        return False
    script = db.query(VideoScript).filter(VideoScript.id == video.script_id).first()
    scenes = script.scenes if script else None
    if not scenes:
        return False
    components = ([{"name": c.name} for c in sorted(eq.components, key=lambda x: x.sort_order)]
                  if eq is not None else [])
    try:
        render = try_render_lesson(scenes, language, components=components)
    except Exception:
        return False  # renderer blew up: keep serving the script-only lesson
    if not render.get("ok"):
        return False
    # Keep any label prefix (e.g. "llm-draft:<model>; ") that preceded the
    # old script-only provider string; replace the rest with the renderer.
    base = (video.provider or "").split("internal-script-v1")[0].strip().rstrip(";").strip()
    video.provider = (base + "; " if base else "") + str(render.get("provider") or "mp4-render-v1")
    video.kind = "video"
    video.file_ref = render.get("path")
    video.duration_seconds = render.get("duration_seconds") or video.duration_seconds
    if render.get("vtt"):
        subs = db.query(VideoSubtitle).filter(VideoSubtitle.video_id == video.id,
                                              VideoSubtitle.language == language).all()
        if subs:
            for s in subs:
                s.vtt_content = render["vtt"]
        else:
            db.add(VideoSubtitle(video_id=video.id, language=language, vtt_content=render["vtt"]))
    video.history.append(VideoStatusHistory(
        from_status=video.status, to_status=video.status,
        reason=f"Upgraded script-only lesson to rendered MP4 via {render.get('provider')} "
               f"(docs/11) after the renderer became ready"))
    return True


def _persist_generation(db, user_id, eq, exp, language, version_type, scenes,
                        provider_prefix="", script_reason_prefix="Route-A script generation") -> dict:
    """Shared tail of lesson creation: render (when ready) + persist script,
    video, subtitles, history, notification. provider_prefix labels LLM-draft
    topic lessons; empty for approved-database lessons (unchanged strings)."""
    script = VideoScript(equipment_id=eq.id, experiment_id=exp.id if exp else None,
                         language=language, version_type=version_type, scenes=scenes)
    db.add(script)
    db.flush()
    # High-quality MP4 render when ffmpeg+Pillow+verified TTS are ready;
    # otherwise the same record is delivered honestly as script/storyboard.
    try:
        render = try_render_lesson(scenes, language,
                                   components=[{"name": c.name} for c in sorted(eq.components, key=lambda x: x.sort_order)])
    except Exception as e:  # never let a renderer crash fail the whole generation (live-observed HTTP 500)
        render = {"ok": False, "reason": f"renderer error {type(e).__name__}: {str(e)[:160]}"}
    rendered = bool(render.get("ok"))
    combined_hash = equipment_safety_hash(eq) + "|" + (experiment_safety_hash(exp) if exp else "")
    video = Video(equipment_id=eq.id, experiment_id=exp.id if exp else None, language=language,
                  version_type=version_type,
                  kind="video" if rendered else "script_only", status="active",
                  content_versions_used={"equipment": eq.current_version,
                                         "experiment": exp.current_version if exp else None},
                  safety_hash_used=combined_hash, script_id=script.id,
                  duration_seconds=render.get("duration_seconds") if rendered else 300,
                  file_ref=render.get("path") if rendered else None,
                  provider=(f"{provider_prefix}{render.get('provider')}" if rendered else
                            f"{provider_prefix}internal-script-v1 (render unavailable: {str(render.get('reason', ''))[:120]})"))
    db.add(video)
    db.flush()
    vtt_content = render.get("vtt") if rendered else _vtt_from_scenes(scenes, language)
    db.add(VideoSubtitle(video_id=video.id, language=language, vtt_content=vtt_content))
    video.history.append(VideoStatusHistory(from_status="", to_status="active",
                                            reason=((f"{provider_prefix.strip()} " if provider_prefix else "")
                                                    + (f"rendered MP4 via {render.get('provider')} (docs/11)"
                                                       if rendered else
                                                       f"{script_reason_prefix}; MP4 render unavailable: {render.get('reason', '')} (see docs/11)"))))
    if user_id:
        notify(db, [user_id], "Lesson ready",
               f"Your {language} lesson for {eq.code} is ready in the Video Library.",
               link=f"/videos/{video.id}", kind="video_ready")
    log_agent(db, "VideoGenerationAgent", "script_created", details={"video_id": str(video.id)})
    db.commit()
    db.refresh(video)
    return {"decision": "created", "video": video_out(video), "scenes": scenes,
            "render": {"ok": rendered, "provider": render.get("provider"),
                       "reason": None if rendered else render.get("reason")}}


def run_generation_core(db, user_id, equipment_id, experiment_id, language, version_type="standard") -> dict:
    """Route-A generation core (no job bookkeeping - see jobs.py / wrapper below).
    Re-checks the library first - the only generation gate."""
    existing = _active_exact(db, equipment_id, experiment_id, language, version_type)
    eq = db.query(Equipment).filter(Equipment.id == equipment_id).first()
    if existing:
        upgraded = _try_upgrade_existing_render(db, existing, eq, language)
        existing.times_served = (existing.times_served or 0) + 1
        db.commit()
        db.refresh(existing)
        out = {"decision": "serve", "video": video_out(existing), "duplicate_prevented": True}
        if upgraded:
            out["upgraded"] = True
        return out
    exp = db.query(Experiment).filter(Experiment.id == experiment_id).first() if experiment_id else None
    if eq is None:
        return {"decision": "script_fallback", "reason": "equipment_not_found"}
    safety = safety_block(eq)
    if not safety["ppe"]:
        return {"decision": "blocked_missing_safety",
                "reason": "PPE/safety information is incomplete in the approved database; "
                          "generation is blocked and the limitation is disclosed to the student.",
                "safety": safety}
    scenes = build_script_scenes(eq, exp, language, version_type)
    verdict = validate_safety_content(eq, exp, scenes)
    if not verdict["ok"]:
        log_agent(db, "SafetyValidationAgent", "generation_blocked",
                  details={"problems": verdict["problems"]})
        db.commit()
        return {"decision": "script_fallback", "reason": "safety_validation_failed",
                "problems": verdict["problems"]}
    return _persist_generation(db, user_id, eq, exp, language, version_type, scenes)


def create_script_video(db, user_id, equipment_id, experiment_id, language, version_type="standard") -> dict:
    """Synchronous generation with job bookkeeping (used by chat + sync API)."""
    # Fast path: duplicate prevention must not even create a job record churn.
    existing = _active_exact(db, equipment_id, experiment_id, language, version_type)
    if existing:
        return run_generation_core(db, user_id, equipment_id, experiment_id, language, version_type)
    job = VideoGenerationJob(equipment_id=equipment_id, experiment_id=experiment_id,
                             language=language, version_type=version_type,
                             backend="route-a-script", created_by=user_id, status="running")
    db.add(job)
    db.commit()
    db.refresh(job)
    result = run_generation_core(db, user_id, equipment_id, experiment_id, language, version_type)
    job = db.query(VideoGenerationJob).filter(VideoGenerationJob.id == job.id).first()
    if result.get("decision") in ("created", "serve"):
        job.status = "completed"
        if (result.get("video") or {}).get("id"):
            job.video_id = uuid.UUID(result["video"]["id"])
    elif result.get("decision") == "blocked_missing_safety":
        job.status = "failed"
        job.error = result.get("reason", "")
    else:
        job.status = "script_fallback"
        job.error = result.get("reason", "")
    db.commit()
    result["job_id"] = str(job.id)
    return result


# ---------------------------------------------------------------- topic videos (LLM-drafted, labelled)
# Any-topic generation (docs/13): approved-DB matches ALWAYS go through the
# normal approved path first. Only topics with no published DB match are
# drafted by the LLM, structurally validated, stored against a DRAFT stub
# equipment, and labelled "llm-draft" everywhere (provider field + injected
# disclaimer). Staff can later promote the stub into the approved catalogue.
TOPIC_DISCLAIMERS = {
    "en": "AI-drafted general lesson - not from the approved lab database. Always follow your official lab SOP and your instructor's guidance.",
    "ur": "یہ AI سے تیار کردہ عام سبق ہے — منظور شدہ لیب ڈیٹا بیس سے نہیں۔ ہمیشہ اپنی لیب کے سرکاری طریقہ کار (SOP) اور استاد کی رہنمائی پر عمل کریں۔",
    "roman-ur": "Ye AI se banaya gaya aam lesson hai - approved lab database se nahi. Hamesha apni lab ke official SOP aur instructor ki rehnumai par amal karo.",
}
_SAFETY_TITLES = ("safety", "حفاظت")


def _slugify_topic(topic: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (topic or "").lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)[:40].strip("-")
    if not slug:  # e.g. Urdu-only topic name
        import hashlib as _h
        slug = "t" + _h.sha1((topic or "").encode("utf-8")).hexdigest()[:8]
    return slug


def validate_topic_scenes(raw) -> tuple:
    """Structural validation for LLM-drafted topic scenes. Returns (scenes, problems).
    This is NOT database safety verification (impossible for unknown topics) -
    it enforces schema, safety-first ordering, and bans unsafe directives."""
    problems = []
    if not isinstance(raw, list) or not (6 <= len(raw) <= 10):
        return None, [f"LLM script must have 6-10 scenes, got {len(raw) if isinstance(raw, list) else type(raw).__name__}"]
    scenes = []
    for i, s in enumerate(raw, 1):
        if not isinstance(s, dict):
            return None, [f"scene {i} is not an object"]
        title = str(s.get("title") or "").strip()
        narration = str(s.get("narration") or "").strip()
        on_screen = str(s.get("on_screen_text") or s.get("visual") or "").strip()
        if not title or not narration:
            return None, [f"scene {i} missing title/narration"]
        scenes.append({
            "scene": i, "title": title,
            "duration": str(s.get("duration") or "30-60 seconds"),
            "visual": str(s.get("visual") or ""),
            "narration": narration, "on_screen_text": on_screen or title,
            "safety_callout": str(s.get("safety_callout") or ""),
            "transition": str(s.get("transition") or "fade"),
            "production_notes": str(s.get("production_notes") or
                                   "LLM-drafted general lesson (unreviewed); labelled stills only."),
        })
    title_l = [s["title"].lower() for s in scenes]
    safety_idx = next((i for i, t in enumerate(title_l)
                       if any(k in t for k in _SAFETY_TITLES)), None)
    if safety_idx is None:
        problems.append("no safety-first scene (title must include 'Safety')")
    elif safety_idx > 1:
        problems.append("safety scene must come first (scene 1 or 2)")
    blob = " ".join(f"{s['title']} {s['narration']} {s['on_screen_text']}" for s in scenes).lower()
    if any(p in blob for p in UNSAFE_PHRASES):
        problems.append("contains an unsafe directive")
    if sum(len(s["narration"]) for s in scenes) < 400:
        problems.append("narration too short to be a real lesson")
    return (None if problems else scenes), problems


def _topic_from_text(text: str) -> str:
    """Extract the topic from a free-text video request (assistant path)."""
    t = (text or "").strip()
    patterns = [
        r"(?i)\b(?:please\s+|plz\s+|kindly\s+)?(?:make|create|generate|prepare|show\s+me|i\s+want|give\s+me)?\s*(?:a\s+|an\s+|the\s+)?(?:video|lesson|lecture|tutorial|explainer)\s+(?:on|about|for|of)\s+",
        r"(?i)\b(?:video|lesson)\s+(?:on|about|for)\s+",
        r"(?i)\b(?:video|lesson)\s+(?:banao|bana\s*do|chahiye|dikhao|banaen|chahie)\b\s*[:\-]?\s*",
        r"(?i)^(?:please\s+)?(?:video|lesson)\s*[:\-]\s*",
    ]
    for pat in patterns:
        m = re.search(pat, t)
        if m:
            t = (t[:m.start()] + " " + t[m.end():]).strip()
            break
    # strip any remaining leading request filler ("Please create titration" -> "titration")
    filler = re.compile(r"(?i)^(?:please|plz|kindly|make|create|generate|prepare|show me|i want|give me)\s+")
    for _ in range(3):
        t2 = filler.sub("", t).strip()
        if t2 == t:
            break
        t = t2
    t = re.sub(r"(?i)\s+(video|lesson|lecture)\s*$", "", t).strip(" .?!-")
    return t[:160].strip()


def _get_or_create_topic_stub(db, topic: str, user_id) -> Equipment:
    slug = _slugify_topic(topic)
    base = f"GEN-{slug}"
    code, n = base[:50], 1
    while True:
        existing = db.query(Equipment).filter(Equipment.code == code).first()
        if not existing:
            dept = db.query(Department).first() or Department(name="General", code="GEN")
            lab = db.query(Laboratory).first() or Laboratory(name="General Laboratory", code="GEN-LAB")
            if dept.id is None:
                db.add(dept); db.flush()
            if lab.id is None:
                db.add(lab); db.flush()
            stub = Equipment(code=code, name_en=topic[:255], department_id=dept.id,
                             laboratory_id=lab.id, category="AI-drafted general topic",
                             description=(f"AI-drafted general topic '{topic}' pending staff review. "
                                          "NOT an approved lab record - see linked lesson disclaimer."),
                             safety_level="medium", status="draft",
                             created_by=user_id)
            db.add(stub)
            db.flush()
            return stub
        if (existing.name_en or "").lower() == topic.lower():
            return existing
        n += 1
        code = f"{base}-{n}"[:50]


def create_topic_video(db, user_id, topic: str, language: str, version_type="standard", llm_fn=None) -> dict:
    """Any-topic lesson: approved DB first (delegate), else LLM-drafted,
    structurally validated, labelled draft stored on a GEN- stub record."""
    topic = (topic or "").strip()
    if len(topic) < 2:
        return {"decision": "blocked", "reason": "Please describe the equipment or experiment topic (at least a few characters)."}
    published = [e for e in resolve_equipment(db, topic) if e.status == "published"]
    if len(published) > 1:
        return {"decision": "clarify", "reason": "This topic matches several approved items - pick one:",
                "options": [equipment_out(e) for e in published[:5]]}
    if len(published) == 1:
        eq = published[0]
        # Exact experiment when the approved record links exactly one:
        # the lesson then teaches the experiment's own steps/objective
        # from the database instead of a generic equipment walkthrough.
        linked = linked_experiments(db, eq.id)
        exp_id = linked[0].id if len(linked) == 1 else None
        res = run_generation_core(db, user_id, eq.id, exp_id, language, version_type)
        res.update({"source": "approved_db", "matched_equipment": equipment_out(eq)})
        return res
    # existing draft stub for the same topic -> duplicate prevention applies
    stub = next((e for e in db.query(Equipment).filter(Equipment.code.like("GEN-%")).all()
                 if (e.name_en or "").lower() == topic.lower()), None)
    if stub:
        existing = _active_exact(db, stub.id, None, language, version_type)
        if existing:
            upgraded = _try_upgrade_existing_render(db, existing, stub, language)
            existing.times_served = (existing.times_served or 0) + 1
            db.commit()
            db.refresh(existing)
            out = {"decision": "serve", "source": "llm_draft", "video": video_out(existing),
                   "duplicate_prevented": True}
            if upgraded:
                out["upgraded"] = True
            return out
    from .providers import llm_draft_scenes
    draft = (llm_fn or llm_draft_scenes)(topic, language, version_type)
    if not draft.get("ok"):
        return {"decision": "llm_unavailable", "source": "llm_draft",
                "reason": draft.get("reason") or "LLM unavailable"}
    scenes, problems = validate_topic_scenes(draft.get("scenes"))
    if problems:
        log_agent(db, "SafetyValidationAgent", "topic_draft_rejected", details={"problems": problems})
        db.commit()
        return {"decision": "blocked", "source": "llm_draft",
                "reason": "AI draft failed safety/structure validation: " + "; ".join(problems)}
    disclaimer = TOPIC_DISCLAIMERS.get(language, TOPIC_DISCLAIMERS["en"])
    for s in scenes:
        if any(k in s["title"].lower() for k in _SAFETY_TITLES):
            s["safety_callout"] = (disclaimer + " " + s["safety_callout"]).strip()
            break
    scenes[-1]["narration"] = (scenes[-1]["narration"].rstrip() + " " + disclaimer).strip()
    stub = _get_or_create_topic_stub(db, topic, user_id)
    result = _persist_generation(
        db, user_id, stub, None, language, version_type, scenes,
        provider_prefix=f"llm-draft:{draft.get('model') or 'llm'}; ",
        script_reason_prefix="LLM-drafted general topic lesson")
    result.update({"source": "llm_draft", "topic": topic})
    return result


def create_generation_job(db, user_id, equipment_id, experiment_id, language, version_type="standard") -> VideoGenerationJob:
    job = VideoGenerationJob(equipment_id=equipment_id, experiment_id=experiment_id,
                             language=language, version_type=version_type,
                             backend="route-a-script", created_by=user_id, status="pending")
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def invalidate_videos_for(db, equipment_id=None, experiment_id=None, reason="content version changed", actor_id=None):
    """Mark videos Outdated when their content/safety version no longer matches (docs/03 5.3)."""
    count = 0
    q = db.query(Video).filter(Video.status == "active")
    if equipment_id:
        q = q.filter(Video.equipment_id == equipment_id)
    if experiment_id:
        q = q.filter(Video.experiment_id == experiment_id)
    for v in q.all():
        if v.status != "outdated":
            v.status = "outdated"
            v.flag_reason = reason
            v.history.append(VideoStatusHistory(from_status="active", to_status="outdated",
                                                reason=reason, actor_id=actor_id))
            count += 1
    if count:
        db.commit()
    return count


def record_content_version(db, entity_type, entity, actor_id, snapshot):
    if entity_type == "equipment":
        h = equipment_safety_hash(entity)
    else:
        h = experiment_safety_hash(entity)
    db.add(ContentVersion(entity_type=entity_type, entity_id=entity.id, version=entity.current_version,
                          safety_hash=h, snapshot=snapshot, created_by=actor_id))
    return h


# ---------------------------------------------------------------- notifications
def notify(db, user_ids, title, body="", link="", kind="info"):
    """Create in-app notifications (+ email mirror when mail is configured).
    Accepts user UUIDs or User objects; skips falsy ids. Email failures never
    break the originating operation."""
    rows = []
    recipients = []
    for uid in user_ids or []:
        if uid is None:
            continue
        uid = getattr(uid, "id", uid)
        rows.append(Notification(user_id=uid, title=title, body=body, link=link, kind=kind))
        db.add(rows[-1])
        recipients.append(uid)
    try:
        from . import mail as mailer
        if recipients and mailer.mail_configured():
            frontend = os.environ.get("FRONTEND_URL", "http://localhost:3000")
            for uid in recipients:
                u = uid if isinstance(uid, User) else db.query(User).filter(User.id == uid).first()
                if u and u.email and u.is_active:
                    text = body or title
                    if link:
                        text += f"\n\nOpen: {frontend}{link}"
                    mailer.send_mail(u.email, f"[LabGuide AI] {title}", text)
    except Exception:
        pass  # in-app notification is already recorded; email is best-effort
    return rows


def notify_admins(db, title, body="", link="", kind="system"):
    targets = [u for u in db.query(User).all()
               if {r.name for r in u.roles} & {"platform_admin", "content_admin"}]
    return notify(db, [u.id for u in targets], title, body, link, kind)


# ---------------------------------------------------------------- practice questions
def build_questions(eq: Equipment, exp: Experiment | None = None) -> list:
    """Deterministic practice questions generated ONLY from approved DB fields."""
    safety = safety_block(eq)
    qs = []
    src = {"equipment_code": eq.code, "equipment_version": eq.current_version,
           "experiment_code": exp.code if exp else None,
           "experiment_version": exp.current_version if exp else None}
    ppe_opts = list(safety["ppe"]) + ["No PPE is needed", "Only regular clothes"]
    qs.append({"id": "ppe", "question": f"What PPE is required for the {eq.name_en}?",
               "options": list(dict.fromkeys(ppe_opts)),
               "answer": ", ".join(safety["ppe"]) if safety["ppe"] else None,
               "explanation": ("PPE is not recorded in the approved database yet — ask your instructor/lab technician."
                               if not safety["ppe"] else "This is the PPE list from the approved safety record."),
               "source": src})
    qs.append({"id": "purpose", "question": f"What is the {eq.name_en} used for?",
               "options": [eq.description, f"Only for measuring temperature in the {eq.category} lab",
                           "It is decorative equipment with no lab function"],
               "answer": eq.description,
               "explanation": "Purpose taken from the approved equipment record.", "source": src})
    if eq.safety_level == "high":
        qs.append({"id": "high-risk", "question": f"The {eq.name_en} is HIGH risk. What must happen before operating it?",
                   "options": [HIGH_RISK_WARNING, "A student may operate it alone if experienced",
                               "Only the warning light needs checking"],
                   "answer": HIGH_RISK_WARNING, "explanation": "High-risk supervision rule from the approved record.",
                   "source": src})
    if eq.working_principle:
        qs.append({"id": "principle", "question": f"Which statement best describes the working principle of the {eq.name_en}?",
                   "options": [eq.working_principle[:400],
                               "It works by magnetic levitation with no moving parts",
                               "Its parts are unrelated to its function"],
                   "answer": eq.working_principle[:400],
                   "explanation": "Working principle from the approved record.", "source": src})
    if exp is not None:
        qs.append({"id": "objective", "question": f"What is the objective of '{exp.name}'?",
                   "options": [exp.objective, "To skip the safety checks",
                               "To use equipment not listed in the experiment"],
                   "answer": exp.objective, "explanation": "Objective from the approved experiment record.",
                   "source": src})
        if exp.expected_results:
            qs.append({"id": "expected", "question": "What result is expected in this experiment?",
                       "options": [exp.expected_results, "No observable change is ever expected",
                                   "The equipment should be opened while running"],
                       "answer": exp.expected_results,
                       "explanation": "Expected results from the approved record.", "source": src})
        why_steps = [s for s in (exp.steps or []) if s.why]
        if why_steps:
            s = why_steps[-1]
            qs.append({"id": "why-step", "question": f"Why do we do this step: '{s.title}'?",
                       "options": [s.why, "To finish faster by skipping checks",
                                   "Because the manual says so with no reason"],
                       "answer": s.why,
                       "explanation": f"Step {s.sort_order} rationale from the approved procedure.",
                       "source": src})
    return qs


# ---------------------------------------------------------------- knowledge indexing + hybrid search
_TOKEN_RE = re.compile(r"[a-z0-9\u0600-\u06FF]+")


def extract_pdf_text(raw: bytes) -> str:
    """Extract text from an uploaded PDF (pypdf, requirements.txt).
    Raises ValueError with an honest reason on failure/empty extraction
    (e.g. scanned-image PDFs need OCR, which is not silently faked)."""
    try:
        from pypdf import PdfReader
    except Exception:
        raise ValueError("PDF support not installed (pip install pypdf)")
    import io
    try:
        reader = PdfReader(io.BytesIO(raw))
        pages = [(p.extract_text() or "") for p in reader.pages]
    except Exception as e:
        raise ValueError(f"could not parse PDF: {type(e).__name__}")
    text = "\n".join(pages).strip()
    if not text:
        raise ValueError("no extractable text in PDF (scanned-image PDFs need OCR, not supported here)")
    return text


def _tokens(text: str):
    return [t for t in _TOKEN_RE.findall((text or "").lower()) if len(t) > 1]


def _chunk_text(title, body, limit=1200):
    text = f"{title}. {body or ''}".strip()
    return text[:limit]


def index_equipment(db, eq: Equipment):
    db.query(KnowledgeChunk).filter(KnowledgeChunk.source_type == "equipment",
                                    KnowledgeChunk.source_id == eq.id).delete(synchronize_session=False)
    safety = safety_block(eq)
    texts = [
        (f"{eq.code} {eq.name_en} {eq.name_ur or ''} {eq.category}",
         f"{eq.description} Working principle: {eq.working_principle} "
         f"Safety level {eq.safety_level}. PPE: {', '.join(safety['ppe'])}. Hazards: {safety['hazards']}"),
    ]
    for c in eq.components:
        texts.append((f"{eq.code} part: {c.name}", f"{c.function} Why it matters: {c.why_it_matters}"))
    for title, body in texts:
        db.add(KnowledgeChunk(source_type="equipment", source_id=eq.id, source_code=eq.code,
                              content_version=eq.current_version, language="en",
                              text=_chunk_text(title, body)))
    db.commit()


def index_experiment(db, exp: Experiment):
    db.query(KnowledgeChunk).filter(KnowledgeChunk.source_type == "experiment",
                                    KnowledgeChunk.source_id == exp.id).delete(synchronize_session=False)
    steps_text = " ".join(f"Step {s.sort_order} {s.title}: {s.detail} Why: {s.why} Safety: {s.safety_note}"
                          for s in (exp.steps or []))
    db.add(KnowledgeChunk(
        source_type="experiment", source_id=exp.id, source_code=exp.code,
        content_version=exp.current_version, language="en",
        text=_chunk_text(f"{exp.code} {exp.name}",
                         f"Objective: {exp.objective} Materials: {exp.materials} Procedure: {steps_text} "
                         f"Expected results: {exp.expected_results} Calculations: {exp.calculations} "
                         f"Formulas: {exp.formulas} Safety: {exp.safety_notes} Common mistakes: {exp.common_mistakes}")))
    db.commit()


def index_document(db, source: KnowledgeSource, text: str, language="en"):
    """Chunk an approved uploaded document (paragraphs -> chunks) for retrieval."""
    db.query(KnowledgeChunk).filter(KnowledgeChunk.source_type == "document",
                                    KnowledgeChunk.source_id == source.id).delete(synchronize_session=False)
    paras = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()] or [text or ""]
    n = 0
    for p in paras:
        for i in range(0, len(p), 1000):
            db.add(KnowledgeChunk(source_type="document", source_id=source.id,
                                  source_code=source.title or source.filename,
                                  content_version=1, language=language,
                                  text=_chunk_text(source.title or source.filename, p[i:i + 1000])))
            n += 1
    db.commit()
    return n


def index_all_published(db):
    if db.query(KnowledgeChunk).count():
        return 0
    n = 0
    for eq in db.query(Equipment).filter(Equipment.status == "published").all():
        index_equipment(db, eq); n += 1
    for exp in db.query(Experiment).filter(Experiment.status == "published").all():
        index_experiment(db, exp); n += 1
    return n


def search_knowledge(db, query: str, limit: int = 8) -> list:
    """Hybrid retrieval over approved chunks: TF-IDF keyword cosine + name/code boosts,
    fused with Reciprocal Rank Fusion. (Production Postgres deployment swaps the
    second branch for pgvector dense search - see migrations/001_pgvector.sql;
    the fusion contract and citations stay identical.)"""
    q_tokens = _tokens(query)
    if not q_tokens:
        return []
    chunks = db.query(KnowledgeChunk).all()
    if not chunks:
        return []
    # IDF over the chunk corpus
    df = Counter()
    tokenized = []
    for ch in chunks:
        toks = _tokens(ch.text + " " + (ch.source_code or ""))
        tokenized.append(toks)
        for t in set(toks):
            df[t] += 1
    n = len(chunks)
    def idf(t):
        return math.log(1 + n / (1 + df.get(t, 0)))
    q_vec = Counter({t: idf(t) for t in set(q_tokens)})
    q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0
    ql = (query or "").lower()
    keyword_ranked = []
    for ch, toks in zip(chunks, tokenized):
        tf = Counter(toks)
        score = sum(q_vec[t] * (1 + math.log1p(tf.get(t, 0))) * idf(t) for t in q_vec if tf.get(t))
        norm = math.sqrt(sum((1 + math.log1p(c)) ** 2 * idf(t) ** 2 for t, c in tf.items())) or 1.0
        cos = score / (q_norm * norm) if score else 0.0
        boost = 0.0
        if ch.source_code and ch.source_code.lower() in ql:
            boost = 0.5
        keyword_ranked.append((cos + boost, ch))
    keyword_ranked.sort(key=lambda x: -x[0])
    # Dense-ish branch: character-3-gram cosine (dev stand-in for embeddings;
    # clearly labelled so nobody mistakes it for pgvector semantic search).
    def grams(s):
        s = (s or "").lower()
        return Counter(s[i:i + 3] for i in range(len(s) - 2))
    qg = grams(query)
    qg_norm = math.sqrt(sum(v * v for v in qg.values())) or 1.0
    dense_ranked = []
    for ch in chunks:
        cg = grams(ch.text)
        dot = sum(qg[g] * cg.get(g, 0) for g in qg)
        cnorm = math.sqrt(sum(v * v for v in cg.values())) or 1.0
        dense_ranked.append((dot / (qg_norm * cnorm), ch))
    dense_ranked.sort(key=lambda x: -x[0])
    rrf = {}
    for rank, branch in enumerate((keyword_ranked, dense_ranked), start=1):
        for i, (_, ch) in enumerate(branch):
            if i >= 30:
                break
            rrf[ch.id] = rrf.get(ch.id, 0) + 1.0 / (60 + i + 1)
    by_id = {ch.id: ch for ch in chunks}
    by_id_score = {ch.id: s for s, ch in keyword_ranked}
    out = []
    for cid, fused in sorted(rrf.items(), key=lambda kv: -kv[1])[:limit]:
        ch = by_id[cid]
        out.append({"chunk_id": str(ch.id), "source_type": ch.source_type,
                    "source_code": ch.source_code, "content_version": ch.content_version,
                    "language": ch.language, "text": ch.text[:600],
                    "keyword_score": round(by_id_score.get(cid, 0.0), 4),
                    "fusion_score": round(fused, 4),
                    "retrieval": "hybrid-tfidf+charngram-rrf (dev); pgvector in Postgres deployment"})
    return out
