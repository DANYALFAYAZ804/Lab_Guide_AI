"""Background job execution for video generation (docs/05 Part 16, docs/08 Part 24).

Default runner: in-process ThreadPoolExecutor with DB-persisted job rows
(works on a laptop/localhost with zero extra services). Production path:
set USE_CELERY=1 + REDIS_URL and install requirements-optional.txt; the
Celery task below then executes the same runner function in a worker.
Job rows are the source of truth either way - clients poll
GET /api/videos/jobs/{id}.
"""
import os
import threading
from concurrent.futures import ThreadPoolExecutor

_executor = ThreadPoolExecutor(max_workers=int(os.environ.get("JOB_WORKERS", "2")),
                               thread_name_prefix="labguide-job")
_lock = threading.Lock()
_pending = set()


def celery_app():
    """Lazily build the Celery app if installed (optional dependency)."""
    try:
        from celery import Celery
    except Exception:
        return None
    app = Celery("labguide", broker=os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
                 backend=os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
    return app


def run_generation_job(job_id: str, user_id: str, equipment_id: str,
                       experiment_id, language: str, version_type: str):
    """Executed in a worker thread/process. Opens its own DB session."""
    from .db import SessionLocal
    from .models import VideoGenerationJob
    from .services import run_generation_core

    db = SessionLocal()
    try:
        job = db.query(VideoGenerationJob).filter(VideoGenerationJob.id == job_id).first()
        if not job:
            return
        job.status = "running"
        db.commit()
        result = run_generation_core(db, user_id, equipment_id, experiment_id, language, version_type)
        job = db.query(VideoGenerationJob).filter(VideoGenerationJob.id == job_id).first()
        decision = result.get("decision")
        if decision in ("created", "serve"):
            job.status = "completed"
            vid = (result.get("video") or {}).get("id")
            if vid:
                import uuid
                job.video_id = uuid.UUID(vid)
        elif decision == "blocked_missing_safety":
            job.status = "failed"
            job.error = result.get("reason", "blocked: missing safety information")
        else:
            job.status = "script_fallback"
            job.error = result.get("reason", decision or "")
        db.commit()
        result["job_id"] = str(job.id)
        return result
    except Exception as e:  # never lose the failure - record it on the job
        db.rollback()
        job = db.query(VideoGenerationJob).filter(VideoGenerationJob.id == job_id).first()
        if job:
            job.status = "failed"
            job.error = f"{type(e).__name__}: {e}"
            db.commit()
        return {"decision": "failed", "reason": str(e)}
    finally:
        with _lock:
            _pending.discard(job_id)
        db.close()


def enqueue_generation(job_id: str, user_id: str, equipment_id: str,
                       experiment_id, language: str, version_type: str) -> str:
    """Queue a generation job. Returns 'celery' or 'local' (the runner used)."""
    app = celery_app() if os.environ.get("USE_CELERY") == "1" else None
    if app is not None:
        @app.task(name="labguide.generate_lesson")
        def _task(jid, uid, eqid, expid, lang, vtype):
            return run_generation_job(jid, uid, eqid, expid, lang, vtype)
        _task.delay(job_id, user_id, equipment_id, experiment_id, language, version_type)
        return "celery"
    with _lock:
        if job_id in _pending:
            return "local"
        _pending.add(job_id)
    _executor.submit(run_generation_job, job_id, user_id, equipment_id,
                     experiment_id, language, version_type)
    return "local"
