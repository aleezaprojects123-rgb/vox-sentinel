"""Only the listed routes may write. Every other route is read-only, and the data must not change."""

from conftest import counts_match_seed

WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# The only write routes so far: uploading an audio file (step 6.4) creates one audio_submissions document,
# and running the simulated analysis (step 6.5) creates one analyses document.
# The web screens add: create a user (Users screen) and add / edit / delete a scam pattern (Scam Patterns screen).
ALLOWED_WRITE_ROUTES = {("POST", "/submissions"), ("POST", "/submissions/{audio_id}/analyses"), ("POST", "/ui/users"),
                        ("POST", "/ui/patterns"), ("PUT", "/ui/patterns/{pattern_id}"), ("DELETE", "/ui/patterns/{pattern_id}")}


def test_only_the_listed_routes_accept_a_write_method(client):
    # The OpenAPI schema lists every real route. (app.routes is not enough: included routers
    # appear there as opaque wrapper objects, which would make this check pass without looking.)
    paths = client.get("/openapi.json").json()["paths"]
    assert len(paths) >= 9  # health + the 7 read endpoints + the upload endpoint
    found = {(method.upper(), path) for path, item in paths.items() for method in item if method.upper() in WRITE_METHODS}
    assert found == ALLOWED_WRITE_ROUTES


def test_other_write_requests_are_rejected_with_405(client, users_by_email):
    user_id = users_by_email["daniel.okafor@example.com"]["_id"]
    assert client.post("/users", json={"name": "x"}).status_code == 405
    assert client.delete(f"/users/{user_id}").status_code == 405
    assert client.put("/analyses", json={}).status_code == 405
    assert client.post("/analyses", json={}).status_code == 405
    assert client.delete("/submissions/000000000000000000000000").status_code == 405


def test_document_counts_are_unchanged_after_the_tests(client):
    assert counts_match_seed(client.get("/health").json()["collections"])
