"""Route-A MP4 renderer + signed playback tests (docs/11).

The end-to-end render test uses a TEST-ONLY fake TTS that synthesizes a tone
of narration-like duration via ffmpeg. That verifies the slide/ffmpeg/
loudnorm/concat/VTT pipeline honestly; real neural voices still require the
ENABLE_EDGE_TTS pilot gate (providers.tts_status)."""
import re
import subprocess

import pytest

from app import providers, rendering, services
from app.db import SessionLocal
from app.models import Equipment, Video, VideoScript, VideoStatusHistory, VideoSubtitle


def _ffmpeg():
    return providers.ffmpeg_path()


def _fake_tts(text, language, out_path):
    """Test TTS: tone whose length approximates speaking the text."""
    words = max(1, len((text or "").split()))
    dur = min(6.0, max(1.5, words * 0.35))
    r = subprocess.run([_ffmpeg(), "-y", "-f", "lavfi",
                        "-i", f"sine=frequency=440:sample_rate=44100",
                        "-t", f"{dur:.2f}", "-c:a", "libmp3lame", "-b:a", "64k",
                        str(out_path)], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        return {"ok": False, "reason": (r.stderr or "")[-300:]}
    return {"ok": True, "path": out_path, "voice": "test-tone"}


SCENES = [
    {"scene": 1, "title": "Safety first", "duration": "0:30",
     "visual": "PPE on the bench", "narration": "Wear your lab coat gloves and goggles before you touch anything on this bench today.",
     "on_screen_text": "Lab coat · gloves · goggles", "safety_callout": "Never work without eye protection."},
    {"scene": 2, "title": "Meet the equipment", "duration": "0:30",
     "visual": "Front view", "narration": "This is the equipment. Point out each labelled part before switching it on.",
     "on_screen_text": "Labelled parts", "safety_callout": ""},
]


@pytest.mark.skipif(_ffmpeg() is None or rendering.Image is None,
                    reason="ffmpeg/Pillow not installed (requirements-optional.txt)")
def test_render_lesson_end_to_end(tmp_path):
    out = tmp_path / "lesson.mp4"
    res = rendering.render_lesson(SCENES, "en", tmp_path / "work", out,
                                  tts_fn=_fake_tts, assume_tts_ready=True,
                                  components=[{"name": "Beaker"}, {"name": "Burner"}])
    assert res["ok"], res.get("reason")
    assert out.exists() and out.stat().st_size > 10_000
    assert res["duration_seconds"] >= 3
    # VTT cues must be timed from actual segments: 2 cues, cue2 starts ~= cue1 end.
    cues = re.findall(r"(\d\d:\d\d:\d\d\.\d{3}) --> (\d\d:\d\d:\d\d\.\d{3})", res["vtt"])
    assert len(cues) == 2
    assert cues[1][0] == cues[0][1]
    assert res["duration_seconds"] >= 1  # rendered duration recorded


def test_render_unavailable_without_verified_tts(monkeypatch):
    monkeypatch.setenv("ENABLE_EDGE_TTS", "0")
    def _no(tts_text, language, out_path):
        return {"ok": False, "reason": "should not be called"}
    res = rendering.render_lesson(SCENES, "en", "/tmp/lg-nope", "/tmp/lg-nope/out.mp4",
                                  tts_fn=_no, assume_tts_ready=False)
    assert res["ok"] is False  # honest unavailable, never a silent slideshow


def test_build_vtt_uses_actual_durations():
    vtt = rendering.build_vtt(SCENES, [0.0, 12.5], [12.5, 9.0], "en", total=21.5)
    cues = re.findall(r"(\d\d:\d\d:\d\d\.\d{3}) --> (\d\d:\d\d:\d\d\.\d{3})", vtt)
    assert cues[0] == ("00:00:00.000", "00:00:12.500")
    assert cues[1][0] == "00:00:12.500"


def test_generation_records_rendered_video(monkeypatch, client, token):
    """When the renderer succeeds, generation persists kind=video + file_ref."""
    fake = {"ok": True, "path": "videos/fakeid/lesson.mp4", "duration_seconds": 42,
            "vtt": "WEBVTT\n\n00:00:00.000 --> 00:00:42.000\n[x] y\n",
            "provider": "internal-render-v1 (test)"}
    monkeypatch.setattr(services, "try_render_lesson",
                        lambda scenes, language, components=None: fake)
    db = SessionLocal()
    try:
        eq = db.query(Equipment).order_by(Equipment.code).first()
        res = services.run_generation_core(db, None, eq.id, None, "roman-ur")
        assert res["decision"] == "created", res
        assert res["video"]["kind"] == "video"
        assert res["video"]["has_file"] is True
        assert res["video"]["duration_seconds"] == 42
        assert res["render"]["ok"] is True
        vid = res["video"]["id"]
    finally:
        # clean up so other tests' duplicate-prevention expectations are unaffected
        v = db.query(Video).filter(Video.id == vid).first() if 'vid' in dir() else None
        if v:
            db.query(VideoSubtitle).filter(VideoSubtitle.video_id == v.id).delete()
            db.query(VideoStatusHistory).filter(VideoStatusHistory.video_id == v.id).delete()
            sid = v.script_id
            db.delete(v)
            db.query(VideoScript).filter(VideoScript.id == sid).delete()
            db.commit()
        db.close()


def test_playback_endpoints_require_auth_or_signed_token(client, token, tmp_path, monkeypatch):
    monkeypatch.setattr(providers, "STORAGE_DIR", str(tmp_path))
    rel = "videos/pbtest/lesson.mp4"
    target = tmp_path / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"x" * 64)
    db = SessionLocal()
    v = None
    try:
        # unique constraint is (equipment_id, language, version_type): pick a free combo
        eq = None
        for cand in db.query(Equipment).all():
            if not db.query(Video).filter(Video.equipment_id == cand.id,
                                          Video.language == "ur",
                                          Video.version_type == "deep-dive").first():
                eq = cand
                break
        assert eq is not None
        v = Video(equipment_id=eq.id, experiment_id=None, language="ur",
                  version_type="deep-dive", kind="video", status="active",
                  file_ref=rel, provider="internal-render-v1 (test)", duration_seconds=5)
        db.add(v); db.commit(); db.refresh(v)
        vid = str(v.id)
        h = {"Authorization": f"Bearer {token}"}
        # no credentials -> 401 on the file itself
        assert client.get(f"/api/videos/{vid}/file").status_code == 401
        # bad token -> 401
        assert client.get(f"/api/videos/{vid}/file?token=nope").status_code == 401
        # signed URL flow
        r = client.get(f"/api/videos/{vid}/playback-url", headers=h)
        assert r.status_code == 200, r.text
        url = r.json()["url"]
        r2 = client.get(url)  # browser <video> style: token only, no header
        assert r2.status_code == 200
        assert r2.headers["content-type"].startswith("video/mp4")
        # script_only lessons have no playback file
        r3 = client.get(f"/api/videos/{vid}/playback-url", headers=h)
        assert r3.status_code == 200  # still video kind here
    finally:
        if v:
            db.query(VideoStatusHistory).filter(VideoStatusHistory.video_id == v.id).delete()
            db.delete(v); db.commit()
        db.close()


def test_try_render_lesson_never_raises(monkeypatch):
    """Live-observed on Windows: a renderer-environment failure escaping
    try_render_lesson turned generation into HTTP 500. The wrapper must
    degrade to {ok: False, reason: 'renderer error ...'} instead."""
    def boom(*a, **k):
        raise RuntimeError("ffmpeg binary exploded")
    monkeypatch.setattr(providers, "render_status", boom)
    monkeypatch.setattr(rendering.traceback, "print_exc", lambda: None)
    res = rendering.try_render_lesson(SCENES, "en")
    assert res["ok"] is False
    assert "renderer error" in res["reason"] and "ffmpeg binary exploded" in res["reason"]
