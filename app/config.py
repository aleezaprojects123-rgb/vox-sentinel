"""Application settings.

Values come from environment variables. If a ".env" file exists in the repository
root it is read first (see ".env.example"); real environment variables win over it.
Every setting has a safe local default, so the app also runs with no .env file.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath

from dotenv import load_dotenv

# Repository root = the folder that contains "app/".
REPO_ROOT = Path(__file__).resolve().parent.parent

# The four collections of the approved design (docs/database-design.md, section 2).
APPROVED_COLLECTIONS = ("users", "audio_submissions", "analyses", "scam_patterns")


@dataclass(frozen=True)
class Settings:
    mongodb_uri: str
    mongodb_db_name: str
    mongodb_timeout_ms: int
    # Uploads (step 6.4)
    max_upload_mb: int = 25
    # Folder for raw audio, relative to the repository root, with forward slashes.
    # The same relative path is what audio_submissions.audio_url stores.
    upload_dir: str = "app/uploads"
    # FFmpeg / ffprobe (step 7.1). None means "look for the program on PATH".
    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None
    media_timeout_s: int = 60  # how long one ffmpeg / ffprobe call may run
    # Analysis mode (step 7.6): "simulated" (the default, placeholder results) or "real" (Whisper + voice detector + rules).
    analysis_mode: str = "simulated"
    # Step 7.8: with ANALYSIS_MODE=real, load Whisper and the voice detector in the background when the server starts.
    preload_models: bool = False
    # Whisper (step 7.6): speech-to-text for the real mode.
    whisper_model: str = "small"
    whisper_compute_type: str = "int8"
    whisper_beam_size: int = 5
    whisper_language: str | None = None   # None: let Whisper detect the language
    # Voice detector (step 7.3). The thresholds are PROVISIONAL (see app/README.md).
    voice_model: str = "garystafford/wav2vec2-deepfake-voice-detector"
    voice_model_second: str | None = None  # optional: score with both models and average them
    voice_max_seconds: float = 15.0        # only the first N seconds of a recording are analysed
    voice_window_seconds: float = 10.0     # windows are at most this long (equal-sized pieces of the analysed part)
    voice_synthetic_threshold: float = 0.85  # fake probability >= this: likely_synthetic
    voice_genuine_threshold: float = 0.15    # fake probability <= this: likely_genuine (in between: uncertain)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


def _clean_upload_dir(value: str) -> str:
    """The upload folder must be a relative path that stays inside the repository."""
    path = PurePosixPath(value.replace("\\", "/"))
    parts = [part for part in path.parts if part != "."]
    if path.is_absolute() or not parts or ".." in parts or ":" in parts[0]:
        raise ValueError("UPLOAD_DIR must be a relative path inside the repository, e.g. app/uploads")
    return "/".join(parts)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    # override=False: variables already set in the environment are never replaced.
    load_dotenv(REPO_ROOT / ".env", override=False)
    max_mb = int(os.getenv("MAX_UPLOAD_MB", "25"))
    if max_mb < 1:
        raise ValueError("MAX_UPLOAD_MB must be at least 1")
    media_timeout = int(os.getenv("MEDIA_TIMEOUT_SECONDS", "60"))
    if media_timeout < 1:
        raise ValueError("MEDIA_TIMEOUT_SECONDS must be at least 1")
    voice_max = float(os.getenv("VOICE_MAX_SECONDS", "15"))
    voice_window = float(os.getenv("VOICE_WINDOW_SECONDS", "10"))
    synthetic_at = float(os.getenv("VOICE_SYNTHETIC_THRESHOLD", "0.85"))
    genuine_at = float(os.getenv("VOICE_GENUINE_THRESHOLD", "0.15"))
    if voice_max <= 0 or voice_window <= 0:
        raise ValueError("VOICE_MAX_SECONDS and VOICE_WINDOW_SECONDS must be greater than 0")
    if not (0.0 < genuine_at < synthetic_at < 1.0):
        raise ValueError("VOICE thresholds must satisfy 0 < VOICE_GENUINE_THRESHOLD < VOICE_SYNTHETIC_THRESHOLD < 1")
    mode = (os.getenv("ANALYSIS_MODE") or "simulated").strip().lower()
    if mode not in ("simulated", "real"):
        raise ValueError('ANALYSIS_MODE must be "simulated" or "real"')
    preload_text = (os.getenv("PRELOAD_MODELS") or "false").strip().lower()
    if preload_text not in ("true", "false", "1", "0", "yes", "no"):
        raise ValueError('PRELOAD_MODELS must be "true" or "false"')
    beam = int(os.getenv("WHISPER_BEAM_SIZE", "5"))
    if beam < 1:
        raise ValueError("WHISPER_BEAM_SIZE must be at least 1")
    return Settings(
        mongodb_uri=os.getenv("MONGODB_URI", "mongodb://localhost:27017"),
        mongodb_db_name=os.getenv("MONGODB_DB_NAME", "VoxSentinel"),
        mongodb_timeout_ms=int(os.getenv("MONGODB_TIMEOUT_MS", "3000")),
        max_upload_mb=max_mb,
        upload_dir=_clean_upload_dir(os.getenv("UPLOAD_DIR", "app/uploads")),
        ffmpeg_path=(os.getenv("FFMPEG_PATH") or "").strip() or None,
        ffprobe_path=(os.getenv("FFPROBE_PATH") or "").strip() or None,
        media_timeout_s=media_timeout,
        analysis_mode=mode,
        preload_models=preload_text in ("true", "1", "yes"),
        whisper_model=(os.getenv("WHISPER_MODEL") or "").strip() or "small",
        whisper_compute_type=(os.getenv("WHISPER_COMPUTE_TYPE") or "").strip() or "int8",
        whisper_beam_size=beam,
        whisper_language=(os.getenv("WHISPER_LANGUAGE") or "").strip().lower() or None,
        voice_model=(os.getenv("VOICE_DETECTOR_MODEL") or "").strip() or "garystafford/wav2vec2-deepfake-voice-detector",
        voice_model_second=(os.getenv("VOICE_DETECTOR_SECOND_MODEL") or "").strip() or None,
        voice_max_seconds=voice_max,
        voice_window_seconds=voice_window,
        voice_synthetic_threshold=synthetic_at,
        voice_genuine_threshold=genuine_at,
    )
