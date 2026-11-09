"""Step 7.6: ANALYSIS_MODE=real (app/services/real_analysis.py, transcriber.py) with Whisper and the voice detector STUBBED.

No model is loaded or downloaded. The audio conversion is faked by default (so the tests do not need FFmpeg); a few tests use the
real FFmpeg and are skipped where it is not installed. The scam patterns are read (read-only) from the real scam_patterns
collection. Documents are checked against the real analyses validator. Everything created is removed by the `lab` fixture.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
from contextlib import contextmanager
from pathlib import Path

import pytest
from bson import ObjectId

from app.config import REPO_ROOT, Settings, get_settings
from app.main import app
from app.services import real_analysis, transcriber
from app.services import voice_detector as vd
from app.services.analysis_service import AnalysisFailed
from app.services.transcriber import Transcript
from app.utils import media
from app.utils.db import get_database
from test_analysis_simulation import analyses_count, lab, stored_passes_validator, upload  # noqa: F401  (lab is a pytest fixture)
from test_upload import env, make_wav  # noqa: F401  (env is a pytest fixture)
from test_voice_detector import Stub, write_wav

needs_ffmpeg = pytest.mark.skipif(not media.ffmpeg_available(), reason="ffmpeg is not installed / not on PATH")

HARMLESS = "Hello, this is a normal message about dinner on Friday. Let me know if seven works for you."
SCAM = "Hello, this is the fraud department of your bank. Your account has been compromised. Please tell me your PIN right away."
SECRET_TEXT = "XYZZY-secret-transcript-words"


# ---------------------------------------------------------------- the stubs ----
class FakeWhisper:
    model_name = "stub-whisper"

    def __init__(self, text=HARMLESS, language="en", segments=None, error=None, delay=0.0):
        self.text, self.language, self.error, self.delay = text, language, error, delay
        self.segments = segments if segments is not None else [{"start": 0.0, "end": 4.0, "text": text}]
        self.calls = []
        self.active = 0
        self.max_active = 0
        self._lock = threading.Lock()

    def transcribe(self, wav_path):
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            self.calls.append((Path(wav_path).exists(), Path(wav_path).name))
            if self.delay:
                time.sleep(self.delay)
            if self.error:
                raise self.error
            return Transcript(text=self.text, language=self.language, segments=self.segments)
        finally:
            with self._lock:
                self.active -= 1


class Pipeline:
    """Test controls for the real pipeline: stubs for Whisper, the detector and (optionally) the audio conversion."""

    def __init__(self, monkeypatch):
        self.mp = monkeypatch
        self.temp_folders: list[Path] = []
        self.whisper = FakeWhisper()
        self.detector = Stub([0.05])

    def configure(self, *, text=HARMLESS, language="en", segments=None, p=0.05, whisper_error=None, voice_error=None, delay=0.0):
        self.whisper = FakeWhisper(text, language, segments, whisper_error, delay)
        self.mp.setattr(transcriber, "get_transcriber", lambda settings=None: self.whisper)
        if voice_error is None:
            self.detector = Stub([p])
        else:
            class Crashes(Stub):
                def fake_probability(self, samples):
                    raise voice_error

            self.detector = Crashes([p])
        self.mp.setattr(vd, "get_detector", lambda settings=None: self.detector)

    def fake_conversion(self):
        folders = self.temp_folders

        @contextmanager
        def convert(path, *, settings=None, timeout=None):
            folder = Path(tempfile.mkdtemp(prefix="voxtest-"))
            folders.append(folder)
            try:
                yield write_wav(folder / "audio_16k_mono.wav", 5)
            finally:
                shutil.rmtree(folder, ignore_errors=True)

        self.mp.setattr(media, "temporary_wav16k_mono", convert)


@pytest.fixture
def real(lab, client, monkeypatch):
    """Real mode with everything stubbed. `lab` removes the uploads and analyses; the settings override is removed with env's."""
    base = get_settings()
    app.dependency_overrides[get_settings] = lambda: dataclasses.replace(base, analysis_mode="real", upload_dir=lab.sub_dir)
    pipeline = Pipeline(monkeypatch)
    pipeline.configure()
    pipeline.fake_conversion()
    # the simulation must never run in real mode
    monkeypatch.setattr("app.api.analyses.analyze_audio", lambda *a, **k: pytest.fail("the simulation was called in real mode"))
    pipeline.lab = lab
    pipeline.client = client
    yield pipeline


