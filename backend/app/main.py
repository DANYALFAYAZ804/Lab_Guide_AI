"""LabGuide AI API - FastAPI modular monolith (docs/05 Part 16).

Assistant responses are produced by the deterministic service layer in services.py
(state machine + grounded templates). The response payload always states the provider,
so nothing pretends to be LLM-generated when no external model is configured.
"""
import hashlib
import json
import os
import secrets
import subprocess
import time
import traceback
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware

from .auth import (
    create_playback_token, create_token, current_user, current_user_optional,
    decode_refresh_token, hash_password, issue_token_pair, require_roles,
    revoke_all_refresh_tokens, revoke_refresh_token, verify_password, verify_playback_token,
)
from .db import Base, engine, get_db
from .jobs import enqueue_generation
from .models import (
    AuditRecord, ConversationMessage, ConversationSession, Department, Equipment,
    EquipmentAlias, EquipmentComponent, Experiment, ExperimentEquipment, ExperimentStep,
    FeedbackFlag, FixSuggestion, KnowledgeSource, Laboratory, LearningHistory,
    Notification, PasswordResetToken, PpeRequirement, Role, SafetyInfo, SavedResource, SystemSetting,
    User, UserRole, VerificationResult, Video, VideoGenerationJob, VideoStatusHistory,
    WebsiteAuditFinding, WebsiteAuditSession, equipment_safety_hash, experiment_safety_hash,
)
from .providers import llm_general_answer, llm_status, providers_status
from .qa import run_audit, verify_finding
from .seed import seed
from .services import (
    CONFIRM_TECH, GENERAL_LABEL, build_explanation, build_questions, contains_any,
    create_generation_job, create_script_video, create_topic_video, decide_video, detect_language, extract_pdf_text,
    equipment_for_experiment, equipment_out, experiment_out, index_all_published,
    index_document, index_equipment, index_experiment, invalidate_videos_for,
    linked_experiments, log_agent, notify, notify_admins, record_content_version,
    resolve_equipment, safety_block, search_knowledge, video_out, INJURY_WORDS, UNSAFE_WORDS,
)

