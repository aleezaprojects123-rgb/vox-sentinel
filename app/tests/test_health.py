"""GET /health"""

from conftest import counts_match_seed


def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["database"] == "VoxSentinel"
    assert counts_match_seed(body["collections"])  # 5 / 10 / 10 and 8 patterns (or 8 plus the extras)
    assert body["missing_collections"] == []
    assert "mongodb://" not in r.text  # the connection string is never returned
