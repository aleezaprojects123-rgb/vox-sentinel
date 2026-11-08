"""GET /users and GET /users/{user_id}  (mirror db/queries/02_filtering.js F1, 01_crud.js R1)"""

from conftest import ISO_UTC, OBJECT_ID


def test_list_users_returns_the_five_seed_users_oldest_first(client):
    body = client.get("/users").json()
    assert body["count"] == 5
    assert len(body["items"]) == 5
    dates = [u["created_at"] for u in body["items"]]
    assert dates == sorted(dates)
    assert body["items"][0]["email"] == "amina.rahman@example.com"


def test_user_fields_are_json_text(client):
    user = client.get("/users").json()["items"][0]
    assert set(user) == {"_id", "name", "email", "created_at"}
    assert OBJECT_ID.match(user["_id"])  # ObjectId as string
    assert ISO_UTC.match(user["created_at"])  # date as ISO text


def test_filter_users_by_exact_email(client):
    body = client.get("/users", params={"email": "daniel.okafor@example.com"}).json()
    assert body["count"] == 1
    assert body["items"][0]["name"] == "Daniel Okafor"
    assert client.get("/users", params={"email": "nobody@example.com"}).json()["count"] == 0


def test_get_one_user(client, users_by_email):
    daniel = users_by_email["daniel.okafor@example.com"]
    r = client.get(f"/users/{daniel['_id']}")
    assert r.status_code == 200
    assert r.json() == daniel


def test_get_unknown_user_is_404(client):
    assert client.get("/users/000000000000000000000000").status_code == 404


def test_get_user_with_malformed_id_is_422(client):
    assert client.get("/users/not-an-id").status_code == 422
