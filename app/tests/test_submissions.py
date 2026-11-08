"""Submission endpoints  (mirror db/queries/02_filtering.js F1, 01_crud.js R1)"""

from conftest import ISO_UTC, OBJECT_ID


def test_users_submission_history_matches_f1(client, users_by_email):
    # 02_filtering.js F1: Daniel Okafor has 2 submissions, oldest first.
    daniel = users_by_email["daniel.okafor@example.com"]
    body = client.get(f"/users/{daniel['_id']}/submissions").json()
    assert body["count"] == 2
    dates = [s["created_at"] for s in body["items"]]
    assert dates == sorted(dates)
    # F1 projection: file_name, source_app, created_at (plus _id).
    assert set(body["items"][0]) == {"_id", "file_name", "source_app", "created_at"}
    assert OBJECT_ID.match(body["items"][0]["_id"])
    assert ISO_UTC.match(body["items"][0]["created_at"])


def test_all_ten_submissions_are_reachable_through_the_five_users(submissions_by_name):
    assert len(submissions_by_name) == 10


def test_history_of_unknown_user_is_404(client):
    assert client.get("/users/000000000000000000000000/submissions").status_code == 404


def test_history_with_malformed_user_id_is_422(client):
    assert client.get("/users/xyz/submissions").status_code == 422


def test_get_one_submission_returns_all_stored_fields(client, submissions_by_name, users_by_email):
    sub_id = submissions_by_name["bank_call_recording.wav"]["_id"]
    r = client.get(f"/submissions/{sub_id}")
    assert r.status_code == 200
    body = r.json()
    for field in ("user_id", "audio_url", "file_name", "file_hash", "duration", "file_size",
                  "sample_rate", "channels", "source_app", "created_at"):
        assert field in body
    assert OBJECT_ID.match(body["user_id"])
    assert body["user_id"] in {u["_id"] for u in users_by_email.values()}
    assert ISO_UTC.match(body["created_at"])
    assert len(body["file_hash"]) == 64


def test_get_unknown_submission_is_404(client):
    assert client.get("/submissions/000000000000000000000000").status_code == 404


def test_get_submission_with_malformed_id_is_422(client):
    assert client.get("/submissions/12345").status_code == 422
