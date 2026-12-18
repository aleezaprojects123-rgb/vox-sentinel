"""Step 7.3: app/services/voice_detector.py with a STUBBED model. No model is downloaded or loaded, so these run in a second.

Validator checks use $documents (nothing is written). The real model is exercised only by hand, with app/tools/detector_benchmark.py.
"""

from __future__ import annotations

import dataclasses
import math
import struct
import subprocess
import sys
import wave
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest
from bson import ObjectId

from app.config import Settings, get_settings
from app.services import voice_detector as vd
from app.services.risk_engine import assess_risk
from test_analysis_simulation import count_valid


# ----------------------------------------------------------------- helpers ----
def write_wav(path: Path, seconds: float, rate: int = 16000, channels: int = 1, width: int = 2, silent: bool = False) -> Path:
    n = int(seconds * rate)
    rng = np.random.default_rng(1)
    data = np.zeros(n * channels, dtype="<i2") if silent else (rng.standard_normal(n * channels) * 3000).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(width)
        handle.setframerate(rate)
        handle.writeframes(data.tobytes() if width == 2 else bytes(n * channels * width))
    return path


class Stub:
    """A stand-in for the model: returns the given probabilities one per window (the last one repeats) and records window lengths."""

    model_name = "stub/model@abc12345"

    def __init__(self, probabilities):
        self.probabilities = list(probabilities)
        self.window_lengths: list[int] = []

    def fake_probability(self, samples):
        self.window_lengths.append(len(samples))
        return self.probabilities[min(len(self.window_lengths) - 1, len(self.probabilities) - 1)]


@pytest.fixture
def stub(monkeypatch):
    holder = {}

    def install(*probabilities):
        holder["stub"] = Stub(probabilities)
        monkeypatch.setattr(vd, "get_detector", lambda settings=None: holder["stub"])
        return holder["stub"]

    return install


def settings(**changes) -> Settings:
    return dataclasses.replace(get_settings(), **changes)


# ------------------------------------------------------- threshold mapping ----
@pytest.mark.parametrize(("p", "label", "confidence"), [
    (0.0, "likely_genuine", 1.0), (0.05, "likely_genuine", 0.95), (0.15, "likely_genuine", 0.85),     # <= 0.15 is genuine
    (0.1500001, "uncertain", 0.8499999), (0.3, "uncertain", 0.7), (0.5, "uncertain", 0.5), (0.7, "uncertain", 0.7),
    (0.8499999, "uncertain", 0.8499999),
    (0.85, "likely_synthetic", 0.85), (0.9, "likely_synthetic", 0.9), (1.0, "likely_synthetic", 1.0),   # >= 0.85 is synthetic
])
def test_default_thresholds_map_the_probability_to_a_label_and_confidence(tmp_path, stub, p, label, confidence):
    stub(p)
    result = vd.detect_voice(write_wav(tmp_path / "a.wav", 5))
    assert result["label"] == label and result["status"] == "completed"
    assert result["confidence"] == pytest.approx(confidence)
    assert 0.0 <= result["confidence"] <= 1.0 and type(result["confidence"]) is float
    assert result["model_name"] == "stub/model@abc12345"


def test_thresholds_are_configurable(tmp_path, stub):
    stub(0.7)
    wav = write_wav(tmp_path / "a.wav", 5)
    assert vd.detect_voice(wav)["label"] == "uncertain"
    assert vd.detect_voice(wav, settings(voice_synthetic_threshold=0.6))["label"] == "likely_synthetic"
    assert vd.detect_voice(wav, settings(voice_genuine_threshold=0.75, voice_synthetic_threshold=0.95))["label"] == "likely_genuine"


def test_label_for_probability_is_pure():
    s = get_settings()
    assert vd.label_for_probability(0.9, s) == ("likely_synthetic", 0.9)
    assert vd.label_for_probability(0.1, s)[0] == "likely_genuine"
    assert vd.label_for_probability(0.5, s) == ("uncertain", 0.5)


