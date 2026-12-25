"""Completion-work tests: PDF ingestion, mail + password reset (later
sections extend this file)."""
import re

import pytest

from app import mail as mailer
from app.db import SessionLocal
from app.models import User
from app.services import extract_pdf_text, notify


def _minimal_pdf(text: str) -> bytes:
    """One-page PDF with a real text layer (pypdf rebuilds xref if needed)."""
    stream = f"BT /F1 24 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n").encode()
    return bytes(out)


def test_extract_pdf_text():
    text = extract_pdf_text(_minimal_pdf("Autoclave safety checklist"))
    assert "Autoclave safety checklist" in text


def test_extract_pdf_text_garbage_raises():
    with pytest.raises(ValueError):
        extract_pdf_text(b"this is not a pdf at all")


def test_pdf_upload_searchable(client, token, admin_token):
    h = {"Authorization": f"Bearer {admin_token}"}
    pdf = _minimal_pdf("Zorblax calibration procedure seven")
    r = client.post("/api/admin/knowledge/upload", headers=h,
                    data={"title": "Zorblax SOP"},
                    files={"file": ("zorblax.pdf", pdf, "application/pdf")})
    assert r.status_code == 200, r.text
    assert r.json()["chunks_indexed"] >= 1
    s = client.get("/api/knowledge/search?q=Zorblax+calibration", headers={"Authorization": f"Bearer {token}"})
    assert s.status_code == 200
    titles = [c.get("title") or c.get("source_title") or "" for c in s.json().get("results", s.json() if isinstance(s.json(), list) else [])]
    assert any("Zorblax" in t for t in titles) or "Zorblax" in s.text


