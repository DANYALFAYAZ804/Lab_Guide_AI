"""Portable SQLAlchemy models. PostgreSQL is the production target (docs/05);
SQLite is used for local dev/tests. pgvector columns are intentionally NOT used
yet - knowledge_chunks stores embedding JSON until the Postgres deployment."""
import hashlib
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON, Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import relationship
from sqlalchemy.types import TypeDecorator, CHAR

from .db import Base


class GUID(TypeDecorator):
    impl = CHAR(36)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return str(value) if value is not None else None

    def process_result_value(self, value, dialect):
        return uuid.UUID(value) if value else None


# Use native PG UUID type when on PostgreSQL by declaring with variant.
def guid_col(*args, **kw):
    # Auto-generate UUIDs ONLY for primary keys. Putting default=uuid4 on
    # nullable FK columns too makes SQLAlchemy replace an explicit None with
    # a random UUID (garbage FK; breaks equipment-only lessons on Postgres).
    if kw.get("primary_key"):
        kw.setdefault("default", uuid.uuid4)
    return Column(PG_UUID(as_uuid=True).with_variant(GUID(), "sqlite"), *args, **kw)


def now():
    return datetime.now(timezone.utc)


class Role(Base):
    __tablename__ = "roles"
    id = guid_col(primary_key=True)
    name = Column(String(50), unique=True, nullable=False)  # student|instructor|technician|content_admin|platform_admin
    description = Column(Text, default="")


class User(Base):
    __tablename__ = "users"
    id = guid_col(primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    full_name = Column(String(255), default="")
    password_hash = Column(String(500), nullable=False)
    department_id = guid_col(ForeignKey("departments.id"), nullable=True)
    laboratory_id = guid_col(ForeignKey("laboratories.id"), nullable=True)
    preferred_language = Column(String(10), default="en")  # en|ur|roman-ur
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=now)
    roles = relationship("Role", secondary="user_roles", backref="users")


