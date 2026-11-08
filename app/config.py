"""Application settings.

Values come from environment variables. If a ".env" file exists in the repository
root it is read first (see ".env.example"); real environment variables win over it.
Every setting has a safe local default, so the app also runs with no .env file.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    # override=False: variables already set in the environment are never replaced.
    load_dotenv(REPO_ROOT / ".env", override=False)
    return Settings(
        mongodb_uri=os.getenv("MONGODB_URI", "mongodb://localhost:27017"),
        mongodb_db_name=os.getenv("MONGODB_DB_NAME", "VoxSentinel"),
        mongodb_timeout_ms=int(os.getenv("MONGODB_TIMEOUT_MS", "3000")),
    )