def test_upload_rejects_unsupported_and_empty_pdf(client, admin_token):
    h = {"Authorization": f"Bearer {admin_token}"}
    r = client.post("/api/admin/knowledge/upload", headers=h,
                    files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 415
    r2 = client.post("/api/admin/knowledge/upload", headers=h,
                     files={"file": ("bad.pdf", b"not a pdf", "application/pdf")})
    assert r2.status_code == 422


# ---------------------------------------------------------------- mail + reset
def test_mail_backend_none_by_default(monkeypatch):
    monkeypatch.delenv("MAIL_BACKEND", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert mailer.mail_backend() == "none"
    assert mailer.mail_configured() is False
    assert mailer.send_mail("a@b.c", "s", "body")["ok"] is False


def test_forgot_password_503_when_mail_unconfigured(client, monkeypatch):
    monkeypatch.delenv("MAIL_BACKEND", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    r = client.post("/api/auth/forgot-password", json={"email": "student@labguide.local"})
    assert r.status_code == 503


def test_password_reset_flow_and_token_single_use(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MAIL_BACKEND", "log")
    monkeypatch.setenv("MAIL_DIR", str(tmp_path / "mail"))
    # register a throwaway user so seeded demo password is untouched
    email = "reset-me@labguide.local"
    r = client.post("/api/auth/register", json={"email": email, "password": "oldpass123", "full_name": "Reset Me"})
    assert r.status_code == 200, r.text
    old_refresh = r.json()["refresh_token"]
    # request reset (generic response, no enumeration)
    r2 = client.post("/api/auth/forgot-password", json={"email": email})
    assert r2.status_code == 200 and r2.json()["ok"] is True
    r_unknown = client.post("/api/auth/forgot-password", json={"email": "ghost@labguide.local"})
    assert r_unknown.status_code == 200 and r_unknown.json()["ok"] is True
    # token arrives via the log mail sink (local dev backend)
    mails = list((tmp_path / "mail").glob("*.txt"))
    assert len(mails) == 1
    m = re.search(r"/reset-password\?token=([A-Za-z0-9_\-]+)", mails[0].read_text(encoding="utf-8"))
    assert m, mails[0].read_text(encoding="utf-8")
    tok = m.group(1)
    # wrong/short password rejected; good reset works once
    assert client.post("/api/auth/reset-password", json={"token": tok, "new_password": "short"}).status_code == 422
    ok = client.post("/api/auth/reset-password", json={"token": tok, "new_password": "newpass456"})
    assert ok.status_code == 200, ok.text
    assert client.post("/api/auth/reset-password", json={"token": tok, "new_password": "another789"}).status_code == 401
    # old refresh token revoked; old password dead; new password works
    assert client.post("/api/auth/refresh", json={"refresh_token": old_refresh}).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": "oldpass123"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": "newpass456"}).status_code == 200


def test_notify_emails_when_configured(tmp_path, monkeypatch):
    monkeypatch.setenv("MAIL_BACKEND", "log")
    monkeypatch.setenv("MAIL_DIR", str(tmp_path / "mail2"))
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.email == "student@labguide.local").first()
        notify(db, [u.id], "Lesson ready", "Your lesson is ready.", link="/videos/x", kind="video_ready")
        db.commit()
    finally:
        db.close()
    mails = list((tmp_path / "mail2").glob("*.txt"))
    assert len(mails) == 1
    body = mails[0].read_text(encoding="utf-8")
    assert "Lesson ready" in body and "/videos/x" in body


# ---------------------------------------------------------------- celery path
def test_celery_eager_path_completes_job(monkeypatch):
    """USE_CELERY=1 with an eager (no-broker) Celery app runs the same job
    runner to completion - verified without a Redis server in this sandbox."""
    celery_mod = pytest.importorskip("celery")
    from app import jobs
    from app.models import Video, VideoGenerationJob
    from app.services import create_generation_job

    app = celery_mod.Celery("labguide-test", broker="memory://", backend="cache+memory://")
    app.conf.task_always_eager = True
    app.conf.task_eager_propagates = True
    monkeypatch.setattr(jobs, "celery_app", lambda: app)
    monkeypatch.setenv("USE_CELERY", "1")

    db = SessionLocal()
    try:
        # an existing active lesson -> worker must finish via the serve path
        existing = db.query(Video).filter(Video.status == "active").first()
        assert existing is not None
        job = create_generation_job(db, None, existing.equipment_id, existing.experiment_id,
                                    existing.language, existing.version_type or "standard")
        backend_used = jobs.enqueue_generation(str(job.id), None, str(existing.equipment_id),
                                               str(existing.experiment_id) if existing.experiment_id else None,
                                               existing.language, existing.version_type or "standard")
        assert backend_used == "celery"
        db.refresh(job)
        assert job.status == "completed", job.error
        vid = str(job.id)
    finally:
        j = db.query(VideoGenerationJob).filter(VideoGenerationJob.id == vid).first()
        if j:
            db.delete(j); db.commit()
        db.close()


# ---------------------------------------------------------------- deployment shape
def test_compose_and_dockerfiles_consistent():
    yaml = pytest.importorskip("yaml")
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    compose = yaml.safe_load((root / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose.get("services", {})
    assert {"api", "web", "db", "redis", "minio"} <= set(services)
    env = services["api"].get("environment", {})
    if isinstance(env, dict):
        api_env = " ".join(f"{k}={v}" for k, v in env.items())
    else:
        api_env = " ".join(str(x) for x in env)
    assert "postgresql" in api_env and "DATABASE_URL" in api_env
    for rel in ("backend/Dockerfile", "frontend/Dockerfile", "backend/migrations/001_pgvector.sql"):
        assert (root / rel).exists(), rel


def test_app_imports_with_postgres_url():
    """Engine creation is lazy: importing with a Postgres DATABASE_URL must not
    connect (the Docker-host run is the remaining verification, docs/08)."""
    import importlib.util
    import os
    import subprocess
    import sys
    if importlib.util.find_spec("psycopg") is None and importlib.util.find_spec("psycopg2") is None:
        pytest.skip("Postgres driver not installed (requirements-optional.txt: psycopg[binary])")
    env = dict(os.environ)
    env["DATABASE_URL"] = "postgresql://labguide:pw@localhost:5432/labguide"
    env["JWT_SECRET"] = "test-secret-long-enough-for-hs256-tests"
    r = subprocess.run([sys.executable, "-c", "import app.main; print('import-ok')"],
                       cwd=str(__import__('pathlib').Path(__file__).resolve().parents[1]),
                       env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-1500:]
    assert "import-ok" in r.stdout


# ---------------------------------------------------------------- OIDC SSO
def _mock_idp(monkeypatch):
    """Stub discovery/JWKS/token-exchange with a real RSA keypair."""
    import jwt as pyjwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    from app import oidc

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv_pem = key.private_bytes(
        encoding=__import__("cryptography.hazmat.primitives.serialization", fromlist=["x"]).Encoding.PEM,
        format=__import__("cryptography.hazmat.primitives.serialization", fromlist=["x"]).PrivateFormat.PKCS8,
        encryption_algorithm=__import__("cryptography.hazmat.primitives.serialization", fromlist=["x"]).NoEncryption())
    jwk = pyjwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwk["kid"] = "test-key-1"
    holder = {"nonce": None, "claims": {}}

    def sign_id_token():
        import time as _t
        now = int(_t.time())
        claims = {"iss": "https://idp.example.edu", "aud": "labguide", "iat": now,
                  "exp": now + 300, "nonce": holder["nonce"], **holder["claims"]}
        return pyjwt.encode(claims, priv_pem, algorithm="RS256", headers={"kid": "test-key-1"})

    monkeypatch.setattr(oidc, "fetch_discovery", lambda issuer: {
        "authorization_endpoint": "https://idp.example.edu/authorize",
        "token_endpoint": "https://idp.example.edu/token",
        "jwks_uri": "https://idp.example.edu/jwks"})
    monkeypatch.setattr(oidc, "fetch_jwks", lambda uri: {"keys": [jwk]})
    monkeypatch.setattr(oidc, "exchange_code", lambda te, code, ru: {"id_token": sign_id_token()})
    return holder


def _oidc_env(monkeypatch, **extra):
    monkeypatch.setenv("OIDC_ISSUER", "https://idp.example.edu")
    monkeypatch.setenv("OIDC_CLIENT_ID", "labguide")
    monkeypatch.setenv("OIDC_CLIENT_SECRET", "s3cret")
    monkeypatch.setenv("FRONTEND_URL", "http://frontend.test")
    monkeypatch.delenv("OIDC_ADMIN_GROUP", raising=False)
    for k, v in extra.items():
        monkeypatch.setenv(k, v)


def test_oidc_disabled_by_default(client, monkeypatch):
    for v in ("OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET"):
        monkeypatch.delenv(v, raising=False)
    r = client.get("/api/auth/oidc/status")
    assert r.json()["enabled"] is False
    assert client.get("/api/auth/oidc/login", follow_redirects=False).status_code == 503


def test_oidc_login_callback_creates_user(client, monkeypatch):
    from urllib.parse import parse_qs, urlparse
    from app import oidc
    holder = _mock_idp(monkeypatch)
    _oidc_env(monkeypatch)
    assert client.get("/api/auth/oidc/status").json()["enabled"] is True
    r = client.get("/api/auth/oidc/login", follow_redirects=False)
    assert r.status_code == 302
    loc = r.headers["location"]
    assert loc.startswith("https://idp.example.edu/authorize?")
    qs = parse_qs(urlparse(loc).query)
    state = qs["state"][0]
    holder["nonce"] = oidc.decode_state(state)["nonce"]
    holder["claims"] = {"email": "Sso.Student@uni.edu", "name": "SSO Student"}
    cb = client.get(f"/api/auth/oidc/callback?code=abc&state={state}", follow_redirects=False)
    assert cb.status_code == 302, cb.text
    loc2 = cb.headers["location"]
    assert loc2.startswith("http://frontend.test/login#access_token=")
    token = parse_qs(urlparse(loc2).fragment)["access_token"][0]
    me = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "sso.student@uni.edu"
    assert "student" in me.json()["roles"]


def test_oidc_admin_group_mapping_and_bad_state(client, monkeypatch):
    from urllib.parse import parse_qs, urlparse
    from app import oidc
    holder = _mock_idp(monkeypatch)
    _oidc_env(monkeypatch, OIDC_ADMIN_GROUP="labguide-admins")
    # bad state -> friendly redirect error, no session
    bad = client.get("/api/auth/oidc/callback?code=x&state=garbage", follow_redirects=False)
    assert bad.status_code == 302 and "oidc_error=" in bad.headers["location"]
    # admin group claim -> platform_admin
    r = client.get("/api/auth/oidc/login", follow_redirects=False)
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    holder["nonce"] = oidc.decode_state(state)["nonce"]
    holder["claims"] = {"email": "boss@uni.edu", "groups": ["labguide-admins"]}
    cb = client.get(f"/api/auth/oidc/callback?code=abc&state={state}", follow_redirects=False)
    assert cb.status_code == 302
    token = parse_qs(urlparse(cb.headers["location"]).fragment)["access_token"][0]
    me = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert "platform_admin" in me.json()["roles"]
