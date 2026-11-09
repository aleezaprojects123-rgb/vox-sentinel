"""Speech-to-text with faster-whisper (Phase 7, step 7.6).

`get_transcriber(settings).transcribe(wav_path)` returns a Transcript (text, detected language, segments with start times).
The model is loaded ONCE, lazily (on the first call, never at import) and reused. faster-whisper is imported only when the
model is created, so importing this module is cheap and works without the AI packages installed.

The first load also downloads the model into the normal Hugging Face cache (small: 461 MB), never into the repository.
Nothing here logs or returns transcript text or file paths in error messages.
"""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.config import Settings, get_settings
from app.utils.model_cache import cache_dir_inside_repo

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
log = logging.getLogger("app.transcriber")


class TranscriberError(Exception):
    """The model could not be loaded or run. The message never contains transcript text or file paths."""


@dataclass(frozen=True)
class Transcript:
    text: str                            # all segments joined; "" when no speech was found
    language: str | None                 # as detected by Whisper, e.g. "en"
    segments: list[dict[str, Any]]       # [{"start": seconds, "end": seconds, "text": str}]


class Transcriber(Protocol):
    model_name: str

    def transcribe(self, wav_path: Path | str) -> Transcript: ...


class _FasterWhisperTranscriber:
    def __init__(self, settings: Settings):
        inside = cache_dir_inside_repo()
        if inside is not None:
            raise TranscriberError("the Hugging Face cache is configured inside the repository; model files must never be stored there")
        from faster_whisper import WhisperModel

        self.model_name = settings.whisper_model
        self._beam_size = settings.whisper_beam_size
        self._language = settings.whisper_language
        self._model = WhisperModel(settings.whisper_model, device="cpu", compute_type=settings.whisper_compute_type)

    def transcribe(self, wav_path: Path | str) -> Transcript:
        segments, info = self._model.transcribe(str(wav_path), beam_size=self._beam_size, language=self._language, vad_filter=False)
        pieces = [{"start": float(s.start), "end": float(s.end), "text": s.text} for s in segments]  # the generator does the work here
        text = " ".join(p["text"].strip() for p in pieces if p["text"].strip()).strip()
        return Transcript(text=text, language=getattr(info, "language", None), segments=pieces)


_transcriber: Transcriber | None = None
_transcriber_lock = threading.Lock()


def get_transcriber(settings: Settings | None = None) -> Transcriber:
    """The shared transcriber: loaded on first use, then reused. Raises TranscriberError if it cannot be loaded."""
    global _transcriber
    if _transcriber is None:
        with _transcriber_lock:
            if _transcriber is None:
                settings = settings or get_settings()
                try:
                    _transcriber = _FasterWhisperTranscriber(settings)
                except TranscriberError:
                    raise
                except Exception as exc:  # download failure, missing files, out of memory, broken install ...
                    raise TranscriberError(f"the Whisper model could not be loaded ({type(exc).__name__})") from exc
    return _transcriber


def is_loaded() -> bool:
    """True once the Whisper model is in memory (nothing else is revealed)."""
    return _transcriber is not None


def unload_transcriber() -> None:
    """Forget the loaded model (frees its memory)."""
    global _transcriber
    with _transcriber_lock:
        _transcriber = None