def analyse(real, **params):
    sub = upload(real.lab)
    r = real.client.post(f"/submissions/{sub['_id']}/analyses", params=params)
    return sub, r


def nothing_saved_since(before):
    assert analyses_count() == before


# =================================================== the five scenarios (stubs) ====
@pytest.mark.parametrize(("name", "text", "p", "voice", "scam", "level"), [
    ("genuine harmless", HARMLESS, 0.05, "likely_genuine", "none_detected", "Safe"),
    ("genuine scam", SCAM, 0.05, "likely_genuine", "likely_scam", "High Risk"),
    ("synthetic harmless", HARMLESS, 0.95, "likely_synthetic", "none_detected", "Suspicious"),
    ("synthetic scam", SCAM, 0.95, "likely_synthetic", "likely_scam", "High Risk"),
    ("uncertain voice", HARMLESS, 0.5, "uncertain", "none_detected", "Suspicious"),
])
def test_real_mode_stores_a_valid_real_document_for_each_scenario(real, name, text, p, voice, scam, level):
    real.configure(text=text, p=p)
    before = analyses_count()
    sub, r = analyse(real)
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["voice_analysis"]["label"], body["scam_analysis"]["label"], body["risk_assessment"]["level"]) == (voice, scam, level)
    assert analyses_count() == before + 1 and stored_passes_validator(body["_id"])        # the document passes Aleeza's validator
    assert body["audio_id"] == sub["_id"]
    # real results are not labelled simulated
    assert not body["risk_assessment"]["explanation"].startswith("[SIMULATED]") and "[SIMULATED]" not in json.dumps(body)
    assert body["voice_analysis"]["model_name"] == "stub/model@abc12345" and body["voice_analysis"]["status"] == "completed"
    assert body["transcript"] == {"text": text, "language": "en", "status": "completed"}
    assert set(body) == {"_id", "audio_id", "voice_analysis", "transcript", "scam_analysis", "risk_assessment", "created_at"}
    assert body["scam_analysis"]["status"] == "completed"
    assert "stub-whisper" not in json.dumps(body)                                           # the validator has no field for the Whisper model
    if scam == "likely_scam":
        matches = body["scam_analysis"]["matched_patterns"]
        assert matches and all(m["start_sec"] == 0.0 for m in matches)                        # from the Whisper segment
        stored = get_database().analyses.find_one({"_id": ObjectId(body["_id"])})
        assert all(isinstance(m["pattern_id"], ObjectId) for m in stored["scam_analysis"]["matched_patterns"])  # real catalogue ids
    # the stubs were fed a real temporary WAV, and the models saw it
    assert real.whisper.calls == [(True, "audio_16k_mono.wav")] and len(real.detector.window_lengths) >= 1


def test_the_explanation_names_the_evidence_in_real_mode(real):
    real.configure(text=SCAM, p=0.95)
    _, r = analyse(real)
    explanation = r.json()["risk_assessment"]["explanation"]
    assert "likely synthetic" in explanation and "impersonation" in explanation and "credential request" in explanation


def test_segment_start_times_reach_the_matches(real):
    segs = [{"start": 0.0, "end": 3.0, "text": "Hello, this is the fraud department of your bank."},
            {"start": 3.0, "end": 8.0, "text": "Please tell me your PIN right away."}]
    real.configure(text=" ".join(s["text"] for s in segs), segments=segs)
    _, r = analyse(real)
    times = {m["matched_text"]: m["start_sec"] for m in r.json()["scam_analysis"]["matched_patterns"]}
    # at least these (the catalogue may also hold the extra patterns, which can add more matches)
    assert {"this is the fraud department": 0.0, "tell me your PIN": 3.0, "right away": 3.0}.items() <= times.items()