# ---------------------------------------------------------------- windowing ----
@pytest.mark.parametrize(("seconds", "max_seconds", "window", "expected_windows", "expected_seconds"), [
    (10.0, 15, 10, 1, 10.0),      # fits in one window
    (5.0, 15, 10, 1, 5.0),
    (10.5, 15, 10, 2, 10.5),      # just over one window: two equal windows
    (15.0, 15, 10, 2, 15.0),      # the default: 2 windows of 7.5 s
    (25.0, 15, 10, 2, 15.0),      # only the first 15 s are read
    (60.0, 15, 10, 2, 15.0),
    (30.0, 30, 10, 3, 30.0),      # with a larger limit: 3 windows of 10 s
    (12.0, 12, 4, 3, 12.0),
])
def test_only_the_first_seconds_are_read_and_split_into_equal_windows(tmp_path, stub, seconds, max_seconds, window, expected_windows, expected_seconds):
    model = stub(0.5)
    scored = vd.score_audio(write_wav(tmp_path / "a.wav", seconds), settings(voice_max_seconds=max_seconds, voice_window_seconds=window))
    assert len(model.window_lengths) == expected_windows == len(scored.window_probabilities)
    assert sum(model.window_lengths) / vd.SAMPLE_RATE == pytest.approx(expected_seconds, abs=0.001)
    assert scored.seconds_analysed == pytest.approx(expected_seconds, abs=0.001)
    assert scored.seconds_in_file == pytest.approx(seconds, abs=0.001)
    assert max(model.window_lengths) / vd.SAMPLE_RATE <= window + 0.001                # no window is longer than asked
    assert max(model.window_lengths) - min(model.window_lengths) <= 1                  # equal sizes (to the sample)


def test_the_default_is_15_seconds_in_windows_of_about_10():
    s = get_settings()
    assert (s.voice_max_seconds, s.voice_window_seconds) == (15.0, 10.0)
    assert (s.voice_synthetic_threshold, s.voice_genuine_threshold) == (0.85, 0.15)


def test_split_windows_covers_the_audio_exactly_once():
    audio = np.arange(1000, dtype=np.float32)
    pieces = vd.split_windows(audio, window_seconds=1000 / 3 / vd.SAMPLE_RATE)         # 3 windows
    assert len(pieces) == 3 and np.array_equal(np.concatenate(pieces), audio)


def test_probabilities_are_averaged_over_the_windows(tmp_path, stub):
    stub(0.9, 0.1)                                                                   # window 1 says fake, window 2 says real
    scored = vd.score_audio(write_wav(tmp_path / "a.wav", 15))
    assert scored.window_probabilities == [0.9, 0.1] and scored.fake_probability == pytest.approx(0.5)
    stub(0.9, 0.1)                                                                   # a fresh stub: the first one has already been used
    assert vd.detect_voice(tmp_path / "a.wav")["label"] == "uncertain"                # disagreeing windows are not forced into an answer


def test_agreeing_windows_give_a_clear_label(tmp_path, stub):
    stub(0.95, 0.97)
    assert vd.detect_voice(write_wav(tmp_path / "a.wav", 15))["label"] == "likely_synthetic"
    stub(0.02, 0.04)
    assert vd.detect_voice(tmp_path / "a.wav")["label"] == "likely_genuine"


def test_the_stub_sees_float32_audio_in_the_valid_range(tmp_path):
    samples, total = vd.read_wav16k(write_wav(tmp_path / "a.wav", 2), 15)
    assert samples.dtype == np.float32 and len(samples) == 32000 and abs(samples).max() <= 1.0 and total == pytest.approx(2.0)


# ------------------------------------------------------------ failed status ----
def failed(result, settings_=None):
    assert result == {"label": "uncertain", "model_name": (settings_ or get_settings()).voice_model, "status": "failed"}
    assert "confidence" not in result


def test_a_model_that_cannot_be_loaded_gives_failed(tmp_path, monkeypatch):
    def cannot(settings=None):
        raise vd.VoiceDetectorError("the model could not be loaded: offline")

    monkeypatch.setattr(vd, "get_detector", cannot)
    failed(vd.detect_voice(write_wav(tmp_path / "a.wav", 5)))


def test_a_model_that_crashes_gives_failed(tmp_path, monkeypatch):
    class Crashes(Stub):
        def fake_probability(self, samples):
            raise RuntimeError("out of memory")

    monkeypatch.setattr(vd, "get_detector", lambda settings=None: Crashes([0.5]))
    failed(vd.detect_voice(write_wav(tmp_path / "a.wav", 5)))


