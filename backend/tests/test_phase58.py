"""Phase 5-8 additions: refresh rotation, SSE, questions, knowledge, jobs,
downloads, notifications, admin users/settings/reports, content CRUD, QA."""
import time

import httpx

from app.db import SessionLocal
from app.models import User
from app.qa import check_page, parse_page, run_audit, verify_finding
from app.models import WebsiteAuditFinding
from tests.conftest import auth


def _login(client, email):
    r = client.post("/api/auth/login", json={"email": email, "password": "student1234"})
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- auth: refresh rotation
def test_refresh_rotation_single_use(client):
    pair = _login(client, "student@labguide.local")
    assert pair.get("refresh_token")
    r = client.post("/api/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    assert r.status_code == 200, r.text
    assert r.json()["refresh_token"] != pair["refresh_token"]
    # Reusing the rotated-out token must fail.
    r2 = client.post("/api/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    assert r2.status_code == 401
    # Refresh token cannot be used as an access token.
    r3 = client.get("/api/equipment", headers=auth(r.json()["refresh_token"]))
    assert r3.status_code == 401


def test_logout_revokes_refresh(client):
    pair = _login(client, "student@labguide.local")
    assert client.post("/api/auth/logout", json={"refresh_token": pair["refresh_token"]}).status_code == 200
    assert client.post("/api/auth/refresh", json={"refresh_token": pair["refresh_token"]}).status_code == 401


# ---------------------------------------------------------------- questions
def test_practice_questions_from_db(client, token):
    r = client.get("/api/equipment/EQ-PHY-003/questions", headers=auth(token))
    assert r.status_code == 200
    qs = r.json()["questions"]
    ppe_q = next(q for q in qs if q["id"] == "ppe")
    assert "Lab coat" in ppe_q["answer"]
    assert any(q["id"] == "principle" for q in qs)
    r2 = client.get("/api/experiments/EXP-PHY-011/questions", headers=auth(token))
    assert r2.status_code == 200
    assert any(q["id"] == "objective" for q in r2.json()["questions"])


# ---------------------------------------------------------------- knowledge
def test_knowledge_search_cited(client, token):
    r = client.get("/api/knowledge/search?q=centrifuge+balance+tubes", headers=auth(token))
    assert r.status_code == 200, r.text
    results = r.json()["results"]
    assert results, "expected indexed chunks"
    assert any(res["source_code"] == "EQ-PHY-003" or res["source_code"] == "EXP-PHY-011" for res in results)
    assert all(res["fusion_score"] > 0 for res in results)


def test_knowledge_upload_and_search(client, admin_token, token):
    files = {"file": ("calibration-note.txt",
                      "Calibrate the pH meter with pH 7 buffer first, then pH 4 buffer. Rinse the electrode with distilled water between buffers.".encode(),
                      "text/plain")}
    r = client.post("/api/admin/knowledge/upload", headers=auth(admin_token),
                    files=files, data={"title": "pH calibration note"})
    assert r.status_code == 200, r.text
    assert r.json()["chunks_indexed"] >= 1
    s = client.get("/api/knowledge/search?q=calibrate+pH+buffer+rinse+electrode", headers=auth(token))
    assert any(res["source_type"] == "document" for res in s.json()["results"])


def test_knowledge_upload_rejects_pdf(client, admin_token):
    # PDFs are accepted now (completion work); a FAKE pdf with no parseable
    # text layer is rejected 422. Valid-PDF ingestion is covered in
    # tests/test_completion.py.
    files = {"file": ("manual.pdf", b"%PDF-fake", "application/pdf")}
    r = client.post("/api/admin/knowledge/upload", headers=auth(admin_token), files=files)
    assert r.status_code == 422


# ---------------------------------------------------------------- jobs + downloads + notifications
def test_async_generation_job_and_notification(client, token):
    r = client.post("/api/jobs/generate", headers=auth(token), json={
        "equipment_code": "EQ-PHY-001", "experiment_code": "EXP-PHY-004",
        "language": "roman-ur", "version_type": "standard"})
    assert r.status_code == 200, r.text
    job_id = r.json()["job_id"]
    deadline = time.time() + 15
    job = {}
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}", headers=auth(token)).json()
        if job["status"] in ("completed", "failed", "script_fallback"):
            break
        time.sleep(0.3)
    assert job["status"] == "completed", job
    assert job["video_id"]
    notes = client.get("/api/notifications", headers=auth(token)).json()
    assert any(n["kind"] == "video_ready" for n in notes)
    nid = next(n["id"] for n in notes if not n["is_read"])
    assert client.post(f"/api/notifications/{nid}/read", headers=auth(token)).status_code == 200


def test_download_script_and_vtt(client, token):
    vids = client.get("/api/videos?status=active&language=en", headers=auth(token)).json()
    vid = next(v for v in vids if v["equipment_code"] == "EQ-PHY-003")
    r = client.get(f"/api/videos/{vid['id']}/script.json", headers=auth(token))
    assert r.status_code == 200
    assert len(r.json()["scenes"]) == 8
    assert r.json()["scenes"][1]["title"] == "Safety First"
    vtt = client.get(f"/api/videos/{vid['id']}/subtitles.vtt", headers=auth(token))
    assert vtt.status_code == 200
    assert vtt.text.startswith("WEBVTT")


# ---------------------------------------------------------------- SSE streaming chat
def test_chat_sse_stream(client, token):
    cid = client.post("/api/conversations", headers=auth(token)).json()["id"]
    with client.stream("POST", f"/api/conversations/{cid}/messages/stream",
                       headers=auth(token), json={"text": "Tell me about the centrifuge"}) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())
    assert "event: token" in body
    assert "event: done" in body
    assert "EQ-PHY-003" in body