# =========================================================== one part failing ====
def test_transcription_failure_keeps_the_voice_result_and_never_rates_safe(real):
    real.configure(whisper_error=RuntimeError("model crashed"), p=0.05)
    _, r = analyse(real)
    body = r.json()
    assert r.status_code == 201, r.text
    assert body["transcript"] == {"text": "", "status": "failed"}
    assert body["scam_analysis"] == {"label": "none_detected", "matched_patterns": [], "status": "failed"}   # "none" here means NOT checked
    assert body["voice_analysis"]["status"] == "completed" and body["voice_analysis"]["label"] == "likely_genuine"
    assert body["risk_assessment"]["level"] == "Suspicious"                                               # never Safe when a part is unchecked
    assert "NOT checked for scam language" in body["risk_assessment"]["explanation"]
    assert stored_passes_validator(body["_id"])


def test_voice_failure_keeps_the_scam_result(real):
    real.configure(text=SCAM, voice_error=RuntimeError("out of memory"))
    _, r = analyse(real)
    body = r.json()
    assert r.status_code == 201, r.text
    assert body["voice_analysis"] == {"label": "uncertain", "model_name": get_settings().voice_model, "status": "failed"}   # no confidence, no guess
    assert body["scam_analysis"]["status"] == "completed" and body["scam_analysis"]["label"] == "likely_scam"
    assert body["transcript"]["status"] == "completed"
    assert body["risk_assessment"]["level"] == "High Risk" and "voice was NOT checked" in body["risk_assessment"]["explanation"]
    assert stored_passes_validator(body["_id"])


def test_a_voice_failure_does_not_stop_the_transcript_and_the_reverse(real):
    real.configure(whisper_error=RuntimeError("x"), p=0.95)
    _, r = analyse(real)
    assert r.json()["voice_analysis"]["status"] == "completed" and len(real.detector.window_lengths) >= 1   # the detector still ran
    real.configure(voice_error=RuntimeError("y"))
    _, r = analyse(real)
    assert r.json()["transcript"]["status"] == "completed" and real.whisper.calls                               # Whisper still ran


def test_scam_rule_failure_keeps_transcript_and_voice(real, monkeypatch):
    def broken(db, language=None):
        raise RuntimeError("database went away")

    monkeypatch.setattr("app.services.scam_pattern_loader.load_scam_patterns", broken)
    _, r = analyse(real)
    body = r.json()
    assert r.status_code == 201 and body["scam_analysis"]["status"] == "failed"
    assert body["transcript"]["status"] == "completed" and body["voice_analysis"]["status"] == "completed"
    assert body["risk_assessment"]["level"] == "Suspicious" and stored_passes_validator(body["_id"])


def test_an_empty_pattern_catalogue_means_the_scam_check_failed_not_clean(real, monkeypatch):
    monkeypatch.setattr("app.services.scam_pattern_loader.load_scam_patterns", lambda db, language=None: [])
    _, r = analyse(real)
    assert r.json()["scam_analysis"]["status"] == "failed" and r.json()["risk_assessment"]["level"] != "Safe"


def test_a_language_with_no_patterns_is_a_failed_scam_check_not_a_clean_one(real):
    real.configure(text="Hola, esto es un mensaje normal.", language="es")                  # the seed catalogue is English only
    _, r = analyse(real)
    body = r.json()
    assert body["transcript"] == {"text": "Hola, esto es un mensaje normal.", "language": "es", "status": "completed"}
    assert body["scam_analysis"]["status"] == "failed"
    assert body["risk_assessment"]["level"] == "Suspicious" and "NOT checked for scam language" in body["risk_assessment"]["explanation"]


