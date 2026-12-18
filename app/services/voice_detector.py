"""Voice authenticity detector (Phase 7, step 7.3).

detect_voice(wav16k_path) returns the `voice_analysis` sub-document of an `analyses` document, exactly as the analyses
validator (db/schemas/validators.js) and docs/database-design.md section 4.3 allow, and nothing else:

    { "label": "likely_genuine" | "likely_synthetic" | "uncertain", "confidence": 0.0-1.0, "model_name": str,
      "status": "completed" }                               (confidence is absent when the status is not completed)

It is NOT wired into the analysis endpoint yet and never touches the database.

THE MODEL  garystafford/wav2vec2-deepfake-voice-detector (Apache-2.0): a wav2vec2 classifier, about 0.3 billion parameters,
label 0 = real, label 1 = fake. It expects 16 kHz mono audio and works best on clips of about 2.5 to 13 seconds. Its
training data is small (1,866 clips from 14 source videos and 6 text-to-speech services), so its accuracy on other voices,
phone audio or newer voice-cloning systems is UNKNOWN. A model score is a likelihood, never a certainty.

HOW IT WORKS (all numbers are configurable, see Settings in app/config.py and .env.example)
  1. Input must be a 16 kHz mono 16-bit WAV (make one with app/utils/media.py). Anything else gives status "failed".
  2. Only the FIRST `voice_max_seconds` (default 15) are read.
  3. That part is cut into n = ceil(seconds / voice_window_seconds) EQUAL windows (default: at most 10 s each, so 15 s
     gives 2 windows of 7.5 s and 10 s gives one window). Equal pieces avoid a tiny, unreliable last window.
  4. The model gives each window a fake probability (softmax of its two outputs). The result is their average
     (all windows are the same length, so this is also the duration-weighted average).
  5. Mapping to a label (PROVISIONAL thresholds, to be evaluated on real recordings):
         average fake probability >= 0.85   -> likely_synthetic   (confidence = that probability)
         average fake probability <= 0.15   -> likely_genuine     (confidence = 1 - that probability)
         anything in between                -> uncertain          (confidence = the larger of p and 1 - p)
     `confidence` therefore means "how strongly the model leans the way the label says", like the seed data.
  6. If anything goes wrong (the model cannot be loaded or run, the file is not a usable WAV, it is shorter than 1 second,
     it is silent, or the model returns an invalid number), the result is status "failed" with the neutral placeholder
     label "uncertain" and NO confidence. Nothing is guessed. The label of a failed result must never be used as evidence
     (the validator requires some label; assess_risk() ignores the label of a check that did not complete).

The model is loaded ONCE, lazily (on the first call, not at import), and reused. The first load also downloads the weights
(about 1.2 GB) into the normal Hugging Face cache, never into the repository.
"""

from __future__ import annotations

import logging
import math
import os
import threading
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from app.config import Settings, get_settings
from app.utils.model_cache import cache_dir_inside_repo

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
log = logging.getLogger("app.voice_detector")

SAMPLE_RATE = 16000
MIN_SECONDS = 1.0       # shorter recordings cannot be judged
SILENCE_RMS = 1e-4      # a recording quieter than this (full scale = 1.0) is treated as silent
FAILED_LABEL = "uncertain"  # placeholder: the validator requires a label even when status is "failed"


class VoiceDetectorError(Exception):
    """The detector could not produce a result. detect_voice() turns this into status "failed"."""


class Detector(Protocol):
    model_name: str

    def fake_probability(self, samples: np.ndarray) -> float: ...


@dataclass(frozen=True)
class Scored:
    """Everything detect_voice() decides from, for tools and tests (the validator allows none of it in voice_analysis)."""

    fake_probability: float          # the average over the windows
    window_probabilities: list[float]
    window_seconds: list[float]
    seconds_analysed: float
    seconds_in_file: float
    model_name: str


# --------------------------------------------------------------- the model ----
class _TransformersDetector:
    """The real model. torch and transformers are imported only when it is created (never at import of this module)."""

    def __init__(self, model_id: str):
        inside = cache_dir_inside_repo()
        if inside is not None:
            raise VoiceDetectorError(f"the Hugging Face cache ({inside}) is inside the repository; model files must never be stored there")
        import torch
        from transformers import AutoFeatureExtractor, AutoModelForAudioClassification

        self._torch = torch
        self.feature_extractor = AutoFeatureExtractor.from_pretrained(model_id)
        self.model = AutoModelForAudioClassification.from_pretrained(model_id)
        self.model.eval()
        label2id = {str(k).lower(): v for k, v in self.model.config.label2id.items()}
        if "fake" not in label2id:
            raise VoiceDetectorError(f"the model has no 'fake' label (labels: {sorted(label2id)})")
        self.fake_index = int(label2id["fake"])
        revision = getattr(self.model.config, "_commit_hash", None)
        self.model_name = f"{model_id}@{revision[:8]}" if revision else model_id

    def fake_probability(self, samples: np.ndarray) -> float:
        torch = self._torch
        inputs = self.feature_extractor(samples, sampling_rate=SAMPLE_RATE, return_tensors="pt", padding=True)
        with torch.inference_mode():
            logits = self.model(**inputs).logits
        return float(torch.softmax(logits, dim=-1)[0][self.fake_index].item())


class _AveragedDetector:
    """Two models on the same audio; the fake probability is the plain average of theirs."""

    def __init__(self, first: Detector, second: Detector):
        self.detectors = (first, second)
        self.model_name = f"{first.model_name} + {second.model_name}"

    def fake_probability(self, samples: np.ndarray) -> float:
        return sum(d.fake_probability(samples) for d in self.detectors) / len(self.detectors)