def test_a_crash_in_the_second_window_does_not_give_a_half_result(tmp_path, monkeypatch):
    class CrashesLate(Stub):
        def fake_probability(self, samples):
            super().fake_probability(samples)
            if len(self.window_lengths) == 2:
                raise RuntimeError("boom")
            return 0.99

    monkeypatch.setattr(vd, "get_detector", lambda settings=None: CrashesLate([0.99]))
    failed(vd.detect_voice(write_wav(tmp_path / "a.wav", 15)))      # window 1 said "synthetic", but the run failed: no result


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -0.1, 1.5, None, "x"])
def test_an_invalid_probability_from_the_model_gives_failed(tmp_path, stub, bad):
    stub(bad)
    failed(vd.detect_voice(write_wav(tmp_path / "a.wav", 5)))


@pytest.mark.parametrize("make", [
    lambda p: write_wav(p, 5, rate=44100),                       # wrong sample rate
    lambda p: write_wav(p, 5, channels=2),                       # not mono
    lambda p: write_wav(p, 5, width=1),                          # not 16-bit
    lambda p: write_wav(p, 0.5),                                 # shorter than 1 second
    lambda p: write_wav(p, 0.0),                                 # empty audio
    lambda p: write_wav(p, 5, silent=True),                      # silence
    lambda p: (p.write_bytes(b"this is not a wav file" * 40), p)[1],
    lambda p: (p.write_bytes(b""), p)[1],
    lambda p: p,                                                 # the file does not exist
])
def test_unusable_input_gives_failed_and_the_model_is_never_asked(tmp_path, stub, make):
    model = stub(0.99)
    failed(vd.detect_voice(make(tmp_path / "bad.wav")))
    assert model.window_lengths == []


def test_a_truncated_wav_gives_failed(tmp_path, stub):
    good = write_wav(tmp_path / "a.wav", 5)
    (tmp_path / "t.wav").write_bytes(good.read_bytes()[:50])
    stub(0.5)
    failed(vd.detect_voice(tmp_path / "t.wav"))


def test_detect_voice_never_raises_even_for_surprises(tmp_path, monkeypatch):
    monkeypatch.setattr(vd, "score_audio", lambda *a, **k: (_ for _ in ()).throw(ZeroDivisionError("unexpected")))
    failed(vd.detect_voice(tmp_path / "x.wav"))


# ------------------------------------------------------ lazy load and reuse ----
def test_the_model_is_loaded_once_lazily_and_reused(tmp_path, monkeypatch):
    created = []

    class Counting(Stub):
        def __init__(self, model_id):
            super().__init__([0.5])
            created.append(model_id)

    vd.unload_detector()
    monkeypatch.setattr(vd, "_TransformersDetector", Counting)
    assert created == []                                                                # nothing loaded until the first use
    wav = write_wav(tmp_path / "a.wav", 5)
    first, second, third = vd.detect_voice(wav), vd.detect_voice(wav), vd.detect_voice(wav)
    assert created == [get_settings().voice_model]                                       # loaded exactly once
    assert first == second == third
    vd.unload_detector()
    vd.detect_voice(wav)
    assert len(created) == 2                                                             # after unloading it is loaded again
    vd.unload_detector()


def test_a_failed_load_is_reported_as_failed_and_retried_next_time(tmp_path, monkeypatch):
    attempts = []

    class Broken:
        def __init__(self, model_id):
            attempts.append(1)
            raise OSError("no network")

    vd.unload_detector()
    monkeypatch.setattr(vd, "_TransformersDetector", Broken)
    wav = write_wav(tmp_path / "a.wav", 5)
    failed(vd.detect_voice(wav))
    failed(vd.detect_voice(wav))
    assert len(attempts) == 2                                                            # a failure is not cached as a permanent state
    vd.unload_detector()


def test_importing_the_module_does_not_import_torch_or_transformers():
    code = "import sys, app.services.voice_detector; print('torch' in sys.modules, 'transformers' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(Path(__file__).resolve().parents[2]), timeout=60)
    assert out.stdout.strip() == "False False", out.stderr


def test_the_real_model_is_never_loaded_by_these_tests():
    assert vd._detector is None                                                          # every test used a stub