@pytest.mark.parametrize("language", ["haw", "yue", "E1", "", None, "english"])
def test_a_language_the_validator_would_refuse_is_left_out_and_all_patterns_are_used(real, language):
    real.configure(text=SCAM, language=language)
    _, r = analyse(real)
    body = r.json()
    assert r.status_code == 201 and "language" not in body["transcript"]
    assert body["scam_analysis"]["label"] == "likely_scam" and stored_passes_validator(body["_id"])


# =========================================================== both parts failing ====
def test_both_checks_failing_saves_nothing_and_says_so_without_details(real):
    real.configure(whisper_error=RuntimeError(f"cannot read C:\\secret\\folder\\file.wav {SECRET_TEXT}"),
                   voice_error=RuntimeError("boom C:\\secret\\folder\\file.wav"))
    before = analyses_count()
    _, r = analyse(real)
    assert r.status_code == 500
    assert r.json()["detail"]["error"] == "analysis_failed" and "Nothing was saved" in r.json()["detail"]["message"]
    assert "Neither the voice check nor the scam check" in r.json()["detail"]["message"]
    for leaked in ("secret", SECRET_TEXT, ".wav", "folder"):
        assert leaked not in r.text
    nothing_saved_since(before)


def test_transcription_and_scam_rule_failing_together_leaves_only_the_voice_so_it_is_saved(real, monkeypatch):
    real.configure(whisper_error=RuntimeError("x"))
    _, r = analyse(real)
    assert r.status_code == 201                                                              # voice alone is enough for a partial result
    real.configure(whisper_error=RuntimeError("x"), voice_error=RuntimeError("y"))
    before = analyses_count()
    _, r = analyse(real)
    assert r.status_code == 500
    nothing_saved_since(before)


def test_a_missing_audio_file_fails_cleanly_and_saves_nothing(real):
    sub = upload(real.lab)
    (REPO_ROOT / sub["audio_url"]).unlink()
    before = analyses_count()
    r = real.client.post(f"/submissions/{sub['_id']}/analyses")
    assert r.status_code == 500
    assert r.json()["detail"]["error"] == "analysis_failed"
    assert "could not be found" in r.json()["detail"]["message"] and sub["audio_url"] not in r.text and ".wav" not in r.text
    assert real.whisper.calls == [] and real.detector.window_lengths == []                      # no model was started
    nothing_saved_since(before)


def test_a_seed_submission_whose_audio_does_not_exist_fails_cleanly(real):
    before = analyses_count()
    r = real.client.post("/submissions/a2000000000000000000000a/analyses")                       # a seed submission: its audio file was never stored
    assert r.status_code == 500 and r.json()["detail"]["error"] == "analysis_failed"
    nothing_saved_since(before)


@pytest.mark.parametrize("audio_url", ["README.md", "../README.md", "app/uploads/../../README.md", "app/main.py", "C:/Windows/win.ini", "", None, 42])
def test_an_audio_path_outside_the_upload_folder_is_never_used(real, audio_url):
    """Checked on an in-memory submission, so the database is not touched at all."""
    submission = {"_id": ObjectId(), "audio_url": audio_url}
    settings = dataclasses.replace(get_settings(), analysis_mode="real", upload_dir=real.lab.sub_dir)
    with pytest.raises(AnalysisFailed, match="could not be found"):
        real_analysis.analyze_real(submission, get_database(), settings)
    assert real.whisper.calls == [] and real.detector.window_lengths == []


def test_a_failed_conversion_fails_cleanly_and_no_model_runs(real, monkeypatch):
    @contextmanager
    def cannot(path, *, settings=None, timeout=None):
        raise media.MediaToolFailed("ffmpeg failed: C:\\secret\\file.wav")
        yield

    monkeypatch.setattr(media, "temporary_wav16k_mono", cannot)
    before = analyses_count()
    _, r = analyse(real)
    assert r.status_code == 500 and "converted" in r.json()["detail"]["message"] and "secret" not in r.text
    assert real.whisper.calls == [] and real.detector.window_lengths == []
    nothing_saved_since(before)


