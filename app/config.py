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
    return Settings(
        mongodb_uri=os.getenv("MONGODB_URI", "mongodb://localhost:27017"),
        mongodb_db_name=os.getenv("MONGODB_DB_NAME", "VoxSentinel"),
        mongodb_timeout_ms=int(os.getenv("MONGODB_TIMEOUT_MS", "3000")),
        max_upload_mb=max_mb,
        upload_dir=_clean_upload_dir(os.getenv("UPLOAD_DIR", "app/uploads")),
        ffmpeg_path=(os.getenv("FFMPEG_PATH") or "").strip() or None,
        ffprobe_path=(os.getenv("FFPROBE_PATH") or "").strip() or None,
        media_timeout_s=media_timeout,
    )
