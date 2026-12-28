"""LLM any-topic video generation tests (docs/13). The LLM and renderer are
faked; persistence, guardrails, duplicate prevention and labelling are real."""
import pytest

from app import providers, services
from app.db import SessionLocal
from app.models import Equipment, Video, VideoScript, VideoStatusHistory, VideoSubtitle
from app.services import _topic_from_text, create_topic_video, validate_topic_scenes


@pytest.fixture(autouse=True)
def _db_ready(client):
    """Ensure the session DB is created+seeded before direct-service tests."""
    return client


def _fake_scenes():
    titles = ["Safety First", "Introduction", "Overview of Parts", "Working Principle",
              "General Walkthrough", "Common Mistakes", "Summary", "Review Questions"]
    return [{"scene": i + 1, "title": t, "duration": "30-60 seconds", "visual": "bench scene",
             "narration": ("This is a general educational explanation with safe, generic guidance "
                           "and no invented specifications. ") * 3,
             "on_screen_text": "Key point", "safety_callout": "Wear appropriate PPE and follow your SOP.",
             "transition": "fade", "production_notes": "stills"} for i, t in enumerate(titles)]


def _fake_llm_ok(topic, language, version_type):
    return {"ok": True, "scenes": _fake_scenes(), "model": "fake-llm-1"}


def _no_render(scenes, language, components=None):
    return {"ok": False, "reason": "renderer unavailable in test"}


def _cleanup_videos(db, equipment_id, delete_equipment=False):
    for v in db.query(Video).filter(Video.equipment_id == equipment_id).all():
        db.query(VideoSubtitle).filter(VideoSubtitle.video_id == v.id).delete()
        db.query(VideoStatusHistory).filter(VideoStatusHistory.video_id == v.id).delete()
        sid = v.script_id
        db.delete(v)
        if sid:
            db.query(VideoScript).filter(VideoScript.id == sid).delete()
    if delete_equipment:
        eq = db.query(Equipment).filter(Equipment.id == equipment_id).first()
        if eq:
            db.delete(eq)
    db.commit()


def _clear_llm_env(monkeypatch):
    for v in ("LLM_API_KEY", "LLM_MODEL", "LLM_ENABLED", "LLM_VERIFIED", "LLM_BASE_URL"):
        monkeypatch.delenv(v, raising=False)


def test_topic_from_text_variants():
    assert _topic_from_text("make a video on centrifuge") == "centrifuge"
    assert _topic_from_text("Please create a lesson about titration") == "titration"
    assert _topic_from_text("video chahiye: burette") == "burette"
    assert _topic_from_text("spectrophotometer video") == "spectrophotometer"
    assert _topic_from_text("وسکیمیٹر پر ویڈیو بناؤ") == "وسکیمیٹر پر ویڈیو بناؤ"


def test_validate_topic_scenes_rules():
    scenes, problems = validate_topic_scenes(_fake_scenes())
    assert scenes and not problems
    no_safety = _fake_scenes()
    no_safety[0]["title"] = "Welcome"
    _, p2 = validate_topic_scenes(no_safety)
    assert any("safety" in p.lower() for p in p2)
    unsafe = _fake_scenes()
    unsafe[4]["narration"] += " bypass the interlock to save time"
    _, p3 = validate_topic_scenes(unsafe)
    assert any("unsafe" in p.lower() for p in p3)
    _, p4 = validate_topic_scenes([{"title": "x"}] * 3)
    assert p4


def test_create_topic_video_llm_draft_labelled(monkeypatch):
    monkeypatch.setattr(services, "try_render_lesson", _no_render)
    db = SessionLocal()
    stub_id = None
    try:
        res = create_topic_video(db, None, "Zorpcaster 9000", "en", llm_fn=_fake_llm_ok)
        assert res["decision"] == "created", res
        assert res["source"] == "llm_draft"
        v = res["video"]
        assert v["provider"].startswith("llm-draft:fake-llm-1")
        assert v["kind"] == "script_only"  # renderer faked unavailable
        safety_scene = res["scenes"][0]
        assert "not from the approved lab database" in safety_scene["safety_callout"]
        assert "not from the approved lab database" in res["scenes"][-1]["narration"]
        stub = db.query(Equipment).filter(Equipment.id == db.query(Video).filter(Video.id == v["id"]).first().equipment_id).first()
        assert stub.status == "draft" and stub.code.startswith("GEN-")
        stub_id = stub.id
    finally:
        if stub_id:
            _cleanup_videos(db, stub_id, delete_equipment=True)
        db.close()