def test_ffmpeg_being_unavailable_is_a_clean_failure(real, monkeypatch):
    @contextmanager
    def unavailable(path, *, settings=None, timeout=None):
        raise media.MediaToolUnavailable("ffmpeg was not found")
        yield

    monkeypatch.setattr(media, "temporary_wav16k_mono", unavailable)
    before = analyses_count()
    _, r = analyse(real)
    assert r.status_code == 500 and "is FFmpeg installed" in r.json()["detail"]["message"]
    nothing_saved_since(before)


# ============================================================ empty transcript ====
@pytest.mark.parametrize("text", ["", "   ", "\n"])
@pytest.mark.parametrize(("p", "expected_level", "expected_score"), [(0.05, "Suspicious", 30.0), (0.95, "Suspicious", 45.0), (0.5, "Suspicious", 35.0)])
def test_an_empty_transcript_is_recorded_honestly_and_never_rated_safe(real, text, p, expected_level, expected_score):
    real.configure(text=text, language="en", segments=[], p=p)
    _, r = analyse(real)
    body = r.json()
    assert r.status_code == 201, r.text
    assert body["transcript"]["status"] == "completed" and body["transcript"]["text"].strip() == "" and "language" not in body["transcript"]
    assert body["scam_analysis"] == {"label": "none_detected", "matched_patterns": [], "status": "completed"}   # nothing to match, so nothing matched
    risk = body["risk_assessment"]
    assert (risk["level"], risk["score"]) == (expected_level, expected_score)                              # the "no speech" rule: never Safe
    assert real_analysis.NO_SPEECH_NOTE in risk["explanation"]
    assert stored_passes_validator(body["_id"])


def test_a_genuine_voice_with_no_speech_says_it_is_not_rated_safe(real):
    real.configure(text="", segments=[], p=0.05)
    risk = analyse(real)[1].json()["risk_assessment"]
    assert "It is not rated Safe" in risk["explanation"] and "Re-record with clear speech" in risk["recommendation"] and "No action needed" not in risk["recommendation"]


def test_silence_makes_the_voice_check_fail_and_the_result_is_still_valid(real, monkeypatch):
    # the real detector refuses silence; stub it that way (the detector's own tests cover the silence rule)
    real.configure(text="", segments=[])
    monkeypatch.setattr(vd, "detect_voice", lambda wav, settings=None: {"label": "uncertain", "model_name": "m", "status": "failed"})
    body = analyse(real)[1].json()
    assert body["voice_analysis"]["status"] == "failed" and body["transcript"]["status"] == "completed"
    assert body["risk_assessment"]["level"] == "Suspicious" and stored_passes_validator(body["_id"])


# ===================================================================== modes ====
def test_scenario_is_refused_in_real_mode_with_a_clear_400_and_nothing_runs(real):
    sub = upload(real.lab)
    before = analyses_count()
    r = real.client.post(f"/submissions/{sub['_id']}/analyses", params={"scenario": "genuine_scam"})
    assert r.status_code == 400
    assert r.json()["detail"]["error"] == "scenario_not_allowed" and "simulated mode" in r.json()["detail"]["message"]
    assert real.whisper.calls == [] and real.detector.window_lengths == []
    nothing_saved_since(before)
    assert real.client.post(f"/submissions/{sub['_id']}/analyses", params={"scenario": "nonsense"}).status_code == 422   # unknown values are still 422


def test_unknown_and_malformed_ids_behave_as_before_in_real_mode(real):
    assert real.client.post("/submissions/000000000000000000000000/analyses").status_code == 404
    assert real.client.post("/submissions/not-an-id/analyses").status_code == 422