app = FastAPI(title="LabGuide AI API", version="0.2.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Simple in-memory sliding-window limiter (single-process pilot control).
    Limits: login attempts, chat messages, generation requests per client IP."""
    LIMITS = [(("/api/auth/login", "/api/auth/register", "/api/auth/forgot-password", "/api/auth/reset-password"), 20, 60),
              (("/api/conversations",), 120, 60),
              (("/api/videos/generate", "/api/videos/topic"), 30, 60)]
    def __init__(self, app):
        super().__init__(app)
        self.buckets = defaultdict(deque)

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        for prefixes, limit, window in self.LIMITS:
            if any(path.startswith(p) for p in prefixes):
                key = (request.client.host if request.client else "unknown", prefixes[0])
                now = time.time()
                dq = self.buckets[key]
                while dq and dq[0] < now - window:
                    dq.popleft()
                if len(dq) >= limit:
                    return JSONResponse({"detail": "Too many requests - please wait a moment and retry."},
                                        status_code=429)
                dq.append(now)
                break
        return await call_next(request)


app.add_middleware(RateLimitMiddleware)


def _detect_build() -> str:
    """Short git commit of the running code, for /api/health diagnostics.

    Repeated bare-500 reports traced to stale backend processes serving old
    code after a pull; this stamp lets anyone verify in one request which
    code is actually running (env LABGUIDE_BUILD overrides)."""
    env = os.environ.get("LABGUIDE_BUILD")
    if env:
        return env.strip()[:60]
    try:
        repo = Path(__file__).resolve().parents[2]
        out = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, timeout=3)
        sha = (out.stdout or "").strip()
        if out.returncode == 0 and sha:
            return sha
    except Exception:
        pass
    return "unknown"


BUILD_ID = _detect_build()


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception):
    """Last-resort guard (live-observed bare HTTP 500s on Windows): no
    unhandled error anywhere in the API may surface without a reason.
    Log the traceback and return an honest JSON detail the UI displays.
    HTTPException keeps its own status handling. Seeing the OLD bare
    'Request failed (500)' after this change means the serving process
    is stale code - fully restart the backend (see /api/health build)."""
    traceback.print_exc()
    return JSONResponse(
        {"detail": (f"Internal server error ({type(exc).__name__}: {str(exc)[:160]}). "
                    "The full error was logged on the server; please retry, and if it keeps "
                    "failing share this exact message.")},
        status_code=503)


@app.on_event("startup")
def on_startup():
    Base.metadata.create_all(bind=engine)
    from .db import SessionLocal
    db = SessionLocal()
    try:
        seed(db)
        index_all_published(db)  # no-op once chunks exist (existing DBs backfill on upgrade)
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


class TopicIn(BaseModel):
    topic: str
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
    return {"status": "ok", "service": "labguide-api", "build": BUILD_ID,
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
    return issue_token_pair(db, user)


@app.post("/api/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == body.email.lower()).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")
    return issue_token_pair(db, user)


class RefreshIn(BaseModel):
    refresh_token: str


@app.post("/api/auth/refresh")
def refresh(body: RefreshIn, db: Session = Depends(get_db)):
    """Rotate: the presented refresh token is single-use; a fresh pair is issued."""
    try:
        payload, _rec = decode_refresh_token(db, body.refresh_token)
    except Exception:
        db.rollback()
        raise HTTPException(401, "Invalid, expired or already-used refresh token")
    user = db.query(User).filter(User.id == payload.get("sub")).first()
    if not user or not user.is_active:
        raise HTTPException(401, "User not found or inactive")
    return issue_token_pair(db, user)


@app.post("/api/auth/logout")
def logout(body: RefreshIn, db: Session = Depends(get_db)):
    revoke_refresh_token(db, body.refresh_token)
    db.commit()
    return {"logged_out": True}


class ForgotIn(BaseModel):
    email: str


class ResetIn(BaseModel):
    token: str
    new_password: str


@app.post("/api/auth/forgot-password")
def forgot_password(body: ForgotIn, db: Session = Depends(get_db)):
    """Issue a single-use reset link by mail. Always returns the same generic
    message (no account enumeration); 503 only when mail itself is unconfigured."""
    from . import mail as mailer
    if not mailer.mail_configured():
        raise HTTPException(503, "Password-reset mail is not configured on this server "
                                 "(set SMTP_HOST, or MAIL_BACKEND=log for local development)")
    user = db.query(User).filter(User.email == body.email.lower()).first()
    if user and user.is_active:
        raw_token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        for old in db.query(PasswordResetToken).filter(
                PasswordResetToken.user_id == user.id, PasswordResetToken.used_at == None).all():  # noqa: E711
            old.used_at = now  # supersede any outstanding links
        db.add(PasswordResetToken(user_id=user.id,
                                  token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
                                  expires_at=now + timedelta(minutes=30)))
        db.add(AuditRecord(actor_id=user.id, action="password_reset_requested",
                           entity_type="user", entity_id=str(user.id)))
        db.commit()
        frontend = os.environ.get("FRONTEND_URL", "http://localhost:3000")
        link = f"{frontend}/reset-password?token={raw_token}"
        mailer.send_mail(user.email, "[LabGuide AI] Reset your password",
                         f"Hello {user.full_name or 'there'},\n\n"
                         f"Reset your LabGuide AI password using this link (valid 30 minutes, single use):\n{link}\n\n"
                         "If you did not request this, ignore this email - your password is unchanged.")
    return {"ok": True, "message": "If an account exists for this email, a reset link has been sent."}


@app.post("/api/auth/reset-password")
def reset_password(body: ResetIn, db: Session = Depends(get_db)):
    if len(body.new_password) < 8:
        raise HTTPException(422, "New password must be at least 8 characters")
    rec = db.query(PasswordResetToken).filter(
        PasswordResetToken.token_hash == hashlib.sha256(body.token.encode()).hexdigest()).first()
    now = datetime.now(timezone.utc)
    def _aware(dt):
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    if not rec or rec.used_at is not None or _aware(rec.expires_at) < now:
        raise HTTPException(401, "This reset link is invalid, expired, or already used")
    user = db.query(User).filter(User.id == rec.user_id).first()
    if not user:
        raise HTTPException(401, "This reset link is invalid, expired, or already used")
    user.password_hash = hash_password(body.new_password)
    rec.used_at = now
    revoke_all_refresh_tokens(db, user.id)
    db.add(AuditRecord(actor_id=user.id, action="password_reset_completed",
                       entity_type="user", entity_id=str(user.id)))
    db.commit()
    return {"ok": True, "message": "Password updated. Please log in with your new password."}


# ---------------------------------------------------------------- SSO (OIDC)
def _oidc_redirect_uri(request: Request) -> str:
    env_uri = os.environ.get("OIDC_REDIRECT_URI")
    if env_uri:
        return env_uri
    try:
        return str(request.url_for("oidc_callback"))
    except Exception:
        return str(request.base_url) + "api/auth/oidc/callback"


@app.get("/api/auth/oidc/status")
def oidc_status_ep():
    from . import oidc
    return oidc.oidc_status()


@app.get("/api/auth/oidc/login")
def oidc_login(request: Request):
    from urllib.parse import urlencode
    from . import oidc
    if not oidc.oidc_enabled():
        raise HTTPException(503, "SSO is not configured on this server "
                                 "(set OIDC_ISSUER, OIDC_CLIENT_ID, OIDC_CLIENT_SECRET)")
    try:
        disc = oidc.fetch_discovery(os.environ["OIDC_ISSUER"])
        state, nonce = oidc.create_state()
        qs = urlencode({"client_id": os.environ["OIDC_CLIENT_ID"],
                        "redirect_uri": _oidc_redirect_uri(request),
                        "response_type": "code", "scope": "openid email profile",
                        "state": state, "nonce": nonce})
        return RedirectResponse(f"{disc['authorization_endpoint']}?{qs}", status_code=302)
    except Exception as e:
        raise HTTPException(502, f"SSO IdP unreachable: {type(e).__name__}")


@app.get("/api/auth/oidc/callback")
def oidc_callback(request: Request, code: str = "", state: str = "", error: str = "",
                  db: Session = Depends(get_db)):
    from urllib.parse import quote
    from . import oidc
    frontend = os.environ.get("FRONTEND_URL")

    def fail(msg):
        if frontend:
            return RedirectResponse(f"{frontend}/login?oidc_error={quote(str(msg)[:160])}", status_code=302)
        raise HTTPException(400, str(msg)[:300])

    if error:
        return fail(f"IdP error: {error}")
    if not oidc.oidc_enabled():
        return fail("SSO is not configured on this server")
    try:
        nonce = oidc.decode_state(state)["nonce"]
        disc = oidc.fetch_discovery(os.environ["OIDC_ISSUER"])
        tokens = oidc.exchange_code(disc["token_endpoint"], code, _oidc_redirect_uri(request))
        id_token = tokens.get("id_token")
        if not id_token:
            return fail("IdP returned no id_token")
        jwks = oidc.fetch_jwks(disc["jwks_uri"])
        claims = oidc.verify_id_token(id_token, jwks, os.environ["OIDC_ISSUER"],
                                      os.environ["OIDC_CLIENT_ID"], nonce)
    except Exception as e:
        db.rollback()
        return fail(f"SSO handshake failed: {type(e).__name__}")
    user, err = oidc.upsert_sso_user(db, claims)
    if err:
        return fail(err)
    pair = issue_token_pair(db, user)
    if frontend:
        return RedirectResponse(
            f"{frontend}/login#access_token={pair['access_token']}&refresh_token={pair['refresh_token']}",
            status_code=302)
    return pair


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
        if gen.get("render", {}).get("ok"):
            msg = ("No existing lesson matches, so a complete narrated lesson video was rendered "
                   "(safety-first slides, neural narration, timed subtitles) and saved to the "
                   "Video Library. Open it below — reuse means it won't be generated again.")
        else:
            msg = ("No existing lesson matches, so a complete lesson script + storyboard was prepared "
                   "(all 8 segments, safety first, with subtitles text). MP4 rendering is unavailable "
                   f"right now ({gen.get('render', {}).get('reason') or 'not configured'}), so this is "
                   "delivered honestly as a script/storyboard record — nothing was claimed as a rendered video.")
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

    # Video requested for a topic with no DB match -> any-topic lesson flow
    # (docs/13): approved match wins inside create_topic_video; otherwise an
    # LLM-drafted, labelled general lesson is created when an LLM is configured.
    if wants_video:
        from .services import _topic_from_text
        topic = _topic_from_text(text)
        if topic:
            res = create_topic_video(db, user.id, topic, lang, body.version_type)
            dec = res.get("decision")
            if dec == "clarify":
                return assistant_reply("That topic matches a few approved items — which one did you mean?",
                                       {"type": "clarify_equipment", "options": res.get("options", [])},
                                       lang), {"stage": "clarify", "language": lang}
            if dec == "llm_unavailable":
                near = db.query(Equipment).filter(Equipment.status == "published").limit(3).all()
                msg = (f"I couldn't find '{topic}' in the approved lab database, and AI topic lessons are not "
                       f"enabled yet ({res.get('reason')}). An administrator can enable them by setting "
                       "LLM_API_KEY + LLM_MODEL with LLM_ENABLED=1 and LLM_VERIFIED=1 in backend/.env. "
                       f"Closest approved equipment: {', '.join(e.name_en for e in near)}.")
                return assistant_reply(msg, {"type": "general", "label": GENERAL_LABEL,
                                             "suggestions": [equipment_out(e) for e in near]},
                                       lang), {"stage": "general", "language": lang}
            if dec == "blocked":
                msg = (f"I couldn't prepare that lesson: {res.get('reason')} {CONFIRM_TECH}")
                return assistant_reply(msg, {"type": "video_decision", **res}, lang), \
                    {"stage": "blocked", "language": lang}
            draft_note = (" (AI-drafted general lesson — labelled unreviewed; follow your official SOP/instructor.)"
                          if res.get("source") == "llm_draft" else "")
            if dec == "serve":
                v = res.get("video") or {}
                msg = (f"A lesson for '{topic}' already exists in the Video Library "
                       f"({v.get('language')}, {v.get('version_type')}), so nothing new was generated.{draft_note} Open it below.")
                return assistant_reply(msg, {"type": "video_decision", **res, "topic": topic}, lang), \
                    {"stage": "video_served", "language": lang}
            if res.get("render", {}).get("ok"):
                msg = (f"I prepared a complete narrated lesson video on '{topic}'"
                       f"{draft_note} Safety first, then concepts and walkthrough — saved to the Video Library. Open it below.")
            else:
                msg = (f"I prepared a complete lesson script + storyboard on '{topic}'{draft_note} "
                       f"MP4 rendering is unavailable right now ({res.get('render', {}).get('reason') or 'not configured'}), "
                       "so this is delivered honestly as a script/storyboard record.")
            return assistant_reply(msg, {"type": "video_decision", **res, "topic": topic}, lang), \
                {"stage": "script_ready", "language": lang}

    # No DB entity - general knowledge path, labelled (docs/02 Part 9).
    # If a pilot-verified LLM is configured, it may answer Tier-3 concepts only;
    # the label + instructor-confirmation advice are always attached.
    llm = llm_general_answer(text, lang)
    if llm.get("ok"):
        log_agent(db, "RAGKnowledgeAgent", "tier3_llm", details={"model": llm.get("model")})
        db.commit()
        msg = (f"{GENERAL_LABEL} {llm['text']} {CONFIRM_TECH}")
        near = db.query(Equipment).filter(Equipment.status == "published").limit(3).all()
        return assistant_reply(msg, {"type": "general", "label": GENERAL_LABEL,
                                     "provider": f"llm:{llm.get('model')}",
                                     "suggestions": [equipment_out(e) for e in near]},
                               lang), {"stage": "general", "language": lang}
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


def _persist_turn(db, user, s, body: MessageIn):
    if body.text:
        s.messages.append(ConversationMessage(role="student", content=body.text,
                                              language=detect_language(body.text)))
    reply, new_state = handle_message(db, user, s, body)
    s.state = new_state
    s.messages.append(ConversationMessage(role="assistant", content=reply["content"],
                                          language=reply["language"], payload=reply["payload"]))
    db.commit()
    provider = (reply.get("payload") or {}).get("provider") or "rule-based-local"
    return {"message": reply, "state": new_state, "provider": provider}


@app.post("/api/conversations/{cid}/messages")
def post_message(cid: str, body: MessageIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    s = db.query(ConversationSession).filter(ConversationSession.id == cid, ConversationSession.user_id == user.id).first()
    if not s:
        raise HTTPException(404, "Conversation not found")
    return _persist_turn(db, user, s, body)


@app.post("/api/conversations/{cid}/messages/stream")
def post_message_stream(cid: str, body: MessageIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """SSE variant: events `token` (content chunks) then `done` (full payload).
    The reply is computed by the same grounded engine, then streamed word-by-word."""
    s = db.query(ConversationSession).filter(ConversationSession.id == cid, ConversationSession.user_id == user.id).first()
    if not s:
        raise HTTPException(404, "Conversation not found")
    result = _persist_turn(db, user, s, body)
    content = result["message"]["content"]

    def events():
        words = content.split(" ")
        for i in range(0, len(words), 4):
            chunk = " ".join(words[i:i + 4]) + (" " if i + 4 < len(words) else "")
            yield f"event: token\ndata: {json.dumps({'text': chunk})}\n\n"
        yield f"event: done\ndata: {json.dumps(result)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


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
    if get_setting(db, "lesson_generation_enabled", True) is False:
        raise HTTPException(403, "Lesson generation is currently disabled by an administrator.")
    eq = by_code(db, Equipment, body.equipment_code)
    exp = by_code(db, Experiment, body.experiment_code) if body.experiment_code else None
    try:
        result = create_script_video(db, user.id, eq.id, exp.id if exp else None, body.language, body.version_type)
    except HTTPException:
        raise
    except Exception as e:  # never surface a bare 500 for generation (live-observed twice)
        traceback.print_exc()
        raise HTTPException(503, f"Lesson generation failed internally ({type(e).__name__}: {str(e)[:160]}). "
                                 "The full error was logged on the server; please retry, and if it keeps "
                                 "failing share this exact message.")
    if result["decision"] == "blocked_missing_safety":
        raise HTTPException(422, result["reason"])
    return result


@app.post("/api/videos/topic")
def video_topic(body: TopicIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Any-topic lesson (docs/13): approved-DB match serves the official
    record; otherwise an LLM-drafted, labelled general lesson is created
    (or served if already generated). Requires a configured+verified LLM
    for new topics."""
    if get_setting(db, "lesson_generation_enabled", True) is False:
        raise HTTPException(403, "Lesson generation is currently disabled by an administrator.")
    try:
        result = create_topic_video(db, user.id, body.topic, body.language, body.version_type)
    except HTTPException:
        raise
    except Exception as e:  # never surface a bare 500 for generation (live-observed twice)
        traceback.print_exc()
        raise HTTPException(503, f"Lesson generation failed internally ({type(e).__name__}: {str(e)[:160]}). "
                                 "The full error was logged on the server; please retry, and if it keeps "
                                 "failing share this exact message.")
    if result["decision"] == "llm_unavailable":
        reason = result.get("reason") or "not configured"
        # The .env instructions are only relevant for configuration problems;
        # for provider/malformed-JSON failures they mislead (observed live).
        if any(k in reason for k in ("no LLM_API_KEY", "not set", "LLM_ENABLED", "not pilot-verified")):
            detail = ("Topic lessons need an LLM: " + reason
                      + ". Set LLM_API_KEY, LLM_MODEL, LLM_ENABLED=1, LLM_VERIFIED=1 in backend/.env (see .env.example), then retry.")
        else:
            detail = ("Topic lessons need an LLM: " + reason
                      + ". Please retry; if it keeps failing, share this exact message.")
        raise HTTPException(503, detail)
    if result["decision"] == "blocked":
        raise HTTPException(422, result.get("reason") or "Topic lesson blocked")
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


@app.get("/api/videos/{vid}/playback-url")
def playback_url(vid: str, db: Session = Depends(get_db), _: User = Depends(current_user)):
    """Short-lived signed URL for the <video> element (10 min, this lesson only)."""
    v = db.query(Video).filter(Video.id == vid).first()
    if not v or v.kind != "video" or not v.file_ref:
        raise HTTPException(404, "No rendered video file for this lesson (script/storyboard deliverable instead)")
    token = create_playback_token(v.id)
    return {"url": f"/api/videos/{v.id}/file?token={token}", "token": token, "expires_minutes": 10}


@app.get("/api/videos/{vid}/file")
def video_file(vid: str, token: str = "", db: Session = Depends(get_db),
               user: User = Depends(current_user_optional)):
    from pathlib import Path
    from .providers import STORAGE_DIR
    if user is None and not verify_playback_token(token, vid):
        raise HTTPException(401, "A login session or valid playback token is required")
    v = db.query(Video).filter(Video.id == vid).first()
    if not v or v.kind != "video" or not v.file_ref or v.status != "active":
        raise HTTPException(404, "Rendered video not available for this lesson")
    root = Path(STORAGE_DIR).resolve()
    target = (root / v.file_ref).resolve()
    if root not in target.parents and target != root:
        raise HTTPException(400, "Invalid file reference")
    if not target.exists():
        raise HTTPException(404, "Rendered file is missing from storage")
    return FileResponse(target, media_type="video/mp4", filename=target.name)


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
            notify_admins(db, "Video flagged by a student",
                          f"Lesson {v.equipment.code} ({v.language}) was flagged: {body.reason or 'no reason given'}",
                          link=f"/videos/{v.id}", kind="video_flagged")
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
    index_equipment(db, eq)
    students = [u for u in db.query(User).all() if "student" in {r.name for r in u.roles}]
    notify(db, [u.id for u in students], f"{eq.name_en} updated (v{eq.current_version})",
           body.reason or "Approved content was updated by lab staff.",
           link=f"/equipment/{eq.code}", kind="content_published")
    db.commit()
    return {**equipment_out(eq), "safety_changed": safety_changed, "videos_invalidated": invalidated}


@app.get("/api/admin/feedback")
def admin_feedback(db: Session = Depends(get_db),
                   _: User = Depends(require_roles("content_admin", "platform_admin", "instructor", "technician"))):
    rows = db.query(FeedbackFlag).order_by(FeedbackFlag.created_at.desc()).all()
    return [{"id": str(f.id), "target_type": f.target_type, "target_id": str(f.target_id),
             "reason": f.reason, "status": f.status,
             "created_at": f.created_at.isoformat() if f.created_at else None} for f in rows]


# ================================================================ Phase 5-8 additions
def get_setting(db, key, default=None):
    row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    return row.value if row else default


def set_setting(db, key, value):
    row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    if row:
        row.value = value
    else:
        db.add(SystemSetting(key=key, value=value))


def _staff_only_visible(obj_status, user):
    roles = {r.name for r in user.roles}
    return obj_status == "published" or bool(roles & {"content_admin", "platform_admin", "technician", "instructor"})


# ---------------------------------------------------------------- notifications
def notification_out(n: Notification):
    return {"id": str(n.id), "title": n.title, "body": n.body, "link": n.link,
            "kind": n.kind, "is_read": n.is_read,
            "created_at": n.created_at.isoformat() if n.created_at else None}


@app.get("/api/notifications")
def list_notifications(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.query(Notification).filter(Notification.user_id == user.id).order_by(
        Notification.created_at.desc()).limit(50).all()
    return [notification_out(n) for n in rows]


@app.post("/api/notifications/{nid}/read")
def read_notification(nid: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    n = db.query(Notification).filter(Notification.id == nid, Notification.user_id == user.id).first()
    if not n:
        raise HTTPException(404, "Notification not found")
    n.is_read = True
    db.commit()
    return notification_out(n)


# ---------------------------------------------------------------- practice questions
@app.get("/api/equipment/{code}/questions")
def equipment_questions(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    eq = by_code(db, Equipment, code)
    if not _staff_only_visible(eq.status, user):
        raise HTTPException(404, "Equipment not found")
    return {"equipment_code": eq.code, "questions": build_questions(eq)}


@app.get("/api/experiments/{code}/questions")
def experiment_questions(code: str, db: Session = Depends(get_db), user: User = Depends(current_user)):
    exp = by_code(db, Experiment, code)
    if not _staff_only_visible(exp.status, user):
        raise HTTPException(404, "Experiment not found")
    eqs = equipment_for_experiment(db, exp.id) or db.query(Equipment).filter(
        Equipment.laboratory_id == exp.laboratory_id, Equipment.status == "published").all()[:1]
    if not eqs:
        return {"experiment_code": exp.code, "questions": []}
    return {"experiment_code": exp.code, "questions": build_questions(eqs[0], exp)}


# ---------------------------------------------------------------- knowledge search + uploads
@app.get("/api/knowledge/search")
def knowledge_search(q: str = Query(min_length=2), limit: int = 8,
                     db: Session = Depends(get_db), _: User = Depends(current_user)):
    return {"query": q, "results": search_knowledge(db, q, max(1, min(limit, 20)))}


@app.get("/api/admin/knowledge/sources")
def knowledge_sources(db: Session = Depends(get_db),
                      _: User = Depends(require_roles("content_admin", "platform_admin", "technician", "instructor"))):
    rows = db.query(KnowledgeSource).order_by(KnowledgeSource.created_at.desc()).all()
    return [{"id": str(s.id), "title": s.title, "filename": s.filename,
             "language": s.language, "status": s.status,
             "created_at": s.created_at.isoformat() if s.created_at else None} for s in rows]


@app.post("/api/admin/knowledge/upload")
async def knowledge_upload(file: UploadFile = File(...), title: str = "",
                           db: Session = Depends(get_db),
                           user: User = Depends(require_roles("content_admin", "platform_admin", "technician"))):
    name = (file.filename or "").lower()
    if not name.endswith((".txt", ".md", ".json", ".pdf")):
        raise HTTPException(415, "Only .txt, .md, .json and .pdf documents are accepted.")
    raw = await file.read()
    if len(raw) > 1_000_000:
        raise HTTPException(413, "Document exceeds the 1 MB pilot limit.")
    if name.endswith(".pdf"):
        try:
            text = extract_pdf_text(raw)
        except ValueError as e:
            msg = str(e)
            if "not installed" in msg:
                raise HTTPException(503, msg)
            raise HTTPException(422, f"PDF ingestion failed: {msg}")
    else:
        text = raw.decode("utf-8", errors="replace")
    src = KnowledgeSource(title=title or file.filename, filename=file.filename,
                          content_type=file.content_type or "", language=detect_language(text[:2000]),
                          uploaded_by=user.id)
    db.add(src)
    db.flush()
    chunks = index_document(db, src, text, src.language)
    db.add(AuditRecord(actor_id=user.id, action="knowledge_upload", entity_type="knowledge_source",
                       entity_id=str(src.id), details={"chunks": chunks, "bytes": len(raw)}))
    db.commit()
    db.refresh(src)
    return {"id": str(src.id), "title": src.title, "chunks_indexed": chunks, "language": src.language}


# ---------------------------------------------------------------- downloads (script / subtitles)
@app.get("/api/videos/{vid}/script.json")
def download_script(vid: str, db: Session = Depends(get_db), _: User = Depends(current_user)):
    v = db.query(Video).filter(Video.id == vid).first()
    if not v:
        raise HTTPException(404, "Video not found")
    payload = {"video": video_out(v), "scenes": v.script.scenes if v.script else []}
    return JSONResponse(payload, headers={
        "Content-Disposition": f'attachment; filename="labguide-{v.equipment.code if v.equipment else "lesson"}-{v.language}-script.json"'})


@app.get("/api/videos/{vid}/subtitles.vtt")
def download_vtt(vid: str, lang: str = "", token: str = "", db: Session = Depends(get_db),
                 user: User = Depends(current_user_optional)):
    if user is None and not verify_playback_token(token, vid):
        raise HTTPException(401, "A login session or valid playback token is required")
    v = db.query(Video).filter(Video.id == vid).first()
    if not v:
        raise HTTPException(404, "Video not found")
    want = lang or v.language
    sub = next((s for s in v.subtitles if s.language == want), None)
    if not sub:
        raise HTTPException(404, f"No subtitles in {want} for this lesson")
    return PlainTextResponse(sub.vtt_content, media_type="text/vtt", headers={
        "Content-Disposition": f'attachment; filename="subtitles-{want}.vtt"'})


# ---------------------------------------------------------------- background generation jobs
def job_out(j: VideoGenerationJob):
    return {"job_id": str(j.id), "status": j.status, "backend": j.backend,
            "equipment_id": str(j.equipment_id), "experiment_id": str(j.experiment_id) if j.experiment_id else None,
            "language": j.language, "version_type": j.version_type,
            "video_id": str(j.video_id) if j.video_id else None, "error": j.error or ""}


@app.post("/api/jobs/generate")
def generate_async(body: DecideIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if get_setting(db, "lesson_generation_enabled", True) is False:
        raise HTTPException(403, "Lesson generation is currently disabled by an administrator. The script/storyboard fallback path remains available in chat.")
    eq = by_code(db, Equipment, body.equipment_code)
    exp = by_code(db, Experiment, body.experiment_code) if body.experiment_code else None
    job = create_generation_job(db, user.id, eq.id, exp.id if exp else None, body.language, body.version_type)
    runner = enqueue_generation(str(job.id), str(user.id), str(eq.id),
                                str(exp.id) if exp else None, body.language, body.version_type)
    return {**job_out(job), "runner": runner}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, db: Session = Depends(get_db), _: User = Depends(current_user)):
    j = db.query(VideoGenerationJob).filter(VideoGenerationJob.id == job_id).first()
    if not j:
        raise HTTPException(404, "Job not found")
    return job_out(j)


@app.get("/api/admin/jobs")
def list_jobs(db: Session = Depends(get_db),
              _: User = Depends(require_roles("content_admin", "platform_admin", "technician"))):
    rows = db.query(VideoGenerationJob).order_by(VideoGenerationJob.created_at.desc()).limit(50).all()
    return [job_out(j) for j in rows]


# ---------------------------------------------------------------- providers status
@app.get("/api/providers/status")
def provider_status(_: User = Depends(current_user)):
    return providers_status()


@app.post("/api/admin/providers/llm-test")
def llm_test(_: User = Depends(require_roles("platform_admin"))):
    """Live-probe the configured LLM (tiny chat call). Returns ok/model/latency
    or the honest not-configured reason. Never echoes the key."""
    import time as _time
    from . import providers as prov
    st = prov.llm_status()
    if not st["usable"]:
        return {"ok": False, "reason": st["reason"], "status": st}
    t0 = _time.time()
    res = prov._llm_chat("You are a connectivity probe.", "Reply with exactly: OK", timeout=30)
    return {"ok": bool(res.get("ok")), "model": res.get("model") or st["model"],
            "latency_ms": int((_time.time() - t0) * 1000),
            "reason": None if res.get("ok") else res.get("reason"),
            "sample": (res.get("text") or "")[:80] or None}


# ---------------------------------------------------------------- admin users / settings / reports
@app.get("/api/admin/users")
def list_users(db: Session = Depends(get_db),
               _: User = Depends(require_roles("platform_admin"))):
    return [user_out(u) | {"is_active": u.is_active} for u in db.query(User).order_by(User.created_at).all()]


class UserPatch(BaseModel):
    roles: list[str] | None = None
    is_active: bool | None = None


@app.patch("/api/admin/users/{uid}")
def patch_user(uid: str, body: UserPatch, db: Session = Depends(get_db),
               admin: User = Depends(require_roles("platform_admin"))):
    target = db.query(User).filter(User.id == uid).first()
    if not target:
        raise HTTPException(404, "User not found")
    if body.roles is not None:
        roles = []
        for name in body.roles:
            r = db.query(Role).filter(Role.name == name).first()
            if not r:
                raise HTTPException(422, f"Unknown role: {name}")
            roles.append(r)
        if "platform_admin" not in body.roles and "platform_admin" in {r.name for r in target.roles}:
            n_admins = db.query(func.count(User.id)).join(User.roles).filter(Role.name == "platform_admin").scalar()
            if n_admins <= 1:
                raise HTTPException(400, "Cannot remove the last platform administrator.")
        target.roles = roles
    if body.is_active is not None:
        if target.id == admin.id and not body.is_active:
            raise HTTPException(400, "You cannot deactivate your own account.")
        target.is_active = body.is_active
    db.add(AuditRecord(actor_id=admin.id, action="user_update", entity_type="user", entity_id=str(target.id)))
    db.commit()
    db.refresh(target)
    return user_out(target) | {"is_active": target.is_active}


ALLOWED_SETTING_KEYS = {"lesson_generation_enabled", "monthly_generation_budget_usd",
                        "institution_name", "default_language"}


@app.get("/api/admin/settings")
def get_settings(db: Session = Depends(get_db),
                 _: User = Depends(require_roles("platform_admin", "content_admin"))):
    rows = db.query(SystemSetting).all()
    out = {r.key: r.value for r in rows}
    out.setdefault("lesson_generation_enabled", True)
    return {"settings": out, "allowed_keys": sorted(ALLOWED_SETTING_KEYS)}


@app.patch("/api/admin/settings")
def patch_settings(body: dict, db: Session = Depends(get_db),
                   admin: User = Depends(require_roles("platform_admin"))):
    for k, v in (body or {}).items():
        if k not in ALLOWED_SETTING_KEYS:
            raise HTTPException(422, f"Setting not allowed: {k}")
        set_setting(db, k, v)
    db.add(AuditRecord(actor_id=admin.id, action="settings_update", entity_type="settings"))
    db.commit()
    return {"settings": {r.key: r.value for r in db.query(SystemSetting).all()}}


@app.get("/api/admin/reports")
def admin_reports(db: Session = Depends(get_db),
                  _: User = Depends(require_roles("content_admin", "platform_admin", "instructor"))):
    from .models import AgentExecutionLog
    total_jobs = db.query(func.count(VideoGenerationJob.id)).scalar() or 0
    completed = db.query(func.count(VideoGenerationJob.id)).filter(
        VideoGenerationJob.status == "completed").scalar() or 0
    served_exact = db.query(func.count(AgentExecutionLog.id)).filter(
        AgentExecutionLog.decision == "serve_exact").scalar() or 0
    served_total = db.query(func.coalesce(func.sum(Video.times_served), 0)).scalar() or 0
    budget = get_setting(db, "monthly_generation_budget_usd", None)
    # Cost figures are ESTIMATES for the internal script route (docs/08 Part 25):
    # ~US$0.25 per generated lesson all-in at pilot scale; provider routes cost more.
    est_cost = round(completed * 0.25, 2)
    return {
        "videos_by_status": {s: db.query(func.count(Video.id)).filter(Video.status == s).scalar()
                             for s in ("active", "outdated", "flagged")},
        "generation_jobs": {"total": total_jobs, "completed": completed},
        "reuse": {"exact_serves": served_exact, "total_times_served": int(served_total)},
        "estimated_generation_cost_usd": est_cost,
        "cost_model": "estimate only: completed script lessons x US$0.25 (docs/08 Part 25); verify against provider invoices",
        "monthly_budget_usd_setting": budget,
        "budget_status": ("over budget (estimate)" if budget is not None and est_cost > float(budget)
                          else "within budget (estimate)" if budget is not None else "no budget set"),
    }


# ---------------------------------------------------------------- content management (draft -> review -> publish)
class ComponentIn(BaseModel):
    name: str
    function: str = ""
    why_it_matters: str = ""


class EquipmentCreate(BaseModel):
    code: str
    name_en: str
    name_ur: str = ""
    category: str = ""
    laboratory_code: str
    description: str = ""
    working_principle: str = ""
    specifications: dict = {}
    safety_level: str = "low"
    aliases: list[str] = []
    components: list[ComponentIn] = []
    ppe: list[str] = []
    hazards: str = ""
    emergency_notes: str = ""


class StepIn(BaseModel):
    title: str
    detail: str = ""
    why: str = ""
    safety_note: str = ""


class ExperimentCreate(BaseModel):
    code: str
    name: str
    laboratory_code: str
    objective: str = ""
    materials: list[str] = []
    steps: list[StepIn] = []
    equipment_codes: list[str] = []
    expected_results: str = ""
    calculations: str = ""
    formulas: list[dict] = []
    common_mistakes: list = []
    safety_notes: str = ""
    estimated_duration_minutes: int | None = None


@app.get("/api/admin/equipment/all")
def list_equipment_all(status: str = "", db: Session = Depends(get_db),
                       _: User = Depends(require_roles("content_admin", "platform_admin", "technician", "instructor"))):
    q = db.query(Equipment)
    if status:
        q = q.filter(Equipment.status == status)
    return [equipment_out(e) for e in q.order_by(Equipment.created_at.desc()).all()]


@app.post("/api/admin/equipment", status_code=201)
def create_equipment(body: EquipmentCreate, db: Session = Depends(get_db),
                     user: User = Depends(require_roles("content_admin", "platform_admin", "technician"))):
    if db.query(Equipment).filter(Equipment.code == body.code).first():
        raise HTTPException(409, f"Equipment code {body.code} already exists")
    lab = db.query(Laboratory).filter(Laboratory.code == body.laboratory_code).first()
    if not lab:
        raise HTTPException(422, f"Unknown laboratory_code: {body.laboratory_code}")
    if body.safety_level not in ("low", "medium", "high"):
        raise HTTPException(422, "safety_level must be low|medium|high")
    eq = Equipment(code=body.code, name_en=body.name_en, name_ur=body.name_ur,
                   department_id=lab.department_id, laboratory_id=lab.id, category=body.category,
                   description=body.description, working_principle=body.working_principle,
                   specifications=body.specifications, safety_level=body.safety_level,
                   status="draft", current_version=1, created_by=user.id)
    db.add(eq); db.flush()
    for a in body.aliases:
        db.add(EquipmentAlias(equipment_id=eq.id, alias=a, language=detect_language(a)))
    for i, c in enumerate(body.components):
        db.add(EquipmentComponent(equipment_id=eq.id, name=c.name, function=c.function,
                                  why_it_matters=c.why_it_matters, sort_order=i))
    for p in body.ppe:
        db.add(PpeRequirement(equipment_id=eq.id, item=p))
    db.add(SafetyInfo(equipment_id=eq.id, hazards=body.hazards, emergency_notes=body.emergency_notes,
                      supervision_required=(body.safety_level == "high")))
    db.flush()
    record_content_version(db, "equipment", eq, user.id, {"created": True})
    db.add(AuditRecord(actor_id=user.id, action="equipment_create", entity_type="equipment", entity_id=str(eq.id)))
    db.commit()
    db.refresh(eq)
    return equipment_out(eq)


@app.post("/api/admin/experiments", status_code=201)
def create_experiment(body: ExperimentCreate, db: Session = Depends(get_db),
                      user: User = Depends(require_roles("content_admin", "platform_admin", "technician", "instructor"))):
    if db.query(Experiment).filter(Experiment.code == body.code).first():
        raise HTTPException(409, f"Experiment code {body.code} already exists")
    lab = db.query(Laboratory).filter(Laboratory.code == body.laboratory_code).first()
    if not lab:
        raise HTTPException(422, f"Unknown laboratory_code: {body.laboratory_code}")
    exp = Experiment(code=body.code, name=body.name, laboratory_id=lab.id,
                     department_id=lab.department_id, objective=body.objective,
                     materials=body.materials, expected_results=body.expected_results,
                     calculations=body.calculations, formulas=body.formulas,
                     common_mistakes=body.common_mistakes, safety_notes=body.safety_notes,
                     estimated_duration_minutes=body.estimated_duration_minutes,
                     status="draft", current_version=1)
    db.add(exp); db.flush()
    for i, s in enumerate(body.steps, 1):
        db.add(ExperimentStep(experiment_id=exp.id, sort_order=i, title=s.title, detail=s.detail,
                              why=s.why, safety_note=s.safety_note))
    for code in body.equipment_codes:
        eq = db.query(Equipment).filter(Equipment.code == code).first()
        if not eq:
            raise HTTPException(422, f"Unknown equipment code: {code}")
        db.add(ExperimentEquipment(experiment_id=exp.id, equipment_id=eq.id, role="required"))
    db.flush()
    record_content_version(db, "experiment", exp, user.id, {"created": True})
    db.add(AuditRecord(actor_id=user.id, action="experiment_create", entity_type="experiment", entity_id=str(exp.id)))
    db.commit()
    db.refresh(exp)
    return experiment_out(exp)


def _publish_guard(obj, user, obj_label):
    roles = {r.name for r in user.roles}
    author_id = getattr(obj, "created_by", None)
    if author_id is not None and str(author_id) == str(user.id) and "platform_admin" not in roles:
        raise HTTPException(403, f"The author cannot publish their own {obj_label}; a second staff member must approve it.")


@app.post("/api/admin/equipment/{code}/submit-review")
def submit_equipment(code: str, db: Session = Depends(get_db),
                     _: User = Depends(require_roles("content_admin", "platform_admin", "technician", "instructor"))):
    eq = by_code(db, Equipment, code)
    if eq.status not in ("draft", "archived"):
        raise HTTPException(409, f"Only draft equipment can be submitted (current: {eq.status})")
    eq.status = "in_review"; db.commit(); db.refresh(eq)
    return equipment_out(eq)


@app.post("/api/admin/equipment/{code}/publish")
def publish_equipment(code: str, db: Session = Depends(get_db),
                      user: User = Depends(require_roles("content_admin", "platform_admin", "instructor"))):
    eq = by_code(db, Equipment, code)
    _publish_guard(eq, user, "equipment")
    eq.status = "published"
    db.add(AuditRecord(actor_id=user.id, action="equipment_publish", entity_type="equipment", entity_id=str(eq.id)))
    db.commit()
    db.refresh(eq)
    index_equipment(db, eq)
    return equipment_out(eq)


@app.post("/api/admin/experiments/{code}/submit-review")
def submit_experiment(code: str, db: Session = Depends(get_db),
                      _: User = Depends(require_roles("content_admin", "platform_admin", "technician", "instructor"))):
    exp = by_code(db, Experiment, code)
    if exp.status not in ("draft", "archived"):
        raise HTTPException(409, f"Only draft experiments can be submitted (current: {exp.status})")
    exp.status = "in_review"; db.commit(); db.refresh(exp)
    return experiment_out(exp)


@app.post("/api/admin/experiments/{code}/publish")
def publish_experiment(code: str, db: Session = Depends(get_db),
                       user: User = Depends(require_roles("content_admin", "platform_admin", "instructor"))):
    exp = by_code(db, Experiment, code)
    exp.status = "published"
    db.add(AuditRecord(actor_id=user.id, action="experiment_publish", entity_type="experiment", entity_id=str(exp.id)))
    db.commit()
    db.refresh(exp)
    index_experiment(db, exp)
    return experiment_out(exp)


# ---------------------------------------------------------------- website QA (Phase 6, docs/07)
def qa_session_out(s: WebsiteAuditSession):
    return {"id": str(s.id), "base_url": s.base_url, "status": s.status,
            "score_total": s.score_total, "scores": s.scores or {},
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "completed_at": s.completed_at.isoformat() if s.completed_at else None}


def qa_finding_out(f: WebsiteAuditFinding, db):
    from .models import IssueEvidence
    ev = db.query(IssueEvidence).filter(IssueEvidence.finding_id == f.id).all()
    fixes = db.query(FixSuggestion).filter(FixSuggestion.finding_id == f.id).all()
    vers = db.query(VerificationResult).filter(VerificationResult.finding_id == f.id).all()
    return {"id": str(f.id), "category": f.category, "title": f.title, "description": f.description,
            "page": f.page, "severity": f.severity, "confidence": f.confidence,
            "recommendation": f.recommendation, "status": f.status,
            "evidence": [{"kind": e.kind, "url": e.url, "detail": (e.detail or "")[:500]} for e in ev],
            "fix_suggestions": [{"id": str(x.id), "suggestion": x.suggestion, "status": x.status} for x in fixes],
            "verifications": [{"passed": v.passed, "notes": v.notes} for v in vers]}


class QARunIn(BaseModel):
    base_url: str | None = None


@app.post("/api/admin/qa/run")
def qa_run(body: QARunIn, db: Session = Depends(get_db),
           user: User = Depends(require_roles("platform_admin", "content_admin"))):
    base_url = (body.base_url or os.environ.get("QA_BASE_URL") or "http://127.0.0.1:3000").strip()
    session = run_audit(db, base_url, user)
    return qa_session_out(session)


@app.get("/api/admin/qa/sessions")
def qa_sessions(db: Session = Depends(get_db),
                _: User = Depends(require_roles("platform_admin", "content_admin"))):
    rows = db.query(WebsiteAuditSession).order_by(WebsiteAuditSession.created_at.desc()).limit(20).all()
    return [qa_session_out(s) for s in rows]


@app.get("/api/admin/qa/sessions/{sid}")
def qa_session_detail(sid: str, db: Session = Depends(get_db),
                      _: User = Depends(require_roles("platform_admin", "content_admin"))):
    s = db.query(WebsiteAuditSession).filter(WebsiteAuditSession.id == sid).first()
    if not s:
        raise HTTPException(404, "Audit session not found")
    findings = db.query(WebsiteAuditFinding).filter(
        WebsiteAuditFinding.session_id == s.id).all()
    return {**qa_session_out(s), "findings": [qa_finding_out(f, db) for f in findings]}


class FixIn(BaseModel):
    suggestion: str


@app.post("/api/admin/qa/findings/{fid}/fix-suggestion")
def qa_fix(fid: str, body: FixIn, db: Session = Depends(get_db),
           user: User = Depends(require_roles("platform_admin", "content_admin"))):
    f = db.query(WebsiteAuditFinding).filter(WebsiteAuditFinding.id == fid).first()
    if not f:
        raise HTTPException(404, "Finding not found")
    fix = FixSuggestion(finding_id=f.id, suggestion=body.suggestion, created_by=user.id)
    db.add(fix); db.commit(); db.refresh(fix)
    return {"id": str(fix.id), "suggestion": fix.suggestion, "status": fix.status}


@app.post("/api/admin/qa/findings/{fid}/verify")
def qa_verify(fid: str, db: Session = Depends(get_db),
              _: User = Depends(require_roles("platform_admin", "content_admin"))):
    f = db.query(WebsiteAuditFinding).filter(WebsiteAuditFinding.id == fid).first()
    if not f:
        raise HTTPException(404, "Finding not found")
    result = verify_finding(db, f)
    db.add(result)
    db.commit()
    return {"passed": result.passed, "notes": result.notes, "finding_status": f.status}
