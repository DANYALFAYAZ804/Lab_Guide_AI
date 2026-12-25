"""Voice pilot kit tests (docs/12). Network is mocked - no real speech calls;
audio analysis runs on a real ffmpeg-generated tone clip."""
import subprocess

import pytest

from app import providers, voice_pilot


def test_tts_voice_defaults_and_env_override(monkeypatch):
    monkeypatch.delenv("TTS_VOICE_UR", raising=False)
    monkeypatch.delenv("TTS_VOICE_EN", raising=False)
    assert providers.tts_voice_for("ur") == "ur-PK-AsadNeural"
    assert providers.tts_voice_for("en") == "en-US-ChristopherNeural"
    assert providers.tts_voice_for("roman-ur") == "en-US-ChristopherNeural"
    assert providers.tts_voice_for("klingon") == "en-US-ChristopherNeural"  # unknown -> en
    monkeypatch.setenv("TTS_VOICE_UR", "ur-PK-UzmaNeural")
    assert providers.tts_voice_for("ur") == "ur-PK-UzmaNeural"


def test_audition_lines_cover_languages_and_urdu_script():
    langs = {l["id"] for l in voice_pilot.AUDITION_LINES}
    assert langs == {"safety", "measure", "instruct"}
    for lang in ("en", "ur", "roman-ur"):
        assert set(voice_pilot.TEXTS[lang]) == langs
        assert voice_pilot.CANDIDATES[lang]
    # Urdu texts really are Arabic script (the thing being piloted)
    assert any("\u0600" <= ch <= "\u06ff" for ch in voice_pilot.TEXTS["ur"]["safety"])
    # Roman Urdu is honestly labelled as an English-voice read
    assert "no native voice" in voice_pilot.LANG_LABEL["roman-ur"]


def test_preflight_network_blocked(monkeypatch):
    def _boom(addr, timeout=None):
        raise OSError("network unreachable (mocked)")
    monkeypatch.setattr(voice_pilot.socket, "create_connection", _boom)
    pf = voice_pilot.preflight()
    assert pf["network"]["reachable"] is False
    assert pf["ready"] is False
    assert any("cannot reach" in p for p in pf["problems"])


def test_preflight_network_reachable(monkeypatch):
    class _FakeSock:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def settimeout(self, *a): pass
        def sendall(self, data): pass
        def recv(self, n): return b"HTTP/1.1 404 Not Found\r\n"
    class _FakeCtx:
        def wrap_socket(self, raw, server_hostname=None): return _FakeSock()
    monkeypatch.setattr(voice_pilot.socket, "create_connection", lambda addr, timeout=None: _FakeSock())
    monkeypatch.setattr(voice_pilot.ssl, "create_default_context", lambda: _FakeCtx())
    pf = voice_pilot.preflight()
    assert pf["network"]["reachable"] is True


def test_run_pilot_all_connect_failures_exit_2(tmp_path, monkeypatch):
    """Proxy accepts TCP but blocks speech: preflight passes, every clip fails
    to connect -> honest exit code 2 (network blocked), not 0."""
    monkeypatch.setattr(providers, "_edge_synthesize",
                        lambda t, v, p: {"ok": False, "reason": "TTS failed: ClientConnectorError: Cannot connect to host speech.platform.bing.com:443 ssl"})
    ready_pf = {"edge_tts_installed": True, "ffmpeg": "/usr/bin/ffmpeg",
                "network": {"host": "h", "port": 443, "reachable": True, "error": None},
                "production_gate": {"usable": False}, "problems": [], "ready": True,
                "network_blocked": False}
    monkeypatch.setattr(voice_pilot, "preflight", lambda: dict(ready_pf, problems=[], network=dict(ready_pf["network"])))
    report, code = voice_pilot.run_pilot(tmp_path / "pilot", languages=("en",))
    assert code == 2
    assert any("failed to connect" in p for p in report["preflight"]["problems"])


@pytest.mark.skipif(providers.ffmpeg_path() is None, reason="ffmpeg not installed")
def test_analyze_audio_on_tone_clip(tmp_path):
    ff = providers.ffmpeg_path()
    clip = tmp_path / "tone.mp3"
    r = subprocess.run([ff, "-y", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
                        "-t", "2", "-c:a", "libmp3lame", "-b:a", "64k", str(clip)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0
    a = voice_pilot.analyze_audio(clip)
    assert a["duration_s"] and a["duration_s"] > 1.5
    assert a["loudness_lufs"] is not None  # loudnorm print parsed
    assert a["peak_db"] is not None        # volumedetect parsed


@pytest.mark.skipif(providers.ffmpeg_path() is None, reason="ffmpeg not installed")
def test_run_pilot_with_fake_synthesis(tmp_path, monkeypatch):
    ff = providers.ffmpeg_path()

    def fake_synth(text, voice, out_path):
        r = subprocess.run([ff, "-y", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
                            "-t", "1.2", "-c:a", "libmp3lame", "-b:a", "64k", str(out_path)],
                           capture_output=True, text=True, timeout=60)
        return {"ok": r.returncode == 0, "path": out_path, "voice": voice}

    monkeypatch.setattr(providers, "_edge_synthesize", fake_synth)
    ready_pf = {"edge_tts_installed": True, "ffmpeg": ff,
                "network": {"host": "h", "port": 443, "reachable": True, "error": None},
                "production_gate": {"usable": False}, "problems": [], "ready": True,
                "network_blocked": False}
    monkeypatch.setattr(voice_pilot, "preflight", lambda: ready_pf)
    report, code = voice_pilot.run_pilot(tmp_path / "pilot", languages=("en", "ur"))
    assert code == 0
    assert report["clips"] and all(c["ok"] for c in report["clips"])
    assert (tmp_path / "pilot" / "report.md").exists()
    assert (tmp_path / "pilot" / "report.json").exists()
    md = (tmp_path / "pilot" / "report.md").read_text(encoding="utf-8")
    assert "ur-PK-AsadNeural" in md and "en-US-ChristopherNeural" in md