def test_simulated_mode_is_untouched_and_still_accepts_scenario(lab, client, monkeypatch):
    base = get_settings()
    app.dependency_overrides[get_settings] = lambda: dataclasses.replace(base, analysis_mode="simulated", upload_dir=lab.sub_dir)
    monkeypatch.setattr(transcriber, "get_transcriber", lambda settings=None: pytest.fail("Whisper must not run in simulated mode"))
    monkeypatch.setattr(vd, "get_detector", lambda settings=None: pytest.fail("the detector must not run in simulated mode"))
    sub = upload(lab)
    r = client.post(f"/submissions/{sub['_id']}/analyses", params={"scenario": "genuine_scam"})
    assert r.status_code == 201
    assert r.json()["risk_assessment"]["explanation"].startswith("[SIMULATED]")
    assert r.json()["voice_analysis"]["model_name"] == "simulated-voice-detector-v0"


def test_the_default_mode_is_simulated(monkeypatch):
    monkeypatch.delenv("ANALYSIS_MODE", raising=False)
    get_settings.cache_clear()
    try:
        assert get_settings().analysis_mode == "simulated"
        assert Settings("m", "d", 1).analysis_mode == "simulated"
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.mark.parametrize(("value", "expected"), [("real", "real"), (" REAL ", "real"), ("Simulated", "simulated"), ("", "simulated")])
def test_analysis_mode_is_read_from_the_environment(monkeypatch, value, expected):
    monkeypatch.setenv("ANALYSIS_MODE", value)
    get_settings.cache_clear()
    try:
        assert get_settings().analysis_mode == expected
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.mark.parametrize("value", ["fake", "true", "1", "realistic"])
def test_an_invalid_analysis_mode_is_refused(monkeypatch, value):
    monkeypatch.setenv("ANALYSIS_MODE", value)
    get_settings.cache_clear()
    try:
        with pytest.raises(ValueError, match="ANALYSIS_MODE"):
            get_settings()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_whisper_settings_have_the_expected_defaults_and_validation(monkeypatch):
    s = Settings("m", "d", 1)
    assert (s.whisper_model, s.whisper_compute_type, s.whisper_beam_size, s.whisper_language) == ("small", "int8", 5, None)
    monkeypatch.setenv("WHISPER_BEAM_SIZE", "0")
    get_settings.cache_clear()
    try:
        with pytest.raises(ValueError):
            get_settings()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


# ===================================================== temporary files, REAL ffmpeg ====
def spy_on_temp_folders(monkeypatch):
    folders = []
    real_mkdtemp = tempfile.mkdtemp

    def spy(*args, **kwargs):
        folders.append(Path(real_mkdtemp(*args, **kwargs)))
        return str(folders[-1])

    monkeypatch.setattr(media.tempfile, "mkdtemp", spy)
    return folders


@needs_ffmpeg
def test_the_temporary_wav_is_deleted_after_success_with_the_real_ffmpeg(lab, client, monkeypatch):
    base = get_settings()
    app.dependency_overrides[get_settings] = lambda: dataclasses.replace(base, analysis_mode="real", upload_dir=lab.sub_dir)
    pipeline = Pipeline(monkeypatch)
    pipeline.configure(text=SCAM, p=0.95)                                   # stubs for the models only; the conversion is the real one
    folders = spy_on_temp_folders(monkeypatch)
    sub = lab.upload(make_wav(seconds=3, rate=44100, channels=2)).json()
    r = client.post(f"/submissions/{sub['_id']}/analyses")
    assert r.status_code == 201, r.text
    assert len(folders) == 1 and not folders[0].exists()                    # the converted file and its folder are gone
    assert pipeline.whisper.calls == [(True, "audio_16k_mono.wav")]          # the model really got a 16 kHz mono file (it existed then)
    assert pipeline.detector.window_lengths and sum(pipeline.detector.window_lengths) / vd.SAMPLE_RATE == pytest.approx(3.0, abs=0.1)