class UserRole(Base):
    __tablename__ = "user_roles"
    user_id = guid_col(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role_id = guid_col(ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)


class Department(Base):
    __tablename__ = "departments"
    id = guid_col(primary_key=True)
    name = Column(String(255), nullable=False)
    code = Column(String(50), unique=True, nullable=False)


class Laboratory(Base):
    __tablename__ = "laboratories"
    id = guid_col(primary_key=True)
    name = Column(String(255), nullable=False)
    code = Column(String(50), unique=True, nullable=False)
    department_id = guid_col(ForeignKey("departments.id"), nullable=False)
    room = Column(String(100), default="")


class Equipment(Base):
    __tablename__ = "equipment"
    id = guid_col(primary_key=True)
    code = Column(String(50), unique=True, nullable=False, index=True)
    name_en = Column(String(255), nullable=False)
    name_ur = Column(String(255), default="")
    department_id = guid_col(ForeignKey("departments.id"), nullable=False)
    laboratory_id = guid_col(ForeignKey("laboratories.id"), nullable=False)
    category = Column(String(255), default="")
    description = Column(Text, default="")
    working_principle = Column(Text, default="")
    specifications = Column(JSON, default=dict)  # absent keys are disclosed, never invented
    safety_level = Column(String(10), nullable=False, default="low")  # low|medium|high
    status = Column(String(20), nullable=False, default="draft")  # draft|in_review|published|archived
    current_version = Column(Integer, nullable=False, default=1)
    created_by = guid_col(ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)
    updated_at = Column(DateTime(timezone=True), default=now, onupdate=now)
    aliases = relationship("EquipmentAlias", back_populates="equipment", cascade="all, delete-orphan")
    components = relationship("EquipmentComponent", back_populates="equipment", cascade="all, delete-orphan")
    ppe = relationship("PpeRequirement", back_populates="equipment", cascade="all, delete-orphan")
    safety = relationship("SafetyInfo", back_populates="equipment", uselist=False, cascade="all, delete-orphan")


class EquipmentAlias(Base):
    __tablename__ = "equipment_aliases"
    id = guid_col(primary_key=True)
    equipment_id = guid_col(ForeignKey("equipment.id", ondelete="CASCADE"), nullable=False)
    alias = Column(String(255), nullable=False, index=True)
    language = Column(String(10), default="en")
    equipment = relationship("Equipment", back_populates="aliases")


class EquipmentComponent(Base):
    __tablename__ = "equipment_components"
    id = guid_col(primary_key=True)
    equipment_id = guid_col(ForeignKey("equipment.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(255), nullable=False)
    function = Column(Text, default="")
    why_it_matters = Column(Text, default="")
    sort_order = Column(Integer, default=0)
    equipment = relationship("Equipment", back_populates="components")


class SafetyInfo(Base):
    __tablename__ = "safety_info"
    id = guid_col(primary_key=True)
    equipment_id = guid_col(ForeignKey("equipment.id", ondelete="CASCADE"), unique=True, nullable=False)
    hazards = Column(Text, default="")
    emergency_notes = Column(Text, default="")
    supervision_required = Column(Boolean, default=False)
    equipment = relationship("Equipment", back_populates="safety")


class PpeRequirement(Base):
    __tablename__ = "ppe_requirements"
    id = guid_col(primary_key=True)
    equipment_id = guid_col(ForeignKey("equipment.id", ondelete="CASCADE"), nullable=False)
    item = Column(String(255), nullable=False)
    equipment = relationship("Equipment", back_populates="ppe")


class Experiment(Base):
    __tablename__ = "experiments"
    id = guid_col(primary_key=True)
    code = Column(String(50), unique=True, nullable=False, index=True)
    name = Column(String(255), nullable=False)
    laboratory_id = guid_col(ForeignKey("laboratories.id"), nullable=False)
    department_id = guid_col(ForeignKey("departments.id"), nullable=False)
    objective = Column(Text, default="")
    materials = Column(JSON, default=list)
    expected_results = Column(Text, default="")
    calculations = Column(Text, default="")
    formulas = Column(JSON, default=list)
    safety_notes = Column(Text, default="")
    common_mistakes = Column(JSON, default=list)
    estimated_duration_minutes = Column(Integer, nullable=True)
    status = Column(String(20), nullable=False, default="draft")
    current_version = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), default=now)
    updated_at = Column(DateTime(timezone=True), default=now, onupdate=now)
    steps = relationship("ExperimentStep", back_populates="experiment", cascade="all, delete-orphan",
                         order_by="ExperimentStep.sort_order")
    equipment_links = relationship("ExperimentEquipment", back_populates="experiment", cascade="all, delete-orphan")


class ExperimentStep(Base):
    __tablename__ = "experiment_steps"
    id = guid_col(primary_key=True)
    experiment_id = guid_col(ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False)
    sort_order = Column(Integer, nullable=False)
    title = Column(String(255), nullable=False)
    detail = Column(Text, default="")
    why = Column(Text, default="")
    safety_note = Column(Text, default="")
    experiment = relationship("Experiment", back_populates="steps")


class ExperimentEquipment(Base):
    __tablename__ = "experiment_equipment"
    experiment_id = guid_col(ForeignKey("experiments.id", ondelete="CASCADE"), primary_key=True)
    equipment_id = guid_col(ForeignKey("equipment.id", ondelete="CASCADE"), primary_key=True)
    role = Column(String(20), nullable=False, default="required")  # required|optional
    quantity_note = Column(String(255), default="")
    experiment = relationship("Experiment", back_populates="equipment_links")
    equipment = relationship("Equipment")


class ContentVersion(Base):
    __tablename__ = "content_versions"
    id = guid_col(primary_key=True)
    entity_type = Column(String(20), nullable=False)  # equipment|experiment
    entity_id = guid_col(nullable=False)
    version = Column(Integer, nullable=False)
    safety_hash = Column(String(64), default="")
    snapshot = Column(JSON, default=dict)
    created_by = guid_col(ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)


class VideoScript(Base):
    __tablename__ = "video_scripts"
    id = guid_col(primary_key=True)
    equipment_id = guid_col(ForeignKey("equipment.id"), nullable=False)
    experiment_id = guid_col(ForeignKey("experiments.id"), nullable=True)
    language = Column(String(10), nullable=False)
    version_type = Column(String(20), nullable=False)
    scenes = Column(JSON, default=list)  # mandatory 8-segment structure, docs/03 5.4
    created_at = Column(DateTime(timezone=True), default=now)


class Video(Base):
    __tablename__ = "videos"
    id = guid_col(primary_key=True)
    equipment_id = guid_col(ForeignKey("equipment.id"), nullable=False)
    experiment_id = guid_col(ForeignKey("experiments.id"), nullable=True)  # NULL = equipment-only lesson
    language = Column(String(10), nullable=False)
    version_type = Column(String(20), nullable=False)  # standard|short|long
    kind = Column(String(20), nullable=False, default="script_only")  # video|script_only
    status = Column(String(20), nullable=False, default="flagged")  # active|outdated|flagged
    content_versions_used = Column(JSON, default=dict)  # {equipment, experiment, safety_hash}
    safety_hash_used = Column(String(64), default="")
    file_ref = Column(String(500), nullable=True)
    script_id = guid_col(ForeignKey("video_scripts.id"), nullable=True)
    duration_seconds = Column(Integer, nullable=True)
    provider = Column(String(100), default="internal-script")
    times_served = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), default=now)
    flag_reason = Column(Text, default="")
    equipment = relationship("Equipment")
    experiment = relationship("Experiment")
    script = relationship("VideoScript")
    subtitles = relationship("VideoSubtitle", back_populates="video", cascade="all, delete-orphan")
    jobs = relationship("VideoGenerationJob", back_populates="video", cascade="all, delete-orphan")
    history = relationship("VideoStatusHistory", back_populates="video", cascade="all, delete-orphan")


