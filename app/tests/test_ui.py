"""The queries behind the web screens. Read-only tests (GET and refused input only), against the seed data."""

from __future__ import annotations


def test_records_join_the_submission_and_user(client):
    body = client.get("/ui/records").json()
    assert body["total"] == 10
    for record in body["items"]:
        assert record["fileName"] and record["userName"] != "Unknown" and record["riskLevel"] in ("Safe", "Suspicious", "High Risk")
        assert client.get(f"/ui/records/{record['id']}").json() == record
    assert client.get("/ui/records/000000000000000000000000").status_code == 404


def test_search_filters_and_pages(client):
    everything = client.get("/ui/search?page_size=100").json()
    high = client.get("/ui/search", params={"risk": "High Risk", "page_size": 100}).json()
    assert everything["total"] == 10
    assert high["total"] == sum(r["riskLevel"] == "High Risk" for r in everything["items"])
    assert len(client.get("/ui/search?page=3&page_size=4").json()["items"]) == 2
    assert client.get("/ui/search?date_from=2099-01-01").json() == {"total": 0, "items": []}
    assert client.get("/ui/categories").status_code == 200


def test_history_counts_add_up_to_the_ten_analyses(client, users_by_email):
    total = 0
    for user in users_by_email.values():
        body = client.get(f"/ui/history/{user['_id']}?limit=50").json()
        assert body["total"] == len(body["items"]) == sum(body["counts"].values())
        total += body["total"]
    assert total == 10


def test_dashboard_totals_agree(client):
    body = client.get("/ui/dashboard").json()
    assert body["total"] == 10 == sum(body["risk"].values()) == sum(m["total"] for m in body["months"])
    assert body["userCount"] == 5 and len(body["recentHigh"]) <= 4


def test_users_and_patterns_screens(client):
    users = client.get("/ui/users?q=daniel").json()
    assert users["total"] == 5 and [u["name"] for u in users["items"]] == ["Daniel Okafor"]
    assert client.get("/ui/users?q=.*").json()["items"] == []  # search text is not a regular expression
    patterns = client.get("/ui/patterns").json()
    assert len(patterns["items"]) == patterns["total"] == sum(patterns["bySeverity"].values())


def test_bad_input_is_refused_without_writing(client):
    assert client.post("/ui/users", json={"name": "A", "email": "a@example.com"}).status_code == 422
    assert client.post("/ui/users", json={"name": "Again", "email": "daniel.okafor@example.com"}).status_code == 409
    assert client.post("/ui/patterns", json={"name": "x", "category": "y", "keywords": [" "], "severity": "low",
                                             "language": "en"}).status_code == 422
    assert client.delete("/ui/patterns/000000000000000000000000").status_code == 404