def test_topic_duplicate_served_without_llm(monkeypatch):
    monkeypatch.setattr(services, "try_render_lesson", _no_render)
    calls = {"n": 0}
    def counting_llm(topic, language, version_type):
        calls["n"] += 1
        return _fake_llm_ok(topic, language, version_type)
    db = SessionLocal()
    stub_id = None
    try:
        r1 = create_topic_video(db, None, "Duplicatronic", "en", llm_fn=counting_llm)
        assert r1["decision"] == "created"
        stub_id = db.query(Video).filter(Video.id == r1["video"]["id"]).first().equipment_id
        r2 = create_topic_video(db, None, "Duplicatronic", "en", llm_fn=counting_llm)
        assert r2["decision"] == "serve" and r2.get("duplicate_prevented") is True
        assert calls["n"] == 1  # LLM not called again
    finally:
        if stub_id:
            _cleanup_videos(db, stub_id, delete_equipment=True)
        db.close()


def test_topic_db_match_delegates_to_approved(monkeypatch):
    monkeypatch.setattr(services, "try_render_lesson", _no_render)
    def boom(*a):
        raise AssertionError("LLM must not be called for DB topics")
    db = SessionLocal()
    eq_id = None
    try:
        pub = db.query(Equipment).filter(Equipment.status == "published").first()
        eq_id = pub.id
        res = create_topic_video(db, None, pub.name_en, "ur", llm_fn=boom)
        assert res["source"] == "approved_db", res
        assert res["decision"] in ("created", "serve")
        if res["decision"] == "created":
            assert "llm-draft" not in res["video"]["provider"]
            created_vid = res["video"]["id"]
    finally:
        # delete ONLY the video this test created (never seeded rows)
        if 'created_vid' in dir():
            v = db.query(Video).filter(Video.id == created_vid).first()
            if v:
                db.query(VideoSubtitle).filter(VideoSubtitle.video_id == v.id).delete()
                db.query(VideoStatusHistory).filter(VideoStatusHistory.video_id == v.id).delete()
                sid = v.script_id
                db.delete(v)
                if sid:
                    db.query(VideoScript).filter(VideoScript.id == sid).delete()
                db.commit()
        db.close()


def test_topic_llm_unavailable_creates_nothing(monkeypatch):
    db = SessionLocal()
    try:
        res = create_topic_video(db, None, "Nonexistentotron", "en",
                                 llm_fn=lambda *a: {"ok": False, "reason": "no LLM_API_KEY set"})
        assert res["decision"] == "llm_unavailable"
        assert not db.query(Equipment).filter(Equipment.name_en == "Nonexistentotron").first()
    finally:
        db.close()


def test_topic_endpoint_503_without_llm(client, token, monkeypatch):
    _clear_llm_env(monkeypatch)
    r = client.post("/api/videos/topic", headers={"Authorization": f"Bearer {token}"},
                    json={"topic": "Mystery equipment", "language": "en"})
    assert r.status_code == 503
    assert "LLM_API_KEY" in r.json()["detail"]


