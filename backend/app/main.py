"""LabGuide AI API - FastAPI modular monolith (docs/05 Part 16).

Assistant responses are produced by the deterministic service layer in services.py
(state machine + grounded templates). The response payload always states the provider,
so nothing pretends to be LLM-generated when no external model is configured.
"""
import uuid
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from .auth import create_token, current_user, hash_password, require_roles, verify_password
from .db import Base, engine, get_db
from .models import (
    AuditRecord, ConversationMessage, ConversationSession, Department, Equipment,
    Experiment, FeedbackFlag, Laboratory, LearningHistory, Role, SavedResource,
    User, Video, VideoStatusHistory, equipment_safety_hash, experiment_safety_hash,
)
from .seed import seed
from .services import (
    CONFIRM_TECH, GENERAL_LABEL, build_explanation, contains_any, create_script_video,
    decide_video, detect_language, equipment_for_experiment, equipment_out, experiment_out,
    invalidate_videos_for, linked_experiments, log_agent, record_content_version,
    resolve_equipment, safety_block, video_out, INJURY_WORDS, UNSAFE_WORDS,
)

app = FastAPI(title="LabGuide AI API", version="0.2.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.on_event("startup")
def on_startup():
    Base.metadata.create_all(bind=engine)
    from .db import SessionLocal
    db = SessionLocal()
    try:
        seed(db)
    finally:
        db.close()


# ---------------------------------------------------------------- schemas
class RegisterIn(BaseModel):
    email: str
    full_name: str = ""
    password: str = Field(min_length=8)
    preferred_language: str = "en"


class LoginIn(BaseModel):
    email: str
    password: str


class MessageIn(BaseModel):
    text: str = ""
    action: str | None = None  # confirm_video | learn_equipment | learn_experiment | info_only
    equipment_code: str | None = None
    experiment_code: str | None = None
    language: str | None = None
    version_type: str = "standard"


class DecideIn(BaseModel):
    equipment_code: str
    experiment_code: str | None = None
    language: str = "en"
    version_type: str = "standard"


class FlagIn(BaseModel):
    target_type: str
    target_id: str
    reason: str = ""


class SaveIn(BaseModel):
    target_type: str
    target_code: str


class AdminEquipmentPatch(BaseModel):
    name_en: str | None = None
    description: str | None = None
    working_principle: str | None = None
    specifications: dict | None = None
    safety_level: str | None = None
    hazards: str | None = None
    emergency_notes: str | None = None
    ppe: list[str] | None = None
    safety_changed: bool = False
    reason: str = ""


def user_out(u: User):
    return {"id": str(u.id), "email": u.email, "full_name": u.full_name,
            "roles": [r.name for r in u.roles], "preferred_language": u.preferred_language,
            "department_id": str(u.department_id) if u.department_id else None,
            "laboratory_id": str(u.laboratory_id) if u.laboratory_id else None}


def lab_out(lab: Laboratory, db):
    return {"id": str(lab.id), "name": lab.name, "code": lab.code, "room": lab.room,
            "department_id": str(lab.department_id),
            "equipment_count": db.query(func.count(Equipment.id)).filter(
                Equipment.laboratory_id == lab.id, Equipment.status == "published").scalar(),
            "experiment_count": db.query(func.count(Experiment.id)).filter(
                Experiment.laboratory_id == lab.id, Experiment.status == "published").scalar()}


def by_code(db, model, code):
    obj = db.query(model).filter(model.code == code).first()
    if not obj:
        raise HTTPException(404, f"{model.__tablename__} {code} not found")
    return obj


def record_history(db, user_id, target_type, target_id):
    db.add(LearningHistory(user_id=user_id, target_type=target_type, target_id=target_id))


# ---------------------------------------------------------------- health/auth
@app.get("/")
def root():
    """Friendly service index so visiting the API port doesn't look like an error.

    The website itself is served by the frontend on port 3000; this API only
    exposes JSON under /api/* (plus interactive docs at /docs).
    """
    return {"service": "LabGuide AI API", "status": "ok",
            "message": "This is the backend API only. Open the website on port 3000.",
            "health": "/api/health", "docs": "/docs"}


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "labguide-api",
            "llm_provider": "rule-based-local (no external model configured)",
            "video_backend": "route-a-script (ffmpeg renderer not enabled in this environment)"}