@needs_ffmpeg
def test_the_temporary_wav_is_deleted_after_a_failure_with_the_real_ffmpeg(lab, client, monkeypatch):
    base = get_settings()
    app.dependency_overrides[get_settings] = lambda: dataclasses.replace(base, analysis_mode="real", upload_dir=lab.sub_dir)
    pipeline = Pipeline(monkeypatch)
    pipeline.configure()
    # an unexpected crash that escapes the per-part handling, raised while the temporary file exists
    def explodes(wav, settings=None):
        assert Path(wav).exists()
        raise RuntimeError("unexpected")

    monkeypatch.setattr(vd, "detect_voice", explodes)
    folders = spy_on_temp_folders(monkeypatch)
    sub = lab.upload(make_wav(seconds=3)).json()
    before = analyses_count()
    r = client.post(f"/submissions/{sub['_id']}/analyses")
    assert r.status_code == 500 and r.json()["detail"]["error"] == "analysis_failed"
    assert len(folders) == 1 and not folders[0].exists()
    nothing_saved_since(before)


@needs_ffmpeg
def test_a_file_that_is_not_audio_leaves_no_temporary_files(lab, client, monkeypatch):
    base = get_settings()
    app.dependency_overrides[get_settings] = lambda: dataclasses.replace(base, analysis_mode="real", upload_dir=lab.sub_dir)
    Pipeline(monkeypatch).configure()
    sub = lab.upload(make_wav(seconds=3)).json()
    (REPO_ROOT / sub["audio_url"]).write_bytes(b"this is no longer audio" * 50)   # damaged after the upload
    folders = spy_on_temp_folders(monkeypatch)
    before = analyses_count()
    r = client.post(f"/submissions/{sub['_id']}/analyses")
    assert r.status_code == 500 and len(folders) == 1 and not folders[0].exists()
    nothing_saved_since(before)


def test_the_fake_conversion_also_cleans_up_in_every_case(real, monkeypatch):
    analyse(real)                                                            # success
    real.configure(whisper_error=RuntimeError("x"), voice_error=RuntimeError("y"))
    analyse(real)                                                            # both parts fail
    assert real.temp_folders and not any(f.exists() for f in real.temp_folders)


# ===================================================== one at a time, load once ====
def test_inference_runs_one_analysis_at_a_time(lab, monkeypatch):
    base = get_settings()
    settings = dataclasses.replace(base, analysis_mode="real", upload_dir=lab.sub_dir)
    pipeline = Pipeline(monkeypatch)
    pipeline.configure(delay=0.05)
    pipeline.fake_conversion()
    sub = lab.upload(make_wav(seconds=2)).json()
    submission = get_database().audio_submissions.find_one({"_id": ObjectId(sub["_id"])})
    results, errors = [], []

    def run():
        try:
            results.append(real_analysis.analyze_real(submission, get_database(), settings))
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(results) == 5
    assert pipeline.whisper.max_active == 1                                  # never two Whisper runs at the same time


def test_the_whisper_model_is_loaded_once_lazily_and_reused(monkeypatch):
    created = []

    class Counting:
        model_name = "counting"

        def __init__(self, settings):
            created.append(settings.whisper_model)

    transcriber.unload_transcriber()
    monkeypatch.setattr(transcriber, "_FasterWhisperTranscriber", Counting)
    assert created == []                                                     # not at import, not at start-up
    a, b, c = (transcriber.get_transcriber(get_settings()) for _ in range(3))
    assert a is b is c and created == ["small"]
    transcriber.unload_transcriber()
    transcriber.get_transcriber(get_settings())
    assert len(created) == 2
    transcriber.unload_transcriber()


