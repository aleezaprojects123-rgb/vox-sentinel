"""Shared test setup.

These tests call the real API against the real, seeded VoxSentinel database. They only
send GET requests, so nothing is ever written to MongoDB. If MongoDB is not running or
the Phase 2 seed data is not in place, every test is skipped with an explanation.

Run from the repository root:  .venv\\Scripts\\python.exe -m pytest app/tests
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

# Make "import app" work no matter where pytest is started from.
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

# Counts of the unmodified Phase 2 seed data (db/seed/01_seed.js, db/seed/02_verify.js).
SEED_COUNTS = {"users": 5, "audio_submissions": 10, "analyses": 10, "scam_patterns": 8}

OBJECT_ID = re.compile(r"^[0-9a-f]{24}$")
ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def pytest_configure(config):
    config.addinivalue_line("markers", "real_ffprobe: run this test with the real ffprobe (the default is 'ffprobe unavailable')")


@pytest.fixture(autouse=True)
def _ffprobe_unavailable_by_default(request, monkeypatch):
    """Since step 7.1 the upload prefers ffprobe's values when ffprobe exists on the computer.

    The tests written before that step describe the mutagen-only behaviour (sample_rate_source "file_header" /
    "opus_decoder_default"), which must keep working exactly as before when ffprobe is unavailable. So every test
    runs with ffprobe "unavailable" unless it is marked @pytest.mark.real_ffprobe. This also makes the older
    tests give the same result on a computer without FFmpeg.
    """
    if request.node.get_closest_marker("real_ffprobe"):
        return
    from app.utils import media

    def unavailable(path, *, settings=None, timeout=None):
        raise media.MediaToolUnavailable("ffprobe is switched off for this test")

    monkeypatch.setattr("app.utils.media.probe_audio", unavailable)


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        health = test_client.get("/health")
        if health.status_code != 200:
            pytest.skip(f"MongoDB / VoxSentinel not ready: {health.json()}", allow_module_level=False)
        counts = health.json()["collections"]
        if counts != SEED_COUNTS:
            pytest.skip(f"Database is not the unmodified Phase 2 seed data: {counts}")
        yield test_client
        # The upload tests write; they must remove everything they create.
        final = test_client.get("/health").json()["collections"]
        assert final == SEED_COUNTS, f"the tests left documents behind in VoxSentinel: {final}"


@pytest.fixture(scope="session")
def users_by_email(client):
    items = client.get("/users").json()["items"]
    return {u["email"]: u for u in items}


@pytest.fixture(scope="session")
def submissions_by_name(client, users_by_email):
    """All 10 submissions keyed by file name, collected through each user's history."""
    found = {}
    for user in users_by_email.values():
        for sub in client.get(f"/users/{user['_id']}/submissions").json()["items"]:
            found[sub["file_name"]] = sub
    return found
