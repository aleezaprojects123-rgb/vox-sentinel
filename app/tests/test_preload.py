"""Step 7.8: PRELOAD_MODELS, model_preload.py and the /health fields models_ready / analysis_mode. Models are STUBBED: nothing is
downloaded or loaded. A TestClient used as a context manager runs the application's start-up (the lifespan), so these tests
exercise the real start-up path with patched settings.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app.config import REPO_ROOT, Settings, get_settings
from app.main import app
from app.services import model_preload, real_analysis, transcriber
from app.services import voice_detector as vd
from app.services.transcriber import TranscriberError
from test_analysis_simulation import lab  # noqa: F401  (a pytest fixture that `real` needs)
from test_real_analysis import analyse, real  # noqa: F401  (real is a pytest fixture)
from test_upload import env  # noqa: F401  (a pytest fixture that `lab` needs)

SECRET = "XYZZY-secret-path-C:\\private\\models"


def settings_for(mode="real", preload=True) -> Settings:
    return dataclasses.replace(get_settings(), analysis_mode=mode, preload_models=preload)


class Loaders:
    """Stand-ins for the two model loaders. They set the same singletons the real loaders set, so models_ready() sees them."""

    def __init__(self, monkeypatch, whisper_error=None, voice_error=None, gate: threading.Event | None = None):
        self.calls = {"whisper": 0, "detector": 0}
        self.gate = gate
        self.whisper_error, self.voice_error = whisper_error, voice_error
        monkeypatch.setattr(transcriber, "get_transcriber", self.whisper)
        monkeypatch.setattr(vd, "get_detector", self.detector)
        transcriber.unload_transcriber()
        vd.unload_detector()

    def whisper(self, settings=None):
        self.calls["whisper"] += 1
        if self.gate is not None:
            self.gate.wait(10)
        if self.whisper_error:
            raise self.whisper_error
        transcriber._transcriber = object()
        return transcriber._transcriber

    def detector(self, settings=None):
        self.calls["detector"] += 1
        if self.voice_error:
            raise self.voice_error
        vd._detector = object()
        return vd._detector


@pytest.fixture(autouse=True)
def _clean_models():
    transcriber.unload_transcriber()
    vd.unload_detector()
    model_preload.PRELOAD_THREAD = None
    yield
    transcriber.unload_transcriber()
    vd.unload_detector()


def server(monkeypatch, settings):
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    return TestClient(app)


def wait_for_thread(timeout=10):
    thread = model_preload.PRELOAD_THREAD
    assert thread is not None
    thread.join(timeout)
    assert not thread.is_alive()


# ------------------------------------------------------------------ settings ----
def test_preload_is_off_by_default(monkeypatch):
    monkeypatch.delenv("PRELOAD_MODELS", raising=False)
    get_settings.cache_clear()
    try:
        assert get_settings().preload_models is False
        assert Settings("m", "d", 1).preload_models is False
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.mark.parametrize(("value", "expected"), [("true", True), ("TRUE", True), (" yes ", True), ("1", True), ("false", False), ("0", False), ("no", False), ("", False)])
def test_preload_models_is_read_from_the_environment(monkeypatch, value, expected):
    monkeypatch.setenv("PRELOAD_MODELS", value)
    get_settings.cache_clear()
    try:
        assert get_settings().preload_models is expected
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.mark.parametrize("value", ["maybe", "2", "on", "tru"])
def test_an_invalid_preload_value_is_refused(monkeypatch, value):
    monkeypatch.setenv("PRELOAD_MODELS", value)
    get_settings.cache_clear()
    try:
        with pytest.raises(ValueError, match="PRELOAD_MODELS"):
            get_settings()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


# ------------------------------------------------------- preload on and off ----
def test_simulated_mode_loads_nothing_even_if_preload_is_true(monkeypatch):
    loaders = Loaders(monkeypatch)
    assert model_preload.start_preload(settings_for("simulated", True)) is None
    assert loaders.calls == {"whisper": 0, "detector": 0} and model_preload.PRELOAD_THREAD is None
    assert model_preload.models_ready(settings_for("simulated", True)) is True        # nothing is needed


def test_real_mode_without_preload_loads_nothing_at_start_up(monkeypatch):
    loaders = Loaders(monkeypatch)
    assert model_preload.start_preload(settings_for("real", False)) is None
    assert loaders.calls == {"whisper": 0, "detector": 0}
    assert model_preload.models_ready(settings_for("real", False)) is False           # they load on the first analysis


def test_real_mode_with_preload_loads_both_models_once_in_the_background(monkeypatch):
    loaders = Loaders(monkeypatch)
    thread = model_preload.start_preload(settings_for("real", True))
    assert isinstance(thread, threading.Thread) and thread.daemon                      # a daemon thread: it never blocks shutdown
    wait_for_thread()
    assert loaders.calls == {"whisper": 1, "detector": 1}
    assert model_preload.models_ready(settings_for("real", True)) is True


def test_models_ready_needs_both_models(monkeypatch):
    s = settings_for("real", False)
    assert model_preload.models_ready(s) is False
    transcriber._transcriber = object()
    assert model_preload.models_ready(s) is False
    vd._detector = object()
    assert model_preload.models_ready(s) is True
    transcriber.unload_transcriber()
    assert model_preload.models_ready(s) is False


# ----------------------------------------------------------------- /health ----
def test_health_in_simulated_mode_says_models_are_not_needed(monkeypatch):
    loaders = Loaders(monkeypatch)
    with server(monkeypatch, settings_for("simulated", True)) as client:
        body = client.get("/health").json()
    assert body["analysis_mode"] == "simulated" and body["models_ready"] is True and body["status"] == "ok"
    assert loaders.calls == {"whisper": 0, "detector": 0}                              # simulated start-up loads nothing


def test_health_reports_models_ready_false_then_true(monkeypatch):
    loaders = Loaders(monkeypatch)
    with server(monkeypatch, settings_for("real", False)) as client:                   # no preload: not loaded yet
        assert client.get("/health").json()["models_ready"] is False
        transcriber._transcriber, vd._detector = object(), object()                    # as if the first analysis had loaded them
        body = client.get("/health").json()
        assert body["models_ready"] is True and body["analysis_mode"] == "real"


def test_health_reveals_no_paths_and_no_model_details(monkeypatch):
    Loaders(monkeypatch)
    with server(monkeypatch, settings_for("real", True)) as client:
        wait_for_thread()
        response = client.get("/health")
    body = response.json()
    assert set(body) == {"status", "database", "server_version", "collections", "missing_collections", "analysis_mode", "models_ready"}
    assert body["models_ready"] is True and isinstance(body["models_ready"], bool)
    text = response.text.lower()
    for leaked in (str(REPO_ROOT).lower(), "huggingface", "wav2vec2", "whisper", "faster", "garystafford", "cache", "\\\\", ".safetensors"):
        assert leaked not in text, leaked


def test_health_stays_fast_while_models_are_still_loading(monkeypatch):
    gate = threading.Event()
    loaders = Loaders(monkeypatch, gate=gate)
    with server(monkeypatch, settings_for("real", True)) as client:
        started = time.perf_counter()
        response = client.get("/health")
        elapsed = time.perf_counter() - started
        assert response.status_code == 200 and response.json()["models_ready"] is False   # Whisper is "loading" (blocked on the gate)
        assert elapsed < 2.0                                                              # the server did not wait for the models
        assert model_preload.PRELOAD_THREAD.is_alive()
        gate.set()                                                                        # loading finishes
        wait_for_thread()
        assert client.get("/health").json()["models_ready"] is True
    assert loaders.calls == {"whisper": 1, "detector": 1}


# ------------------------------------------------- start-up survives failures ----
def test_start_up_survives_both_models_failing_to_load(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    loaders = Loaders(monkeypatch, whisper_error=RuntimeError(f"cannot load {SECRET}"), voice_error=OSError(f"no file {SECRET}"))
    with server(monkeypatch, settings_for("real", True)) as client:                    # the server STARTS
        wait_for_thread()
        response = client.get("/health")
        assert response.status_code == 200 and response.json()["models_ready"] is False
        assert client.get("/users").status_code == 200                                 # and the rest of the API works
    assert loaders.calls == {"whisper": 1, "detector": 1}                              # each was tried: one failing does not stop the other
    ours = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("app."))
    assert "preloading the Whisper model failed (RuntimeError)" in ours and "preloading the voice detector model failed (OSError)" in ours
    assert "private" not in ours and "XYZZY" not in ours and "private" not in response.text    # types only: no message, no path


def test_one_model_failing_does_not_stop_the_other_from_loading(monkeypatch):
    loaders = Loaders(monkeypatch, whisper_error=RuntimeError("x"))
    model_preload.start_preload(settings_for("real", True))
    wait_for_thread()
    assert loaders.calls == {"whisper": 1, "detector": 1} and vd.is_loaded() and not transcriber.is_loaded()
    assert model_preload.models_ready(settings_for("real", True)) is False


def test_the_preload_thread_never_dies_with_a_traceback(monkeypatch):
    class Weird(BaseException):
        pass

    Loaders(monkeypatch, whisper_error=Weird("not even an Exception"))
    model_preload.start_preload(settings_for("real", True))
    wait_for_thread()                                                                  # finished normally, no unhandled error in the thread


def test_a_failed_preload_does_not_stop_the_first_analysis_from_retrying(real, monkeypatch):
    calls = []

    def flaky(settings=None):
        calls.append(1)
        if len(calls) == 1:
            raise TranscriberError("the Whisper model could not be loaded (OSError)")
        return real.whisper

    monkeypatch.setattr(transcriber, "get_transcriber", flaky)
    settings = dataclasses.replace(get_settings(), analysis_mode="real", preload_models=True)
    model_preload._load_all(settings)                                                  # the start-up attempt fails ...
    assert len(calls) == 1
    _, r = analyse(real)                                                               # ... and the first analysis simply tries again
    assert r.status_code == 201 and r.json()["transcript"]["status"] == "completed" and len(calls) == 2


def test_a_model_that_never_loads_gives_a_clean_failed_part_not_a_crash(real, monkeypatch):
    def never(settings=None):
        raise TranscriberError("the Whisper model could not be loaded (OSError)")

    monkeypatch.setattr(transcriber, "get_transcriber", never)
    _, r = analyse(real)
    body = r.json()
    assert r.status_code == 201 and body["transcript"] == {"text": "", "status": "failed"} and body["scam_analysis"]["status"] == "failed"
    assert body["voice_analysis"]["status"] == "completed"
    assert "NOT checked for scam language" in body["risk_assessment"]["explanation"]


def test_the_models_are_loaded_once_whether_preload_or_the_first_request_asks_first(monkeypatch):
    created = []

    class Counting:
        model_name = "counting"

        def __init__(self, settings):
            time.sleep(0.05)
            created.append(1)

    transcriber.unload_transcriber()
    monkeypatch.setattr(transcriber, "_FasterWhisperTranscriber", Counting)
    settings = get_settings()
    threads = [threading.Thread(target=transcriber.get_transcriber, args=(settings,)) for _ in range(4)]   # a preload and three requests at once
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert created == [1]                                                              # one load, never two


def test_importing_the_preload_module_does_not_import_the_ai_packages():
    import subprocess
    import sys

    code = "import sys, app.services.model_preload; print([m for m in ('torch','transformers','faster_whisper') if m in sys.modules])"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(REPO_ROOT), timeout=60)
    assert out.stdout.strip() == "[]", out.stderr


def test_the_preload_module_never_logs_messages_or_paths():
    source = (REPO_ROOT / "app" / "services" / "model_preload.py").read_text(encoding="utf-8")
    assert "print(" not in source and "{exc}" not in source and "str(exc)" not in source
    assert "exc_info" not in source and "log.exception" not in source and "import traceback" not in source   # no message or traceback is logged


def test_real_analysis_still_uses_the_same_loaders():
    assert real_analysis.transcriber is transcriber and real_analysis.voice_detector is vd
