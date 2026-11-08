"""GET /health"""

from conftest import SEED_COUNTS


def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["database"] == "VoxSentinel"
    assert body["collections"] == SEED_COUNTS
    assert body["missing_collections"] == []
    assert "mongodb://" not in r.text  # the connection string is never returned