class VideoSubtitle(Base):
    __tablename__ = "video_subtitles"
    id = guid_col(primary_key=True)
    video_id = guid_col(ForeignKey("videos.id", ondelete="CASCADE"), nullable=False)
    language = Column(String(10), nullable=False)
    vtt_content = Column(Text, default="")
    video = relationship("Video", back_populates="subtitles")


class VideoGenerationJob(Base):
    __tablename__ = "video_generation_jobs"
    id = guid_col(primary_key=True)
    video_id = guid_col(ForeignKey("videos.id", ondelete="CASCADE"), nullable=True)
    equipment_id = guid_col(ForeignKey("equipment.id"), nullable=False)
    experiment_id = guid_col(ForeignKey("experiments.id"), nullable=True)
    language = Column(String(10), nullable=False)
    version_type = Column(String(20), nullable=False)
    status = Column(String(20), nullable=False, default="pending")  # pending|running|completed|failed|script_fallback
    backend = Column(String(100), default="route-a-script")
    error = Column(Text, default="")
    created_by = guid_col(ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)
    video = relationship("Video", back_populates="jobs")


class VideoStatusHistory(Base):
    __tablename__ = "video_status_history"
    id = guid_col(primary_key=True)
    video_id = guid_col(ForeignKey("videos.id", ondelete="CASCADE"), nullable=False)
    from_status = Column(String(20), default="")
    to_status = Column(String(20), nullable=False)
    reason = Column(Text, default="")
    actor_id = guid_col(ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)
    video = relationship("Video", back_populates="history")


# Duplicate-prevention backstop (docs/03 5.2, docs/05 15.2): at most one ACTIVE video per matching key.
Index(
    "videos_one_active_per_key", Video.equipment_id, Video.language, Video.version_type,
    unique=True,
    sqlite_where=text("status='active' AND experiment_id IS NOT NULL"),
    postgresql_where=text("status='active' AND experiment_id IS NOT NULL"),
)
Index(
    "videos_one_active_equipment_only", Video.equipment_id, Video.language, Video.version_type,
    unique=True,
    sqlite_where=text("status='active' AND experiment_id IS NULL"),
    postgresql_where=text("status='active' AND experiment_id IS NULL"),
)


