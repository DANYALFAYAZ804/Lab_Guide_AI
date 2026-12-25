"""Outbound mail (password reset + notification email) with honest backends.

MAIL_BACKEND env:
  smtp  - real SMTP (SMTP_HOST required; SMTP_PORT/USERNAME/PASSWORD/TLS)
  log   - local-dev sink: messages written to MAIL_DIR (default storage/mail).
          NEVER use in production - reset links would land on disk.
  none  - default when nothing configured: mail features report unavailable
          (forgot-password returns 503; notifications stay in-app only).
Configured means: MAIL_BACKEND explicit, or SMTP_HOST set (-> smtp).
"""
import os
import smtplib
import uuid
from email.message import EmailMessage
from pathlib import Path


def _env(name, default=None):
    return os.environ.get(name) or default


def mail_backend() -> str:
    b = _env("MAIL_BACKEND")
    if b:
        return b.lower()
    return "smtp" if _env("SMTP_HOST") else "none"


def mail_configured() -> bool:
    return mail_backend() in ("smtp", "log")


def mail_dir() -> Path:
    return Path(_env("MAIL_DIR", "storage/mail"))


def send_mail(to: str, subject: str, body: str) -> dict:
    """Never raises. Returns {ok, backend, reason?}."""
    backend = mail_backend()
    if not to:
        return {"ok": False, "backend": backend, "reason": "no recipient"}
    if backend == "none":
        return {"ok": False, "backend": backend, "reason": "mail not configured"}
    frm = _env("MAIL_FROM", "no-reply@labguide.local")
    try:
        if backend == "log":
            d = mail_dir()
            d.mkdir(parents=True, exist_ok=True)
            p = d / f"{uuid.uuid4().hex}.txt"
            p.write_text(f"To: {to}\nFrom: {frm}\nSubject: {subject}\n\n{body}\n", encoding="utf-8")
            return {"ok": True, "backend": backend, "path": str(p)}
        if backend == "smtp":
            host = _env("SMTP_HOST")
            if not host:
                return {"ok": False, "backend": backend, "reason": "SMTP_HOST not set"}
            msg = EmailMessage()
            msg["To"], msg["From"], msg["Subject"] = to, frm, subject
            msg.set_content(body)
            port = int(_env("SMTP_PORT", "587"))
            with smtplib.SMTP(host, port, timeout=15) as s:
                if _env("SMTP_TLS", "1") == "1":
                    s.starttls()
                if _env("SMTP_USERNAME"):
                    s.login(_env("SMTP_USERNAME"), _env("SMTP_PASSWORD", ""))
                s.send_message(msg)
            return {"ok": True, "backend": backend}
        return {"ok": False, "backend": backend, "reason": f"unknown MAIL_BACKEND {backend!r}"}
    except Exception as e:
        return {"ok": False, "backend": backend, "reason": f"{type(e).__name__}: {e}"[:200]}