def test_topic_endpoint_happy_path(client, token, monkeypatch):
    monkeypatch.setattr(providers, "llm_draft_scenes", _fake_llm_ok)
    monkeypatch.setattr(services, "try_render_lesson", _no_render)
    db = SessionLocal()
    stub_id = None
    try:
        r = client.post("/api/videos/topic", headers={"Authorization": f"Bearer {token}"},
                        json={"topic": "Endpointron", "language": "roman-ur"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["source"] == "llm_draft" and body["decision"] == "created"
        stub_id = db.query(Video).filter(Video.id == body["video"]["id"]).first().equipment_id
        assert "approved lab database se nahi" in body["scenes"][0]["safety_callout"]
    finally:
        if stub_id:
            _cleanup_videos(db, stub_id, delete_equipment=True)
        db.close()


def test_llm_test_endpoint(client, token, admin_token, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "fake-model")
    monkeypatch.setenv("LLM_ENABLED", "1")
    monkeypatch.setenv("LLM_VERIFIED", "1")
    monkeypatch.setattr(providers, "_llm_chat",
                        lambda system, user, timeout=60, temperature=0.2: {"ok": True, "text": "OK", "model": "fake-model"})
    r = client.post("/api/admin/providers/llm-test", headers={"Authorization": f"Bearer {admin_token}"}, json={})
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["model"] == "fake-model"
    assert "test-key" not in r.text  # key never echoed
    r2 = client.post("/api/admin/providers/llm-test", headers={"Authorization": f"Bearer {token}"}, json={})
    assert r2.status_code == 403


def test_llm_draft_scenes_gate_offline(monkeypatch):
    _clear_llm_env(monkeypatch)
    res = providers.llm_draft_scenes("centrifuge", "en")
    assert res["ok"] is False  # honest gate, no network attempted


def test_llm_chat_404_gives_model_hint(monkeypatch):
    """Live-observed: Google Gemini returns HTTP 404 for retired model ids.
    The error handed to users/admins must say so, not just 'unavailable'."""
    import httpx
    _clear_llm_env(monkeypatch)
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_MODEL", "gemini-2.0-flash")
    monkeypatch.setenv("LLM_ENABLED", "1")
    monkeypatch.setenv("LLM_VERIFIED", "1")
    monkeypatch.setenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")

    def _raise(*a, **k):
        req = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions")
        raise httpx.HTTPStatusError("404 Not Found", request=req, response=httpx.Response(404, request=req))

    monkeypatch.setattr(providers.httpx, "post", _raise)
    monkeypatch.setattr(providers.httpx, "get", lambda *a, **k: httpx.Response(200, json={"data": []}))
    res = providers._llm_chat("s", "u")
    assert res["ok"] is False
    assert "404" in res["reason"] and "model" in res["reason"].lower()


def _llm_env(monkeypatch, model):
    _clear_llm_env(monkeypatch)
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_MODEL", model)
    monkeypatch.setenv("LLM_ENABLED", "1")
    monkeypatch.setenv("LLM_VERIFIED", "1")
    monkeypatch.setenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")


def _resp(status, payload=None, url="https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"):
    import httpx
    req = httpx.Request("POST", url)
    return httpx.Response(status, json=payload or {}, request=req)


def test_llm_auto_model_discovery(monkeypatch):
    import httpx
    _llm_env(monkeypatch, "auto")
    seen = {}
    monkeypatch.setattr(providers.httpx, "get", lambda *a, **k: _resp(200, {"data": [
        {"id": "text-embedding-004"}, {"id": "gemini-3-flash-preview"}, {"id": "gemini-2.5-flash-lite"}]},
        url="https://generativelanguage.googleapis.com/v1beta/openai/models"))
    def _post(url, headers=None, json=None, timeout=None):
        seen["model"] = json["model"]
        return _resp(200, {"choices": [{"message": {"content": "OK"}}]})
    monkeypatch.setattr(providers.httpx, "post", _post)
    res = providers._llm_chat("s", "u")
    assert res["ok"] is True
    assert seen["model"] == "gemini-2.5-flash-lite"  # preferred known id, embedding filtered out


def test_llm_404_retries_with_discovered_model(monkeypatch):
    _llm_env(monkeypatch, "gemini-2.5-flash")  # retired id -> 404 first try
    calls = {"n": 0}
    def _post(url, headers=None, json=None, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return _resp(404, {"error": "model not found"})
        assert json["model"] == "gemini-3-flash-preview"
        return _resp(200, {"choices": [{"message": {"content": "hello"}}]})
    monkeypatch.setattr(providers.httpx, "post", _post)
    monkeypatch.setattr(providers.httpx, "get", lambda *a, **k: _resp(
        200, {"data": [{"id": "gemini-3-flash-preview"}]},
        url="https://generativelanguage.googleapis.com/v1beta/openai/models"))
    res = providers._llm_chat("s", "u")
    assert res["ok"] is True and res["text"] == "hello"
    assert res["model"] == "gemini-3-flash-preview"
    assert "auto-resolved" in res.get("note", "")


def test_llm_404_lists_available_models(monkeypatch):
    _llm_env(monkeypatch, "gemini-2.5-flash")
    monkeypatch.setattr(providers.httpx, "post", lambda *a, **k: _resp(404, {"error": "nope"}))
    monkeypatch.setattr(providers.httpx, "get", lambda *a, **k: _resp(
        200, {"data": [{"id": "gemini-3-flash-preview"}, {"id": "gemini-3-pro-preview"}]},
        url="https://generativelanguage.googleapis.com/v1beta/openai/models"))
    res = providers._llm_chat("s", "u")
    assert res["ok"] is False
    assert "gemini-3-flash-preview" in res["reason"]  # user sees valid ids to pin


def test_llm_ranking_prefers_stable_over_preview(monkeypatch):
    ranked = providers._ranked_models(
        ["gemini-3-flash-preview", "gemini-3-flash-lite", "text-embedding-004", "gemini-3-flash"])
    assert ranked == ["gemini-3-flash-lite", "gemini-3-flash", "gemini-3-flash-preview"]


def test_llm_503_falls_back_to_next_model(monkeypatch):
    """Live-observed: Gemini returns HTTP 503 for overloaded models. The
    lesson must not fail - retry the model once, then move to the next."""
    _llm_env(monkeypatch, "gemini-3-flash-preview")
    monkeypatch.setattr(providers, "_sleep", lambda s: None)
    seen = []
    def _post(url, headers=None, json=None, timeout=None):
        seen.append(json["model"])
        if json["model"] == "gemini-3-flash-preview":
            return _resp(503, {"error": "model overloaded"})
        return _resp(200, {"choices": [{"message": {"content": "hello"}}]})
    monkeypatch.setattr(providers.httpx, "post", _post)
    monkeypatch.setattr(providers.httpx, "get", lambda *a, **k: _resp(
        200, {"data": [{"id": "gemini-2.5-flash-lite"}, {"id": "gemini-3-flash-preview"}]},
        url="https://generativelanguage.googleapis.com/v1beta/openai/models"))
    res = providers._llm_chat("s", "u")
    assert res["ok"] is True and res["text"] == "hello"
    assert res["model"] == "gemini-2.5-flash-lite"
    assert "auto-resolved" in res.get("note", "")
    assert seen == ["gemini-3-flash-preview", "gemini-3-flash-preview", "gemini-2.5-flash-lite"]


def test_llm_503_transient_same_model_recovers(monkeypatch):
    _llm_env(monkeypatch, "auto")
    monkeypatch.setattr(providers, "_sleep", lambda s: None)
    calls = {"n": 0}
    def _post(url, headers=None, json=None, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return _resp(503, {"error": "blip"})
        return _resp(200, {"choices": [{"message": {"content": "OK"}}]})
    monkeypatch.setattr(providers.httpx, "post", _post)
    monkeypatch.setattr(providers.httpx, "get", lambda *a, **k: _resp(
        200, {"data": [{"id": "gemini-2.5-flash-lite"}]},
        url="https://generativelanguage.googleapis.com/v1beta/openai/models"))
    res = providers._llm_chat("s", "u")
    assert res["ok"] is True and res["model"] == "gemini-2.5-flash-lite"
    assert calls["n"] == 2 and not res.get("note")


def test_llm_503_all_models_fail_lists_tried(monkeypatch):
    _llm_env(monkeypatch, "gemini-2.5-flash")
    monkeypatch.setattr(providers, "_sleep", lambda s: None)
    monkeypatch.setattr(providers.httpx, "post", lambda *a, **k: _resp(503, {"error": "down"}))
    monkeypatch.setattr(providers.httpx, "get", lambda *a, **k: _resp(
        200, {"data": [{"id": "gemini-3-flash-preview"}, {"id": "gemini-2.5-flash-lite"}]},
        url="https://generativelanguage.googleapis.com/v1beta/openai/models"))
    res = providers._llm_chat("s", "u")
    assert res["ok"] is False
    assert "503" in res["reason"] and "overloaded" in res["reason"]
    assert "Tried models" in res["reason"]
    for m in ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-3-flash-preview"):
        assert m in res["reason"]


def test_llm_401_does_not_fall_back(monkeypatch):
    """A rejected key fails on every model - surface it immediately, no chain."""
    _llm_env(monkeypatch, "gemini-2.5-flash")
    calls = {"n": 0}
    def _post(url, headers=None, json=None, timeout=None):
        calls["n"] += 1
        return _resp(401, {"error": "bad key"})
    monkeypatch.setattr(providers.httpx, "post", _post)
    monkeypatch.setattr(providers.httpx, "get", lambda *a, **k: _resp(
        200, {"data": [{"id": "gemini-2.5-flash-lite"}]},
        url="https://generativelanguage.googleapis.com/v1beta/openai/models"))
    res = providers._llm_chat("s", "u")
    assert res["ok"] is False and calls["n"] == 1
    assert "API key rejected" in res["reason"]


def test_extract_scenes_tolerant_variants():
    """Live-observed: the LLM answered but not in parseable JSON. The
    extractor must survive the formatting slips models actually make."""
    import json as _json
    scenes = _fake_scenes()
    good = _json.dumps({"scenes": scenes}, ensure_ascii=False)
    # markdown-fenced with prose before/after
    fenced = f"Sure, here is the lesson!\n```json\n{good}\n```\nHope this helps."
    assert providers._extract_scenes(fenced) == scenes
    # bare array root
    assert providers._extract_scenes(_json.dumps(scenes, ensure_ascii=False)) == scenes
    # trailing comma before the closing bracket
    assert providers._extract_scenes(good[:-2] + ",]}") == scenes
    # literal line break inside a string value (invalid strict JSON):
    # parses tolerantly; the newline is preserved in the value
    broken = good.replace("bench scene", "bench\nscene", 1)
    broken_scenes = providers._extract_scenes(broken)
    assert broken_scenes is not None and len(broken_scenes) == 8
    assert broken_scenes[0]["visual"] == "bench\nscene"
    # single-quoted python-dict style reply
    assert providers._extract_scenes(repr({"scenes": scenes})) == scenes
    # truncated mid-string (output limit): complete scenes are salvaged
    partial = ('{"scenes":[' + ",".join(_json.dumps(s, ensure_ascii=False) for s in scenes[:5])
               + ',{"scene":6,"title":"Common Mistakes","narration":"Watch out')
    salvaged = providers._extract_scenes(partial)
    assert salvaged is not None and len(salvaged) == 6
    assert salvaged[0]["title"] == "Safety First"
    # plain prose with no JSON at all
    assert providers._extract_scenes("Sorry, I cannot write that lesson.") is None


def test_llm_draft_scenes_corrective_retry_succeeds(monkeypatch):
    import json as _json
    _llm_env(monkeypatch, "fake-model")
    replies = iter([
        {"ok": True, "text": "Here is your lesson: Boyle's law is about gases... (prose, no JSON)", "model": "m1"},
        {"ok": True, "text": _json.dumps({"scenes": _fake_scenes()}), "model": "m2"},
    ])
    monkeypatch.setattr(providers, "_llm_chat", lambda *a, **k: next(replies))
    res = providers.llm_draft_scenes("Boyle's law apparatus", "en", "short")
    assert res["ok"] is True and len(res["scenes"]) == 8
    assert res["model"] == "m2"  # second (corrected) reply used


def test_llm_draft_scenes_malformed_twice_includes_snippet(monkeypatch):
    _llm_env(monkeypatch, "fake-model")
    monkeypatch.setattr(providers, "_llm_chat",
                        lambda *a, **k: {"ok": True, "text": "SECONDREPLY prose still not json", "model": "m1"})
    res = providers.llm_draft_scenes("Boyle's law apparatus", "ur", "short")
    assert res["ok"] is False
    assert "malformed" in res["reason"] and "SECONDREPLY" in res["reason"]


def test_topic_endpoint_malformed_reason_has_no_env_suffix(client, token, monkeypatch):
    """Configuration guidance must not be appended when the LLM actually
    responded - it sends users off to fix a .env that is already fine."""
    from app import main as main_module
    monkeypatch.setattr(main_module, "create_topic_video",
                        lambda *a, **k: {"decision": "llm_unavailable",
                                         "reason": "LLM returned malformed lesson JSON (no scenes array)"})
    r = client.post("/api/videos/topic", headers={"Authorization": f"Bearer {token}"},
                    json={"topic": "Boyle's law apparatus", "language": "ur", "version_type": "short"})
    assert r.status_code == 503
    detail = r.json()["detail"]
    assert "malformed" in detail
    assert "backend/.env" not in detail and "LLM_API_KEY" not in detail