# ---------------------------------------------------------------- providers status (honest defaults)
def test_providers_status_defaults(client, token):
    r = client.get("/api/providers/status", headers=auth(token))
    assert r.status_code == 200
    st = r.json()
    assert st["llm"]["usable"] is False  # no key/verification in test env - must not fake it
    assert "tts" in st and "render" in st and "storage" in st


# ---------------------------------------------------------------- admin users/settings/reports
def test_admin_users_settings_reports(client, admin_token, token):
    users = client.get("/api/admin/users", headers=auth(admin_token))
    assert users.status_code == 200
    assert any(u["email"] == "student@labguide.local" for u in users.json())
    assert client.get("/api/admin/users", headers=auth(token)).status_code == 403

    r = client.patch("/api/admin/settings", headers=auth(admin_token),
                     json={"lesson_generation_enabled": True, "institution_name": "Test University"})
    assert r.status_code == 200
    assert client.get("/api/admin/settings", headers=auth(admin_token)).json()["settings"]["institution_name"] == "Test University"
    bad = client.patch("/api/admin/settings", headers=auth(admin_token), json={"secret_key": "x"})
    assert bad.status_code == 422

    rep = client.get("/api/admin/reports", headers=auth(admin_token))
    assert rep.status_code == 200
    body = rep.json()
    assert set(body["videos_by_status"]) == {"active", "outdated", "flagged"}
    assert "estimated_generation_cost_usd" in body