def test_a_failed_whisper_load_is_a_clean_error_and_is_retried(monkeypatch):
    attempts = []

    class Broken:
        def __init__(self, settings):
            attempts.append(1)
            raise OSError("no network C:\\secret\\path")

    transcriber.unload_transcriber()
    monkeypatch.setattr(transcriber, "_FasterWhisperTranscriber", Broken)
    for _ in range(2):
        with pytest.raises(transcriber.TranscriberError) as caught:
            transcriber.get_transcriber(get_settings())
        assert "secret" not in str(caught.value) and "OSError" in str(caught.value)    # the type, never the message (it could hold a path)
    assert len(attempts) == 2
    transcriber.unload_transcriber()


def test_importing_the_real_pipeline_does_not_import_the_ai_packages():
    code = "import sys, app.services.real_analysis, app.services.transcriber; print([m for m in ('torch','transformers','faster_whisper') if m in sys.modules])"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(REPO_ROOT), timeout=60)
    assert out.stdout.strip() == "[]", out.stderr


def test_no_real_model_is_ever_loaded_by_these_tests():
    assert transcriber._transcriber is None and vd._detector is None


# ============================================================ privacy ====
def test_transcript_text_and_paths_are_not_logged_or_returned_in_errors(real, caplog):
    caplog.set_level(logging.DEBUG)
    real.configure(text=SECRET_TEXT, p=0.95)
    sub, r = analyse(real)
    assert r.status_code == 201
    real.configure(whisper_error=RuntimeError(f"{SECRET_TEXT} at {REPO_ROOT}"), voice_error=RuntimeError(f"{SECRET_TEXT} at {REPO_ROOT}"))
    r2 = real.client.post(f"/submissions/{sub['_id']}/analyses")
    assert r2.status_code == 500
    assert SECRET_TEXT not in r2.text and str(REPO_ROOT) not in r2.text
    # this application's own log lines (pymongo's driver logs at DEBUG level are not ours and are not checked)
    ours = "\n".join(rec.getMessage() for rec in caplog.records if rec.name.startswith("app."))
    assert "failed" in ours                                                                   # the failures were logged, as types only
    assert SECRET_TEXT not in ours and str(REPO_ROOT) not in ours and sub["audio_url"] not in ours and "secret" not in ours.lower()


def test_the_pipeline_modules_never_print_or_log_transcript_text():
    for name in ("real_analysis.py", "transcriber.py"):
        source = (REPO_ROOT / "app" / "services" / name).read_text(encoding="utf-8")
        assert "print(" not in source
        for line in source.splitlines():
            if "log." in line:
                assert "text" not in line.split("log.", 1)[1].split(")")[0].replace("transcription", "").replace("%s", ""), line


def test_real_mode_makes_no_database_writes_of_its_own(real, monkeypatch):
    """analyze_real only reads: the document it returns is inserted by the router, through the same path as the simulation."""
    source = (REPO_ROOT / "app" / "services" / "real_analysis.py").read_text(encoding="utf-8")
    for write_call in ("insert_one", "insert_many", "update_one", "update_many", "delete_one", "delete_many", "replace_one", "bulk_write", "drop"):
        assert write_call not in source
    sub = upload(real.lab)
    submission = get_database().audio_submissions.find_one({"_id": ObjectId(sub["_id"])})
    before = analyses_count()
    document = real_analysis.analyze_real(submission, get_database(), dataclasses.replace(get_settings(), analysis_mode="real", upload_dir=real.lab.sub_dir))
    assert "_id" not in document and analyses_count() == before


def test_analysis_failed_is_the_only_error_the_pipeline_raises_for_expected_problems(real):
    sub = upload(real.lab)
    submission = get_database().audio_submissions.find_one({"_id": ObjectId(sub["_id"])})
    submission["audio_url"] = "nope/missing.wav"
    with pytest.raises(AnalysisFailed):
        real_analysis.analyze_real(submission, get_database(), dataclasses.replace(get_settings(), analysis_mode="real", upload_dir=real.lab.sub_dir))
    with pytest.raises(AnalysisFailed):
        real_analysis.analyze_real({"audio_url": "x"}, get_database(), get_settings())
