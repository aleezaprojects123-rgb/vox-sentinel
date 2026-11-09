"""Optional model preloading at server start (Phase 7, step 7.8).

With ANALYSIS_MODE=real and PRELOAD_MODELS=true, start_preload() loads Whisper and the voice detector in a BACKGROUND thread
when the server starts, so the server answers /health straight away and the first analysis does not have to wait about a minute
for the models. The models are the same shared, lazily created singletons the analysis already uses, so there is never a
second copy: if a request arrives while the preload is still running, it simply waits for the same load to finish.

  * Simulated mode, or PRELOAD_MODELS=false (the default): nothing is loaded and no thread is started.
  * If a model cannot be loaded the server still starts. The failure is logged by exception TYPE only (never a path or a
    message) and the analysis later reports that part as failed, exactly as without preloading (it retries the load).
  * models_ready() is what /health reports: True when no models are needed (simulated mode) or when both are in memory.
    It reveals no paths and no model details.
"""

from __future__ import annotations

import logging
import threading

from app.config import Settings
from app.services import transcriber, voice_detector

log = logging.getLogger("app.preload")

PRELOAD_THREAD: threading.Thread | None = None  # the most recent preload thread (tests join it)


def models_ready(settings: Settings) -> bool:
    """True when the analysis needs no models (simulated mode) or both models are loaded."""
    if settings.analysis_mode != "real":
        return True
    return transcriber.is_loaded() and voice_detector.is_loaded()


def _load_all(settings: Settings) -> None:
    # Each model is tried on its own: one failing must not stop the other (the two paths are independent).
    for name, load in (("Whisper", transcriber.get_transcriber), ("voice detector", voice_detector.get_detector)):
        try:
            load(settings)
        except BaseException as exc:  # never let a background thread die with a traceback or take the server down
            log.warning("preloading the %s model failed (%s); it will be retried by the first analysis", name, type(exc).__name__)
    log.info("model preload finished: %s", "ready" if models_ready(settings) else "not ready")


def start_preload(settings: Settings) -> threading.Thread | None:
    """Start loading the models in the background if the settings ask for it. Returns the thread, or None if nothing was started."""
    global PRELOAD_THREAD
    if settings.analysis_mode != "real" or not settings.preload_models:
        return None
    thread = threading.Thread(target=_load_all, args=(settings,), name="model-preload", daemon=True)
    PRELOAD_THREAD = thread
    thread.start()
    return thread
