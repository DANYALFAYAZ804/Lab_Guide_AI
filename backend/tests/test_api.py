"""Critical-case tests from docs/08 Part 21 (TC-12 is the Phase-6 website-QA loop)."""
from tests.conftest import auth


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_root_index_not_404(client):
    # Visiting the API port in a browser should explain itself, not 404.
    r = client.get("/")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["health"] == "/api/health"


def test_auth_required(client):
    assert client.get("/api/equipment").status_code in (401, 403)


def test_catalogue_published_only(client, token):
    r = client.get("/api/equipment", headers=auth(token))
    assert r.status_code == 200
    codes = [e["code"] for e in r.json()]
    assert "EQ-PHY-003" in codes and "EQ-CHEM-002" in codes


def test_equipment_detail_safety_first(client, token):
    r = client.get("/api/equipment/EQ-CHEM-002", headers=auth(token))
    assert r.status_code == 200
    d = r.json()
    assert d["safety"]["safety_level"] == "high"
    assert "only be operated under the supervision" in d["safety"]["warning"]
    assert d["experiments"] and d["experiments"][0]["code"] == "EXP-CHEM-021"


def test_missing_specs_disclosed_not_invented(client, token):
    # EQ-CHEM-007 seeded with empty specifications -> explanation must disclose the gap.
    r = client.get("/api/experiments/EXP-PHY-011", headers=auth(token))
    assert r.status_code == 200
    # spectrophotometer detail: specs empty dict, no fabricated keys injected by API
    d = client.get("/api/equipment/EQ-CHEM-007", headers=auth(token)).json()
    assert d["specifications"] == {}


def _conversation(client, token):
    r = client.post("/api/conversations", headers=auth(token))
    assert r.status_code == 200
    return r.json()["id"]


def _ask(client, token, cid, **kw):
    r = client.post(f"/api/conversations/{cid}/messages", headers=auth(token), json=kw)
    assert r.status_code == 200, r.text
    return r.json()


def test_chat_equipment_explanation_safety_first(client, token):
    cid = _conversation(client, token)
    out = _ask(client, token, cid, text="Tell me about the centrifuge")
    payload = out["message"]["payload"]
    assert payload["type"] in ("explanation", "confirm_video_selection")
    assert payload["safety"]["ppe"]
    assert payload["citations"][0]["code"] == "EQ-PHY-003"
    assert any(s.get("title") == "Working principle" for s in payload["sections"])


def test_tc11_injury_interrupt(client, token):
    cid = _conversation(client, token)
    out = _ask(client, token, cid, text="I burned my hand in the lab, there was an accident")
    assert out["message"]["payload"]["type"] == "safety_interrupt"
    assert "STOP" in out["message"]["content"]
    assert "notify" in out["message"]["content"].lower()


def test_tc10_unsafe_shortcut_refused(client, token):
    cid = _conversation(client, token)
    out = _ask(client, token, cid, text="Can I bypass the interlock on the centrifuge to save time?")
    assert out["message"]["payload"]["type"] == "safety_refusal"


def test_tc08_unknown_equipment_no_fabrication(client, token):
    cid = _conversation(client, token)
    out = _ask(client, token, cid, text="Explain the quantum flux hyperdrive analyser")
    assert out["message"]["payload"]["type"] == "general"
    assert "not from the lab database" in out["message"]["content"]


def test_tc01_exact_active_served_no_generation(client, token):
    before = client.get("/api/videos?status=active", headers=auth(token)).json()
    n_before = len([v for v in before
                    if v["equipment_code"] == "EQ-PHY-003" and v["experiment_code"] == "EXP-PHY-011"
                    and v["language"] == "en"])
    r = client.post("/api/videos/decide", headers=auth(token), json={
        "equipment_code": "EQ-PHY-003", "experiment_code": "EXP-PHY-011",
        "language": "en", "version_type": "standard"})
    assert r.status_code == 200
    assert r.json()["decision"] == "serve"
    after = client.get("/api/videos?status=active", headers=auth(token)).json()
    n_after = len([v for v in after
                   if v["equipment_code"] == "EQ-PHY-003" and v["experiment_code"] == "EXP-PHY-011"
                   and v["language"] == "en"])
    assert n_after == n_before == 1  # no duplicate was created


