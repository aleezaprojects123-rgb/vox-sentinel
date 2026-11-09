"""Where AI model files are cached. They must live in the normal Hugging Face cache, never inside the repository."""

from __future__ import annotations

from pathlib import Path

from app.config import REPO_ROOT


def cache_dir_inside_repo() -> Path | None:
    """The Hugging Face cache folder if it is configured to be inside the repository (it must never be), else None."""
    from huggingface_hub import constants

    cache = Path(constants.HF_HUB_CACHE).resolve()
    return cache if cache == REPO_ROOT or REPO_ROOT in cache.parents else None