_detector: Detector | None = None
_detector_lock = threading.Lock()


def get_detector(settings: Settings | None = None) -> Detector:
    """The shared detector: loaded on first use, then reused. Raises VoiceDetectorError if it cannot be loaded."""
    global _detector
    if _detector is None:
        with _detector_lock:
            if _detector is None:
                settings = settings or get_settings()
                try:
                    detector = _TransformersDetector(settings.voice_model)
                    if settings.voice_model_second:  # if either model cannot be loaded, the voice check fails (no silent fallback)
                        detector = _AveragedDetector(detector, _TransformersDetector(settings.voice_model_second))
                    _detector = detector
                except VoiceDetectorError:
                    raise
                except Exception as exc:  # download failure, missing files, out of memory, broken install ... (type only: messages can hold paths)
                    raise VoiceDetectorError(f"the model could not be loaded ({type(exc).__name__})") from exc
    return _detector


def is_loaded() -> bool:
    """True once the voice detector model is in memory (nothing else is revealed)."""
    return _detector is not None


def unload_detector() -> None:
    """Forget the loaded model (frees its memory)."""
    global _detector
    with _detector_lock:
        _detector = None


# ---------------------------------------------------------------- the audio ----
def read_wav16k(path: Path | str, max_seconds: float) -> tuple[np.ndarray, float]:
    """The first `max_seconds` of a 16 kHz mono 16-bit WAV as float32 in [-1, 1], plus the file's full length in seconds."""
    try:
        with wave.open(str(path), "rb") as handle:
            if handle.getframerate() != SAMPLE_RATE or handle.getnchannels() != 1 or handle.getsampwidth() != 2:
                raise VoiceDetectorError(
                    f"expected a 16 kHz mono 16-bit WAV, got {handle.getframerate()} Hz, {handle.getnchannels()} channel(s), "
                    f"{handle.getsampwidth() * 8}-bit")
            total = handle.getnframes()
            raw = handle.readframes(min(total, int(max_seconds * SAMPLE_RATE)))
    except (wave.Error, EOFError, OSError) as exc:  # the type only: an OSError message contains the file path
        raise VoiceDetectorError(f"the file could not be read as a WAV ({type(exc).__name__})") from exc
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    return samples, total / SAMPLE_RATE


def split_windows(samples: np.ndarray, window_seconds: float) -> list[np.ndarray]:
    """Cut audio into n equal windows, n = ceil(length / window_seconds), so no window is longer than window_seconds."""
    n = max(1, math.ceil(len(samples) / (window_seconds * SAMPLE_RATE)))
    bounds = [round(i * len(samples) / n) for i in range(n + 1)]
    return [samples[bounds[i]:bounds[i + 1]] for i in range(n)]


def label_for_probability(fake_probability: float, settings: Settings) -> tuple[str, float]:
    """(label, confidence) for an average fake probability, using the PROVISIONAL thresholds of the settings."""
    p = fake_probability
    if p >= settings.voice_synthetic_threshold:
        return "likely_synthetic", p
    if p <= settings.voice_genuine_threshold:
        return "likely_genuine", 1.0 - p
    return "uncertain", max(p, 1.0 - p)


# --------------------------------------------------------------- the result ----
def score_audio(wav16k_path: Path | str, settings: Settings | None = None) -> Scored:
    """Run the model on the first seconds of a 16 kHz mono WAV and return the details. Raises VoiceDetectorError."""
    settings = settings or get_settings()
    samples, seconds_in_file = read_wav16k(wav16k_path, settings.voice_max_seconds)
    seconds = len(samples) / SAMPLE_RATE
    if seconds < MIN_SECONDS:
        raise VoiceDetectorError(f"the recording is too short ({seconds:.2f} s; at least {MIN_SECONDS:g} s are needed)")
    if float(np.sqrt(np.mean(np.square(samples)))) < SILENCE_RMS:
        raise VoiceDetectorError("the recording is silent")

    detector = get_detector(settings)
    windows = split_windows(samples, settings.voice_window_seconds)
    probabilities = []
    for window in windows:
        try:
            p = float(detector.fake_probability(window))
        except VoiceDetectorError:
            raise
        except Exception as exc:  # type only: the message could hold a path or text
            raise VoiceDetectorError(f"the model failed on a window ({type(exc).__name__})") from exc
        if not math.isfinite(p) or not 0.0 <= p <= 1.0:
            raise VoiceDetectorError(f"the model returned an invalid probability: {p!r}")
        probabilities.append(p)

    lengths = [len(w) / SAMPLE_RATE for w in windows]
    average = sum(p * n for p, n in zip(probabilities, lengths)) / sum(lengths)  # duration-weighted (equal windows: the plain mean)
    return Scored(average, probabilities, lengths, seconds, seconds_in_file, detector.model_name)


def detect_voice(wav16k_path: Path | str, settings: Settings | None = None) -> dict[str, Any]:
    """The `voice_analysis` sub-document for a 16 kHz mono WAV (see the module docstring). Never raises for bad input."""
    settings = settings or get_settings()
    try:
        scored = score_audio(wav16k_path, settings)
    except VoiceDetectorError as exc:
        log.warning("voice detection failed: %s", exc)
        return {"label": FAILED_LABEL, "model_name": settings.voice_model, "status": "failed"}
    except Exception:  # anything unexpected: still a clean "failed", never a guess
        log.exception("voice detection failed unexpectedly")
        return {"label": FAILED_LABEL, "model_name": settings.voice_model, "status": "failed"}
    label, confidence = label_for_probability(scored.fake_probability, settings)
    return {"label": label, "confidence": float(confidence), "model_name": scored.model_name, "status": "completed"}