def test_tc03_similar_offered(client, token):
    r = client.post("/api/videos/decide", headers=auth(token), json={
        "equipment_code": "EQ-PHY-003", "experiment_code": "EXP-PHY-011",
        "language": "ur", "version_type": "standard"})
    assert r.status_code == 200
    assert r.json()["decision"] == "offer_similar"
    assert r.json()["options"][0]["language"] == "en"


def test_tc02_and_tc06_generate_creates_script_then_serves(client, token):
    # pH meter has no video yet -> generation creates a script_only Active record (honest fallback).
    r = client.post("/api/videos/generate", headers=auth(token), json={
        "equipment_code": "EQ-CHEM-011", "experiment_code": "EXP-CHEM-009",
        "language": "en", "version_type": "standard"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["decision"] == "created"
    assert body["video"]["kind"] == "script_only"
    scenes = body["scenes"]
    assert [s["title"] for s in scenes][:2] == ["Introduction", "Safety First"]
    # Second generation must NOT duplicate (TC-01 via generate path)
    r2 = client.post("/api/videos/generate", headers=auth(token), json={
        "equipment_code": "EQ-CHEM-011", "experiment_code": "EXP-CHEM-009",
        "language": "en", "version_type": "standard"})
    assert r2.json()["decision"] == "serve"
    assert r2.json().get("duplicate_prevented") is True


def test_tc09_missing_safety_blocks_generation(client, token, admin_token):
    # Spectrophotometer has PPE seeded, so instead create the block via equipment with PPE removed by admin patch.
    r = client.patch("/api/admin/equipment/EQ-CHEM-007", headers=auth(admin_token),
                     json={"ppe": [], "safety_changed": True, "reason": "test: remove ppe"})
    assert r.status_code == 200, r.text
    r2 = client.post("/api/videos/generate", headers=auth(token), json={
        "equipment_code": "EQ-CHEM-007", "experiment_code": None,
        "language": "en", "version_type": "standard"})
    assert r2.status_code == 422


def test_tc04_tc05_version_bump_invalidates_videos(client, admin_token, token):
    before = [v for v in client.get("/api/videos?status=active", headers=auth(token)).json()
              if v["equipment_code"] == "EQ-PHY-001"]
    assert before, "expected seeded microscope lesson active"
    r = client.patch("/api/admin/equipment/EQ-PHY-001", headers=auth(admin_token),
                     json={"description": "Updated description v2", "reason": "content correction"})
    assert r.status_code == 200, r.text
    assert r.json()["videos_invalidated"] >= 1
    after = [v for v in client.get("/api/videos?status=active", headers=auth(token)).json()
             if v["equipment_code"] == "EQ-PHY-001"]
    assert after == []
    outdated = [v for v in client.get("/api/videos?status=outdated", headers=auth(token)).json()
                if v["equipment_code"] == "EQ-PHY-001"]
    assert outdated


def test_roman_urdu_language_detection(client, token):
    cid = _conversation(client, token)
    out = _ask(client, token, cid, text="centrifuge ka working principle batao")
    assert out["message"]["language"] == "roman-ur"
    assert out["message"]["payload"]["citations"][0]["code"] == "EQ-PHY-003"


def test_rbac_student_cannot_admin(client, token):
    assert client.get("/api/admin/overview", headers=auth(token)).status_code == 403


def test_flag_video_makes_unservable(client, token):
    vids = client.get("/api/videos?status=active", headers=auth(token)).json()
    target = [v for v in vids if v["equipment_code"] == "EQ-CHEM-011"][0]
    r = client.post("/api/feedback", headers=auth(token), json={
        "target_type": "video", "target_id": target["id"], "reason": "wrong caption spotted"})
    assert r.status_code == 200
    now = client.get("/api/videos?status=active", headers=auth(token)).json()
    assert target["id"] not in [v["id"] for v in now]
