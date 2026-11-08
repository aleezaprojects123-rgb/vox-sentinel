"""Step 6.3 is read-only: no route may accept a write, and the data must not change."""

from conftest import SEED_COUNTS

READ_METHODS = {"GET", "HEAD", "OPTIONS"}
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def test_no_route_accepts_a_write_method(client):
    from app.main import app

    for route in app.routes:
        methods = getattr(route, "methods", None)
        if methods:
            assert not (methods & WRITE_METHODS), f"{route.path} accepts {methods & WRITE_METHODS}"


def test_write_requests_are_rejected_with_405(client, users_by_email):
    user_id = users_by_email["daniel.okafor@example.com"]["_id"]
    assert client.post("/users", json={"name": "x"}).status_code == 405
    assert client.delete(f"/users/{user_id}").status_code == 405
    assert client.put("/analyses", json={}).status_code == 405


def test_document_counts_are_unchanged_after_the_tests(client):
    assert client.get("/health").json()["collections"] == SEED_COUNTS