class ConversationSession(Base):
    __tablename__ = "conversation_sessions"
    id = guid_col(primary_key=True)
    user_id = guid_col(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    state = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=now)
    messages = relationship("ConversationMessage", back_populates="session", cascade="all, delete-orphan")


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"
    id = guid_col(primary_key=True)
    session_id = guid_col(ForeignKey("conversation_sessions.id", ondelete="CASCADE"), nullable=False)
    role = Column(String(20), nullable=False)  # student|assistant|system
    content = Column(Text, default="")
    language = Column(String(10), default="en")
    payload = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=now)
    session = relationship("ConversationSession", back_populates="messages")


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    id = guid_col(primary_key=True)
    source_type = Column(String(30), nullable=False)  # equipment|experiment
    source_id = guid_col(nullable=False)
    source_code = Column(String(50), default="")
    content_version = Column(Integer, default=1)
    language = Column(String(10), default="en")
    text = Column(Text, default="")
    embedding = Column(JSON, nullable=True)  # filled by pgvector in Postgres deployment; NULL in dev
    created_at = Column(DateTime(timezone=True), default=now)


class AuditRecord(Base):
    __tablename__ = "audit_records"
    id = guid_col(primary_key=True)
    actor_id = guid_col(ForeignKey("users.id"), nullable=True)
    action = Column(String(100), nullable=False)
    entity_type = Column(String(50), default="")
    entity_id = Column(String(64), default="")
    details = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=now)


class AgentExecutionLog(Base):
    __tablename__ = "agent_execution_logs"
    id = guid_col(primary_key=True)
    agent = Column(String(100), nullable=False)
    session_id = Column(String(64), default="")
    decision = Column(String(100), default="")
    details = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=now)


class FeedbackFlag(Base):
    __tablename__ = "feedback_flags"
    id = guid_col(primary_key=True)
    reporter_id = guid_col(ForeignKey("users.id"), nullable=True)
    target_type = Column(String(30), nullable=False)  # video|equipment|experiment
    target_id = guid_col(nullable=False)
    reason = Column(Text, default="")
    status = Column(String(20), default="open")  # open|reviewed|resolved
    created_at = Column(DateTime(timezone=True), default=now)


class SavedResource(Base):
    __tablename__ = "saved_resources"
    id = guid_col(primary_key=True)
    user_id = guid_col(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    target_type = Column(String(30), nullable=False)
    target_id = guid_col(nullable=False)
    created_at = Column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("user_id", "target_type", "target_id", name="uq_saved"),)