# ---------------------------------------------------------------- content CRUD draft->publish
def test_content_create_publish_flow(client, admin_token, token):
    r = client.post("/api/admin/equipment", headers=auth(admin_token), json={
        "code": "EQ-TEST-001", "name_en": "Test Oscilloscope", "category": "Measurement",
        "laboratory_code": "LAB-PHYS", "description": "Displays voltage waveforms.",
        "working_principle": "An electron beam draws the waveform on a screen.",
        "safety_level": "low", "aliases": ["oscilloscope"],
        "components": [{"name": "Screen", "function": "Shows the waveform", "why_it_matters": "Reading it is the whole point"}],
        "ppe": ["Safety glasses"], "hazards": "Mains voltage inside.", "emergency_notes": "Switch off and notify staff."})
    assert r.status_code == 201, r.text
    # Draft must not be visible to students as published catalogue entry via search list
    listed = client.get("/api/equipment?q=oscilloscope", headers=auth(token)).json()
    assert all(e["code"] != "EQ-TEST-001" for e in listed)
    assert client.post("/api/admin/equipment/EQ-TEST-001/submit-review", headers=auth(admin_token)).status_code == 200
    pub = client.post("/api/admin/equipment/EQ-TEST-001/publish", headers=auth(admin_token))
    assert pub.status_code == 200 and pub.json()["status"] == "published"
    listed2 = client.get("/api/equipment?q=oscilloscope", headers=auth(token)).json()
    assert any(e["code"] == "EQ-TEST-001" for e in listed2)

    er = client.post("/api/admin/experiments", headers=auth(admin_token), json={
        "code": "EXP-TEST-001", "name": "Observe a waveform", "laboratory_code": "LAB-PHYS",
        "objective": "Observe and sketch a sine wave.",
        "materials": ["Oscilloscope", "Signal generator"],
        "steps": [{"title": "Connect", "detail": "Connect generator to input.", "why": "Signal must reach the scope.", "safety_note": "Switch off while connecting."}],
        "equipment_codes": ["EQ-TEST-001"], "estimated_duration_minutes": 20})
    assert er.status_code == 201, er.text
    assert client.post("/api/admin/experiments/EXP-TEST-001/publish", headers=auth(admin_token)).status_code == 200


# ---------------------------------------------------------------- QA pure checks + runner + verify (TC-12 mechanics)
BAD_HTML = "<html><head></head><body><h1>A</h1><h1>B</h1><img src='x.png'><input id='q'></body></html>"
GOOD_HTML = ("<html lang='en'><head><title>LabGuide AI</title>"
             "<meta name='description' content='Lab assistant'>"
             "<meta name='viewport' content='width=device-width, initial-scale=1'></head>"
             "<body><h1>Welcome</h1><label for='q'>Search</label><input id='q'></body></html>")


def test_qa_html_checks():
    bad = parse_page(BAD_HTML)
    assert bad["lang"] is None and bad["title"] == "" and bad["h1_count"] == 2
    assert bad["imgs_without_alt"] == 1 and bad["unlabeled_inputs"] == 1
    good = parse_page(GOOD_HTML)
    assert good["lang"] == "en" and good["unlabeled_inputs"] == 0
    findings = check_page("http://x/", 200, 100, BAD_HTML)
    cats = {f["category"] for f in findings}
    assert "Accessibility" in cats and "SEO and Content" in cats


def _mock_transport(html):
    def handler(request):
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})
    return httpx.MockTransport(handler)


def test_qa_run_and_verify_cycle():
    db = SessionLocal()
    admin = db.query(User).filter(User.email == "admin@labguide.local").first()
    session = run_audit(db, "test://frontend", admin, transport=_mock_transport(BAD_HTML))
    assert session.status == "completed"
    assert session.score_total is not None and 0 <= session.score_total <= 100
    finding = db.query(WebsiteAuditFinding).filter(
        WebsiteAuditFinding.session_id == session.id).first()
    assert finding is not None
    # Verify before a clean rerun -> not passed
    db.expire_all()
    finding = db.query(WebsiteAuditFinding).filter(WebsiteAuditFinding.id == finding.id).first()
    res = verify_finding(db, finding)
    assert res.passed is False
    # Clean rerun -> old finding absent -> verified/resolved (TC-12 mechanics)
    run_audit(db, "test://frontend", admin, transport=_mock_transport(GOOD_HTML))
    db.expire_all()
    finding = db.query(WebsiteAuditFinding).filter(WebsiteAuditFinding.id == finding.id).first()
    res2 = verify_finding(db, finding)
    db.add(res2)
    db.commit()
    assert res2.passed is True
    assert finding.status == "resolved"
    db.close()


def test_qa_endpoints_admin_only(client, token, admin_token):
    assert client.post("/api/admin/qa/run", headers=auth(token), json={"base_url": "test://frontend"}).status_code == 403
    sessions = client.get("/api/admin/qa/sessions", headers=auth(admin_token))
    assert sessions.status_code == 200
    assert len(sessions.json()) >= 1