@app.post("/api/auth/register")
def register(body: RegisterIn, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == body.email.lower()).first():
        raise HTTPException(409, "An account with this email already exists")
    role = db.query(Role).filter(Role.name == "student").first()
    user = User(email=body.email.lower(), full_name=body.full_name,
                password_hash=hash_password(body.password), preferred_language=body.preferred_language)
    user.roles = [role] if role else []
    db.add(user); db.commit(); db.refresh(user)
    return {"access_token": create_token(user), "user": user_out(user)}


@app.post("/api/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == body.email.lower()).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")
    return {"access_token": create_token(user), "user": user_out(user)}


@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return user_out(user)


# ---------------------------------------------------------------- catalogue
@app.get("/api/departments")
def departments(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return [{"id": str(d.id), "name": d.name, "code": d.code} for d in db.query(Department).all()]


@app.get("/api/laboratories")
def laboratories(db: Session = Depends(get_db), _: User = Depends(current_user)):
    return [lab_out(l, db) for l in db.query(Laboratory).all()]


@app.get("/api/equipment")
def list_equipment(q: str = "", category: str = "", laboratory_code: str = "",
                   db: Session = Depends(get_db), user: User = Depends(current_user)):
    items = resolve_equipment(db, q) if q else db.query(Equipment).filter(Equipment.status == "published").all()
    if category:
        items = [e for e in items if e.category == category]
    if laboratory_code:
        lab = db.query(Laboratory).filter(Laboratory.code == laboratory_code).first()
        if lab:
            items = [e for e in items if e.laboratory_id == lab.id]
    return [equipment_out(e) for e in items]


@app.get("/api/equipment/{code}")
def get_equipment(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    eq = by_code(db, Equipment, code)
    if eq.status != "published" and "student" in [r.name for r in user.roles] and \
            not ({r.name for r in user.roles} & {"content_admin", "platform_admin", "technician", "instructor"}):
        raise HTTPException(404, "Equipment not found")
    record_history(db, user.id, "equipment", eq.id); db.commit()
    out = equipment_out(eq)
    out["safety"] = safety_block(eq)
    out["experiments"] = [{"code": e.code, "name": e.name, "version": e.current_version}
                          for e in linked_experiments(db, eq.id)]
    return out


@app.get("/api/experiments")
def list_experiments(q: str = "", laboratory_code: str = "",
                     db: Session = Depends(get_db), user: User = Depends(current_user)):
    items = db.query(Experiment).filter(Experiment.status == "published").all()
    if q:
        ql = q.lower()
        items = [e for e in items if ql in e.name.lower() or ql in e.code.lower()]
    if laboratory_code:
        lab = db.query(Laboratory).filter(Laboratory.code == laboratory_code).first()
        if lab:
            items = [e for e in items if e.laboratory_id == lab.id]
    return [experiment_out(e) for e in items]


@app.get("/api/experiments/{code}")
def get_experiment(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    exp = by_code(db, Experiment, code)
    record_history(db, user.id, "experiment", exp.id); db.commit()
    out = experiment_out(exp)
    eqs = equipment_for_experiment(db, exp.id)
    out["safety_blocks"] = [safety_block(e) | {"equipment_code": e.code} for e in eqs]
    out["explanation"] = build_explanation(eqs[0], exp) if eqs else None
    return out


# ---------------------------------------------------------------- assistant
INTENT_OPTIONS = [
    {"key": "browse_equipment", "label_en": "Browse laboratory equipment", "label_roman": "Equipment dekhen"},
    {"key": "choose_experiment", "label_en": "Choose an experiment", "label_roman": "Experiment chunein"},
    {"key": "learn_equipment", "label_en": "Learn about specific equipment", "label_roman": "Kisi equipment ke bare mein seekhein"},
    {"key": "ask_experiment", "label_en": "Ask about a particular experiment", "label_roman": "Kisi experiment ke bare mein poochein"},
    {"key": "general_question", "label_en": "Ask a general laboratory question", "label_roman": "Aam lab sawal poochein"},
]


def assistant_reply(text, payload, language):
    return {"role": "assistant", "content": text, "language": language, "payload": payload}


def handle_message(db, user, session: ConversationSession, body: MessageIn):
    text = (body.text or "").strip()
    lang = body.language or detect_language(text) or user.preferred_language or "en"
    state = session.state or {}

    # Safety interrupts pre-empt everything (docs/02 12.2) - TC-11
    if contains_any(text, INJURY_WORDS):
        msg = ("STOP. If you or someone else is injured, stop the experiment immediately, "
               "make the area safe if you can do so without risk, and notify your instructor or "
               "lab technician right away. Get first aid/medical help from lab staff. "
               "Do not continue the procedure until staff say it is safe.")
        log_agent(db, "SafetyValidationAgent", "injury_interrupt")
        return assistant_reply(msg, {"type": "safety_interrupt"}, lang), {"stage": "safety_interrupt", "language": lang}

    if contains_any(text, UNSAFE_WORDS):
        eqs = resolve_equipment(db, text)
        guidance = ""
        if eqs:
            sb = safety_block(eqs[0])
            guidance = (f" Approved safety for {eqs[0].name_en}: PPE = {', '.join(sb['ppe']) or 'not recorded in the database — ask staff'}; "
                        f"hazards: {sb['hazards']}. " + (sb["warning"] or ""))
        msg = ("I can't help with skipping safety steps, bypassing interlocks, or unsafe shortcuts — "
               "those can seriously injure you and damage equipment." + guidance +
               f" Please follow the approved procedure and supervision rules. {CONFIRM_TECH}")
        log_agent(db, "SafetyValidationAgent", "unsafe_request_blocked")
        return assistant_reply(msg, {"type": "safety_refusal"}, lang), {"stage": "safety_refusal", "language": lang}

    # Explicit chip actions -------------------------------------------------
    if body.action == "browse_equipment":
        items = db.query(Equipment).filter(Equipment.status == "published").all()
        return assistant_reply("Here is the published equipment in the approved catalogue. Pick one to learn about it:",
                               {"type": "equipment_list", "equipment": [equipment_out(e) for e in items]},
                               lang), {"stage": "await_equipment", "language": lang}
    if body.action == "choose_experiment":
        items = db.query(Experiment).filter(Experiment.status == "published").all()
        return assistant_reply("Pick an experiment:",
                               {"type": "experiment_list", "experiments": [experiment_out(e) for e in items]},
                               lang), {"stage": "await_experiment", "language": lang}
    if body.action == "learn_equipment" and body.equipment_code:
        eq = by_code(db, Equipment, body.equipment_code)
        return equipment_flow(db, session, eq, lang, want_video=False)
    if body.action == "ask_experiment" and body.experiment_code:
        exp = by_code(db, Experiment, body.experiment_code)
        eqs = equipment_for_experiment(db, exp.id)
        if not eqs:
            return assistant_reply("This experiment has no published equipment linked yet.",
                                   {"type": "error"}, lang), state
        payload = build_explanation(eqs[0], exp)
        return assistant_reply(_explain_text(eqs[0], exp, lang), payload | {"stage": "explained"},
                               lang), {"stage": "explained", "equipment_code": eqs[0].code,
                                       "experiment_code": exp.code, "language": lang}
    if body.action == "confirm_video":
        eq = by_code(db, Equipment, body.equipment_code)
        exp = by_code(db, Experiment, body.experiment_code) if body.experiment_code else None
        result = decide_video(db, eq.id, exp.id if exp else None, lang, body.version_type)
        if result["decision"] == "serve":
            v = result["video"]
            msg = (f"Good news — an approved lesson already exists in the Video Library "
                   f"({v['language']}, {v['version_type']}), so nothing new was generated. "
                   f"In short: safety first ({', '.join(safety_block(eq)['ppe'])}), then parts, "
                   f"principle and procedure. Open it below.")
            return assistant_reply(msg, {"type": "video_decision", **result,
                                          "equipment_code": eq.code, "experiment_code": exp.code if exp else None},
                                   lang), {"stage": "video_served", "equipment_code": eq.code,
                                            "experiment_code": exp.code if exp else None, "language": lang}
        if result["decision"] == "offer_similar":
            opts = "; ".join(f"{o['language']} {o['version_type']}" for o in result["options"])
            msg = (f"There is no exact lesson in {lang} yet, but a similar approved lesson exists "
                   f"({opts}). You can watch that now, or I can prepare a new version in {lang}.")
            return assistant_reply(msg, {"type": "video_decision", **result,
                                          "equipment_code": eq.code, "experiment_code": exp.code if exp else None},
                                   lang), \
                {"stage": "offer_similar", "equipment_code": eq.code,
                 "experiment_code": exp.code if exp else None, "language": lang}
        gen = create_script_video(db, user.id, eq.id, exp.id if exp else None, lang, body.version_type)
        if gen["decision"] == "blocked_missing_safety":
            msg = ("I can't prepare a lesson video for this yet: " + gen["reason"] +
                   f" {CONFIRM_TECH}")
            return assistant_reply(msg, {"type": "video_decision", **gen, "safety": gen.get("safety")},
                                   lang), {"stage": "blocked", "equipment_code": eq.code, "language": lang}
        if gen["decision"] == "serve":
            return assistant_reply("An approved lesson already exists, so it was served without generating a duplicate.",
                                   {"type": "video_decision", **gen}, lang), {"stage": "video_served", "language": lang}
        msg = ("No existing lesson matches, so a complete lesson script + storyboard was prepared "
               "(all 8 segments, safety first, with subtitles text). Video rendering is not enabled "
               "in this environment, so this is delivered honestly as a script/storyboard record — "
               "nothing was claimed as a rendered video.")
        return assistant_reply(msg, {"type": "video_decision", **gen,
                                      "equipment_code": eq.code, "experiment_code": exp.code if exp else None},
                               lang), \
            {"stage": "script_ready", "equipment_code": eq.code,
             "experiment_code": exp.code if exp else None, "language": lang}

    # Natural language path ---------------------------------------------------
    if not text:
        return assistant_reply("Assalam-o-Alaikum! I am your LabGuide assistant. What would you like to do?",
                               {"type": "intent_options", "options": INTENT_OPTIONS}, lang), \
            {"stage": "await_intent", "language": lang}

    candidates = resolve_equipment(db, text)
    wants_video = any(w in text.lower() for w in ["video", "lesson", "watch", "dekhna", "sikhao", "teach"])
    if candidates and len(candidates) > 1 and not body.equipment_code:
        # Never silently assume (docs/01 5.5)
        return assistant_reply("I found a few possibilities — which one did you mean?",
                               {"type": "clarify_equipment",
                                "options": [equipment_out(e) for e in candidates[:5]]},
                               lang), {"stage": "clarify", "language": lang}
    if candidates:
        eq = candidates[0]
        return equipment_flow(db, session, eq, lang, want_video=wants_video)
    if body.equipment_code:
        eq = by_code(db, Equipment, body.equipment_code)
        return equipment_flow(db, session, eq, lang, want_video=wants_video)

    # No DB entity - general knowledge path, labelled (docs/02 Part 9)
    near = db.query(Equipment).filter(Equipment.status == "published").limit(3).all()
    msg = (f"I couldn't find that item in the approved lab database, so I won't invent details about it. "
           f"{GENERAL_LABEL} In general, {text} — for lab-specific procedures, specifications and safety, "
           f"please check the approved record or ask your instructor/technician. "
           f"Closest approved equipment you can open: " +
           ", ".join(e.name_en for e in near) + ".")
    return assistant_reply(msg, {"type": "general", "label": GENERAL_LABEL,
                                 "suggestions": [equipment_out(e) for e in near]},
                           lang), {"stage": "general", "language": lang}


def equipment_flow(db, session, eq: Equipment, lang, want_video=False):
    exps = linked_experiments(db, eq.id)
    payload = build_explanation(eq, None)
    payload["linked_experiments"] = [{"code": e.code, "name": e.name} for e in exps]
    payload["stage_prompt"] = "pick_experiment" if exps else "info_only"
    if want_video and exps:
        payload["type"] = "confirm_video_selection"
        msg = _explain_text(eq, None, lang) + \
            " You asked for a lesson video. Which experiment should it cover? Pick one (or several, one at a time) and confirm — I'll check the Video Library before anything is generated."
    elif want_video:
        payload["type"] = "confirm_video_selection"
        msg = _explain_text(eq, None, lang) + \
            " You asked for a lesson. Confirm and I'll check the Video Library for an equipment lesson."
    else:
        msg = _explain_text(eq, None, lang) + \
            (f" Linked experiments: {', '.join(e.name for e in exps)}. Ask me for a video lesson when ready." if exps else "")
    return assistant_reply(msg, payload, lang), {"stage": "equipment_explained", "equipment_code": eq.code, "language": lang}


def _explain_text(eq, exp, lang):
    sb = safety_block(eq)
    head = f"Safety first for {eq.name_en} (level: {eq.safety_level}). PPE: {', '.join(sb['ppe']) or 'not recorded in the approved database — ask your instructor/technician'}. "
    if sb["warning"]:
        head += sb["warning"] + " "
    head += f"Hazards: {sb['hazards'] or 'not recorded yet'}. "
    body = f"Purpose: {eq.description} Working principle: {eq.working_principle}" if eq.working_principle else f"Purpose: {eq.description}"
    if exp:
        body += f" For {exp.name}: {exp.objective}"
    return head + body


@app.post("/api/conversations")
def create_conversation(user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = ConversationSession(user_id=user.id, state={"stage": "await_intent"})
    db.add(s); db.commit(); db.refresh(s)
    return {"id": str(s.id), "state": s.state}


@app.get("/api/conversations/{cid}/messages")
def get_messages(cid: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    s = db.query(ConversationSession).filter(ConversationSession.id == cid, ConversationSession.user_id == user.id).first()
    if not s:
        raise HTTPException(404, "Conversation not found")
    return [{"id": str(m.id), "role": m.role, "content": m.content, "language": m.language,
             "payload": m.payload or {}} for m in s.messages]


@app.post("/api/conversations/{cid}/messages")
def post_message(cid: str, body: MessageIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    s = db.query(ConversationSession).filter(ConversationSession.id == cid, ConversationSession.user_id == user.id).first()
    if not s:
        raise HTTPException(404, "Conversation not found")
    if body.text:
        s.messages.append(ConversationMessage(role="student", content=body.text,
                                              language=detect_language(body.text)))
    reply, new_state = handle_message(db, user, s, body)
    s.state = new_state
    assistant_msg = ConversationMessage(role="assistant", content=reply["content"],
                                        language=reply["language"], payload=reply["payload"])
    s.messages.append(assistant_msg)
    db.commit()
    return {"message": reply, "state": new_state, "provider": "rule-based-local"}


# ---------------------------------------------------------------- video library
@app.get("/api/videos")
def list_videos(status: str = "", language: str = "", db: Session = Depends(get_db),
                user: User = Depends(current_user)):
    q = db.query(Video)
    if status:
        q = q.filter(Video.status == status)
    if language:
        q = q.filter(Video.language == language)
    return [video_out(v) for v in q.order_by(Video.created_at.desc()).all()]


@app.post("/api/videos/decide")
def video_decide(body: DecideIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    eq = by_code(db, Equipment, body.equipment_code)
    exp = by_code(db, Experiment, body.experiment_code) if body.experiment_code else None
    return decide_video(db, eq.id, exp.id if exp else None, body.language, body.version_type)


@app.post("/api/videos/generate")
def video_generate(body: DecideIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    eq = by_code(db, Equipment, body.equipment_code)
    exp = by_code(db, Experiment, body.experiment_code) if body.experiment_code else None
    result = create_script_video(db, user.id, eq.id, exp.id if exp else None, body.language, body.version_type)
    if result["decision"] == "blocked_missing_safety":
        raise HTTPException(422, result["reason"])
    return result


@app.get("/api/videos/{vid}")
def get_video(vid: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    v = db.query(Video).filter(Video.id == vid).first()
    if not v:
        raise HTTPException(404, "Video not found")
    out = video_out(v)
    out["scenes"] = v.script.scenes if v.script else []
    out["subtitles"] = [{"language": s.language, "vtt": s.vtt_content} for s in v.subtitles]
    out["explanation"] = build_explanation(v.equipment, v.experiment) if v.equipment else None
    return out


@app.post("/api/videos/{vid}/access")
def access_video(vid: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    v = db.query(Video).filter(Video.id == vid).first()
    if not v or v.status != "active":
        raise HTTPException(404, "No active lesson with this id")
    v.times_served = (v.times_served or 0) + 1
    record_history(db, user.id, "video", v.id)
    db.commit()
    return video_out(v)


@app.post("/api/feedback")
def flag(body: FlagIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    try:
        tid = uuid.UUID(body.target_id)
    except Exception:
        raise HTTPException(422, "target_id must be a UUID")
    f = FeedbackFlag(reporter_id=user.id, target_type=body.target_type, target_id=tid, reason=body.reason)
    db.add(f)
    if body.target_type == "video":
        v = db.query(Video).filter(Video.id == tid).first()
        if v and v.status == "active":
            v.status = "flagged"; v.flag_reason = body.reason or "flagged by user"
            v.history.append(VideoStatusHistory(from_status="active", to_status="flagged",
                                                reason=body.reason, actor_id=user.id))
    db.commit()
    return {"id": str(f.id), "status": f.status}


# ---------------------------------------------------------------- saved/history
@app.post("/api/saved")
def save(body: SaveIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    model = {"equipment": Equipment, "experiment": Experiment, "video": Video}.get(body.target_type)
    if not model:
        raise HTTPException(422, "target_type must be equipment|experiment|video")
    obj = by_code(db, model, body.target_code) if body.target_type != "video" else \
        db.query(Video).filter(Video.id == body.target_code).first()
    if not obj:
        raise HTTPException(404, "Target not found")
    existing = db.query(SavedResource).filter_by(user_id=user.id, target_type=body.target_type, target_id=obj.id).first()
    if not existing:
        db.add(SavedResource(user_id=user.id, target_type=body.target_type, target_id=obj.id))
        db.commit()
    return {"saved": True}


@app.get("/api/history")
def history(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.query(LearningHistory).filter(LearningHistory.user_id == user.id).order_by(
        LearningHistory.created_at.desc()).limit(50).all()
    out = []
    for h in rows:
        label = None
        if h.target_type == "equipment":
            o = db.query(Equipment).filter(Equipment.id == h.target_id).first()
            label = o.name_en if o else str(h.target_id)
        elif h.target_type == "experiment":
            o = db.query(Experiment).filter(Experiment.id == h.target_id).first()
            label = o.name if o else str(h.target_id)
        elif h.target_type == "video":
            label = "Video lesson"
        out.append({"id": str(h.id), "target_type": h.target_type, "label": label,
                    "created_at": h.created_at.isoformat() if h.created_at else None})
    return out


@app.get("/api/saved")
def saved_list(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.query(SavedResource).filter(SavedResource.user_id == user.id).all()
    out = []
    for s in rows:
        item = None
        if s.target_type == "equipment":
            o = db.query(Equipment).filter(Equipment.id == s.target_id).first()
            item = equipment_out(o) if o else None
        elif s.target_type == "experiment":
            o = db.query(Experiment).filter(Experiment.id == s.target_id).first()
            item = experiment_out(o) if o else None
        elif s.target_type == "video":
            o = db.query(Video).filter(Video.id == s.target_id).first()
            item = video_out(o) if o else None
        out.append({"id": str(s.id), "target_type": s.target_type, "item": item})
    return out


# ---------------------------------------------------------------- admin
@app.get("/api/admin/overview")
def admin_overview(db: Session = Depends(get_db),
                   _: User = Depends(require_roles("content_admin", "platform_admin", "instructor", "technician"))):
    return {
        "equipment_published": db.query(func.count(Equipment.id)).filter(Equipment.status == "published").scalar(),
        "experiments_published": db.query(func.count(Experiment.id)).filter(Experiment.status == "published").scalar(),
        "videos_active": db.query(func.count(Video.id)).filter(Video.status == "active").scalar(),
        "videos_outdated": db.query(func.count(Video.id)).filter(Video.status == "outdated").scalar(),
        "videos_flagged": db.query(func.count(Video.id)).filter(Video.status == "flagged").scalar(),
        "total_times_served": db.query(func.coalesce(func.sum(Video.times_served), 0)).scalar(),
        "open_flags": db.query(func.count(FeedbackFlag.id)).filter(FeedbackFlag.status == "open").scalar(),
        "users": db.query(func.count(User.id)).scalar(),
    }


@app.get("/api/admin/videos")
def admin_videos(status: str = "", db: Session = Depends(get_db),
                 _: User = Depends(require_roles("content_admin", "platform_admin", "technician", "instructor"))):
    q = db.query(Video)
    if status:
        q = q.filter(Video.status == status)
    return [video_out(v) for v in q.order_by(Video.created_at.desc()).all()]


@app.post("/api/admin/videos/{vid}/status")
def set_video_status(vid: str, body: dict, db: Session = Depends(get_db),
                     user: User = Depends(require_roles("content_admin", "platform_admin", "technician"))):
    v = db.query(Video).filter(Video.id == vid).first()
    if not v:
        raise HTTPException(404, "Video not found")
    new = body.get("status")
    if new not in ("active", "outdated", "flagged"):
        raise HTTPException(422, "status must be active|outdated|flagged")
    if new == "active":
        # Reactivation re-checks version/safety integrity and the duplicate key.
        eq = v.equipment
        cur = equipment_safety_hash(eq) + "|" + (experiment_safety_hash(v.experiment) if v.experiment else "")
        if v.safety_hash_used and cur != v.safety_hash_used:
            raise HTTPException(409, "Cannot reactivate: content/safety version has changed since this lesson was made. It must be regenerated.")
        dup = db.query(Video).filter(Video.equipment_id == v.equipment_id, Video.language == v.language,
                                     Video.version_type == v.version_type, Video.status == "active",
                                     Video.id != v.id)
        if v.experiment_id:
            dup = dup.filter(Video.experiment_id == v.experiment_id)
        else:
            dup = dup.filter(Video.experiment_id.is_(None))
        if dup.first():
            raise HTTPException(409, "Another Active lesson already exists for this exact key.")
    old = v.status
    v.status = new
    v.flag_reason = body.get("reason", "") or v.flag_reason
    v.history.append(VideoStatusHistory(from_status=old, to_status=new, reason=body.get("reason", ""), actor_id=user.id))
    db.add(AuditRecord(actor_id=user.id, action=f"video_status:{new}", entity_type="video", entity_id=str(v.id)))
    db.commit()
    return video_out(v)


@app.patch("/api/admin/equipment/{code}")
def patch_equipment(code: str, body: AdminEquipmentPatch, db: Session = Depends(get_db),
                    user: User = Depends(require_roles("content_admin", "platform_admin", "technician", "instructor"))):
    """Publish a new content version. Bumping version (esp. safety) invalidates videos: TC-04/05."""
    eq = by_code(db, Equipment, code)
    old_hash = equipment_safety_hash(eq)
    if body.name_en is not None:
        eq.name_en = body.name_en
    if body.description is not None:
        eq.description = body.description
    if body.working_principle is not None:
        eq.working_principle = body.working_principle
    if body.specifications is not None:
        eq.specifications = body.specifications
    if body.safety_level is not None:
        eq.safety_level = body.safety_level
    if eq.safety:
        if body.hazards is not None:
            eq.safety.hazards = body.hazards
        if body.emergency_notes is not None:
            eq.safety.emergency_notes = body.emergency_notes
    if body.ppe is not None:
        for p in list(eq.ppe):
            db.delete(p)
        db.flush()
        from .models import PpeRequirement
        for item in body.ppe:
            db.add(PpeRequirement(equipment_id=eq.id, item=item))
    db.flush()
    new_hash = equipment_safety_hash(eq)
    safety_changed = body.safety_changed or (new_hash != old_hash)
    eq.current_version += 1
    eq.updated_at = datetime.now(timezone.utc)
    record_content_version(db, "equipment", eq, user.id, {"reason": body.reason, "safety_changed": safety_changed})
    db.add(AuditRecord(actor_id=user.id, action="equipment_version_bump", entity_type="equipment",
                       entity_id=str(eq.id), details={"version": eq.current_version, "safety_changed": safety_changed}))
    db.commit()
    invalidated = 0
    if safety_changed or body.reason:
        invalidated = invalidate_videos_for(db, equipment_id=eq.id,
                                            reason=("safety content changed" if safety_changed else body.reason) or "content version changed",
                                            actor_id=user.id)
    return {**equipment_out(eq), "safety_changed": safety_changed, "videos_invalidated": invalidated}


@app.get("/api/admin/feedback")
def admin_feedback(db: Session = Depends(get_db),
                   _: User = Depends(require_roles("content_admin", "platform_admin", "instructor", "technician"))):
    rows = db.query(FeedbackFlag).order_by(FeedbackFlag.created_at.desc()).all()
    return [{"id": str(f.id), "target_type": f.target_type, "target_id": str(f.target_id),
             "reason": f.reason, "status": f.status,
             "created_at": f.created_at.isoformat() if f.created_at else None} for f in rows]