class LearningHistory(Base):
    __tablename__ = "learning_history"
    id = guid_col(primary_key=True)
    user_id = guid_col(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    target_type = Column(String(30), nullable=False)
    target_id = guid_col(nullable=False)
    created_at = Column(DateTime(timezone=True), default=now)


class SystemSetting(Base):
    __tablename__ = "system_settings"
    key = Column(String(100), primary_key=True)
    value = Column(JSON, default={})


class RefreshToken(Base):
    """Rotating refresh-token records (hashed jti lookup, revocation on rotation/logout)."""
    __tablename__ = "refresh_tokens"
    jti = Column(String(64), primary_key=True)
    user_id = guid_col(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash = Column(String(64), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), default=now)


class PasswordResetToken(Base):
    """Single-use, hashed password-reset tokens (30-min expiry, docs/12 follow-up)."""
    __tablename__ = "password_reset_tokens"
    id = guid_col(primary_key=True)
    user_id = guid_col(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash = Column(String(64), nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)


class Notification(Base):
    __tablename__ = "notifications"
    id = guid_col(primary_key=True)
    user_id = guid_col(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = Column(String(255), default="")
    body = Column(Text, default="")
    link = Column(String(255), default="")
    kind = Column(String(50), default="info")  # video_ready|content_published|video_flagged|system
    is_read = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), default=now)


class KnowledgeSource(Base):
    """Staff-uploaded approved documents (txt/md in MVP) that get chunked for retrieval."""
    __tablename__ = "knowledge_sources"
    id = guid_col(primary_key=True)
    title = Column(String(255), default="")
    filename = Column(String(255), default="")
    content_type = Column(String(100), default="")
    language = Column(String(10), default="en")
    uploaded_by = guid_col(ForeignKey("users.id"), nullable=True)
    status = Column(String(20), default="active")  # active|archived
    created_at = Column(DateTime(timezone=True), default=now)


class WebsiteAuditSession(Base):
    __tablename__ = "website_audit_sessions"
    id = guid_col(primary_key=True)
    base_url = Column(String(500), default="")
    status = Column(String(20), default="running")  # running|completed|failed
    score_total = Column(Integer, nullable=True)
    scores = Column(JSON, default=dict)
    created_by = guid_col(ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)
    completed_at = Column(DateTime(timezone=True), nullable=True)


class WebsiteAuditFinding(Base):
    __tablename__ = "website_audit_findings"
    id = guid_col(primary_key=True)
    session_id = guid_col(ForeignKey("website_audit_sessions.id", ondelete="CASCADE"), nullable=False)
    category = Column(String(80), default="")
    title = Column(String(255), default="")
    description = Column(Text, default="")
    page = Column(String(500), default="")
    component = Column(String(255), default="")
    severity = Column(String(20), default="medium")  # critical|high|medium|low
    confidence = Column(String(20), default="medium")  # high|medium|low
    recommendation = Column(Text, default="")
    status = Column(String(30), default="open")  # open|resolved
    created_at = Column(DateTime(timezone=True), default=now)


class IssueEvidence(Base):
    __tablename__ = "issue_evidence"
    id = guid_col(primary_key=True)
    finding_id = guid_col(ForeignKey("website_audit_findings.id", ondelete="CASCADE"), nullable=False)
    kind = Column(String(50), default="url")  # url|timing|html_snapshot|api
    url = Column(String(500), default="")
    detail = Column(Text, default="")


class FixSuggestion(Base):
    __tablename__ = "fix_suggestions"
    id = guid_col(primary_key=True)
    finding_id = guid_col(ForeignKey("website_audit_findings.id", ondelete="CASCADE"), nullable=False)
    suggestion = Column(Text, default="")
    status = Column(String(20), default="proposed")  # proposed|applied
    created_by = guid_col(ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=now)


class VerificationResult(Base):
    __tablename__ = "verification_results"
    id = guid_col(primary_key=True)
    finding_id = guid_col(ForeignKey("website_audit_findings.id", ondelete="CASCADE"), nullable=False)
    session_id = guid_col(ForeignKey("website_audit_sessions.id"), nullable=True)
    passed = Column(Boolean, default=False)
    notes = Column(Text, default="")
    created_at = Column(DateTime(timezone=True), default=now)


HIGH_RISK_WARNING = ("This equipment must only be operated under the supervision of an instructor "
                     "or authorized lab technician.")


def equipment_safety_hash(eq: Equipment) -> str:
    ppe = ",".join(sorted(p.item for p in (eq.ppe or [])))
    safety = eq.safety
    raw = "|".join([
        eq.safety_level or "",
        ppe,
        (safety.hazards if safety else "") or "",
        (safety.emergency_notes if safety else "") or "",
        str(bool(safety and safety.supervision_required)),
    ])
    return hashlib.sha256(raw.encode()).hexdigest()


def experiment_safety_hash(exp: Experiment) -> str:
    raw = (exp.safety_notes or "") + "|" + "|".join(s.safety_note or "" for s in (exp.steps or []))
    return hashlib.sha256(raw.encode()).hexdigest()