# ------------------------------------------------------------ the validator ----
def full_document(voice):
    return {"audio_id": ObjectId(), "voice_analysis": voice,
            "transcript": {"text": "hello", "status": "completed"},
            "scam_analysis": {"label": "none_detected", "matched_patterns": [], "status": "completed"},
            "risk_assessment": {"level": "Suspicious", "score": 40.0, "explanation": "x", "recommendation": "y"},
            "created_at": datetime.now(timezone.utc)}


def test_the_result_has_exactly_the_fields_the_validator_allows(tmp_path, stub):
    stub(0.9)
    result = vd.detect_voice(write_wav(tmp_path / "a.wav", 5))
    assert set(result) == {"label", "confidence", "model_name", "status"}


def test_every_kind_of_result_passes_the_real_validator(client, tmp_path, stub):
    documents = []
    wav = write_wav(tmp_path / "a.wav", 12)
    for p in (0.0, 0.1, 0.15, 0.16, 0.5, 0.84, 0.85, 0.99, 1.0):
        stub(p)
        documents.append(full_document(vd.detect_voice(wav)))
    for bad in (write_wav(tmp_path / "short.wav", 0.5), tmp_path / "missing.wav"):
        documents.append(full_document(vd.detect_voice(bad)))                          # failed results
    assert {d["voice_analysis"]["status"] for d in documents} == {"completed", "failed"}
    assert count_valid(documents) == len(documents)


def test_the_real_model_name_with_a_revision_is_a_valid_name(client):
    voice = {"label": "likely_genuine", "confidence": 0.9, "model_name": "garystafford/wav2vec2-deepfake-voice-detector@a1b2c3d4", "status": "completed"}
    assert count_valid([full_document(voice)]) == 1


def test_a_failed_voice_result_is_handled_by_the_risk_engine_as_not_checked(tmp_path):
    result = vd.detect_voice(tmp_path / "missing.wav")
    risk = assess_risk(result, {"label": "none_detected", "matched_patterns": [], "status": "completed"})
    assert risk["level"] == "Suspicious" and "voice was NOT checked" in risk["explanation"]       # never Safe, and the label is not used


# ---------------------------------------------------------------- settings ----
def test_settings_read_the_voice_values_from_the_environment(monkeypatch):
    monkeypatch.setenv("VOICE_MAX_SECONDS", "20")
    monkeypatch.setenv("VOICE_WINDOW_SECONDS", "8")
    monkeypatch.setenv("VOICE_SYNTHETIC_THRESHOLD", "0.9")
    monkeypatch.setenv("VOICE_GENUINE_THRESHOLD", "0.1")
    monkeypatch.setenv("VOICE_DETECTOR_MODEL", "someone/other-model")
    get_settings.cache_clear()
    try:
        s = get_settings()
        assert (s.voice_max_seconds, s.voice_window_seconds, s.voice_synthetic_threshold, s.voice_genuine_threshold, s.voice_model) == \
            (20.0, 8.0, 0.9, 0.1, "someone/other-model")
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.mark.parametrize(("name", "value"), [("VOICE_MAX_SECONDS", "0"), ("VOICE_WINDOW_SECONDS", "-1"), ("VOICE_SYNTHETIC_THRESHOLD", "1.0"),
                                              ("VOICE_GENUINE_THRESHOLD", "0"), ("VOICE_SYNTHETIC_THRESHOLD", "0.1"), ("VOICE_GENUINE_THRESHOLD", "0.9")])
def test_invalid_voice_settings_are_refused(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    try:
        with pytest.raises(ValueError):
            get_settings()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_the_model_cache_is_outside_the_repository():
    from app.utils.model_cache import cache_dir_inside_repo

    assert cache_dir_inside_repo() is None


def test_a_second_model_is_averaged_with_the_first(monkeypatch):
    class Fake:
        def __init__(self, model_id):
            self.model_name = model_id
            self.value = {"one": 0.6, "two": 1.0}[model_id]

        def fake_probability(self, samples):
            return self.value

    monkeypatch.setattr(vd, "_TransformersDetector", Fake)
    monkeypatch.setattr(vd, "_detector", None)
    detector = vd.get_detector(Settings("m", "d", 1, voice_model="one", voice_model_second="two"))
    assert detector.model_name == "one + two"
    assert abs(detector.fake_probability(None) - 0.8) < 1e-9

