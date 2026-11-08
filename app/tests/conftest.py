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
