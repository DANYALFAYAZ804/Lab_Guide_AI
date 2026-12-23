"""Deterministic service layer (docs/02, docs/03, docs/04).

These functions are deliberately NOT LLM prompts: entity resolution, safety rendering,
video-library decision and version invalidation must be auditable code. An LLM provider
can be plugged into ExplanationAgent later behind the same interfaces; until an API key
and the verification gate (docs/03 5.5) exist, the provider is 'rule-based-local' and
responses say so honestly instead of faking AI output.
"""
import re
import uuid

from sqlalchemy import or_

from .models import (
    HIGH_RISK_WARNING, AgentExecutionLog, ContentVersion, Equipment, Experiment,
    ExperimentEquipment, Video, VideoGenerationJob, VideoScript, VideoStatusHistory,
    VideoSubtitle, equipment_safety_hash, experiment_safety_hash,
)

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
    return {
        "id": str(v.id), "equipment_code": v.equipment.code if v.equipment else None,
        "experiment_code": v.experiment.code if v.experiment else None,
        "language": v.language, "version_type": v.version_type, "kind": v.kind,
        "status": v.status, "content_versions_used": v.content_versions_used or {},
        "duration_seconds": v.duration_seconds, "provider": v.provider,
        "times_served": v.times_served, "flag_reason": v.flag_reason or "",
        "subtitle_languages": [s.language for s in v.subtitles],
        "has_script": v.script_id is not None,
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
            hits = sum(1 for t in tokens if t in hay)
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


def create_script_video(db, user_id, equipment_id, experiment_id, language, version_type="standard") -> dict:
    """Generate (Route-A). Re-checks the library first - the only generation gate."""
    existing = _active_exact(db, equipment_id, experiment_id, language, version_type)
    if existing:
        existing.times_served = (existing.times_served or 0) + 1
        db.commit()
        return {"decision": "serve", "video": video_out(existing), "duplicate_prevented": True}
    eq = db.query(Equipment).filter(Equipment.id == equipment_id).first()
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
    job = VideoGenerationJob(equipment_id=equipment_id, experiment_id=experiment_id,
                             language=language, version_type=version_type,
                             backend="route-a-script", created_by=user_id)
    db.add(job)
    db.flush()
    if not verdict["ok"]:
        job.status = "failed"
        job.error = "; ".join(verdict["problems"])
        db.commit()
        return {"decision": "script_fallback", "reason": "safety_validation_failed",
                "problems": verdict["problems"], "job_id": str(job.id)}
    script = VideoScript(equipment_id=equipment_id, experiment_id=experiment_id,
                         language=language, version_type=version_type, scenes=scenes)
    db.add(script)
    db.flush()
    combined_hash = equipment_safety_hash(eq) + "|" + (experiment_safety_hash(exp) if exp else "")
    video = Video(equipment_id=equipment_id, experiment_id=experiment_id, language=language,
                  version_type=version_type, kind="script_only", status="active",
                  content_versions_used={"equipment": eq.current_version,
                                         "experiment": exp.current_version if exp else None},
                  safety_hash_used=combined_hash, script_id=script.id,
                  duration_seconds=300, provider="internal-script-v1")
    db.add(video)
    db.flush()
    db.add(VideoSubtitle(video_id=video.id, language=language, vtt_content=_vtt_from_scenes(scenes, language)))
    video.history.append(VideoStatusHistory(from_status="", to_status="active",
                                            reason="created by Route-A script generation (renderer: script fallback in dev; see docs/03 5.5)"))
    job.video_id = video.id
    job.status = "completed"
    log_agent(db, "VideoGenerationAgent", "script_created", details={"video_id": str(video.id)})
    db.commit()
    db.refresh(video)
    return {"decision": "created", "video": video_out(video), "job_id": str(job.id), "scenes": scenes}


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
