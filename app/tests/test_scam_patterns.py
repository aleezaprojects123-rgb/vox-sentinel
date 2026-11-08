"""GET /scam-patterns  (mirrors db/queries/02_filtering.js F12a and 05_array_queries.js A18)"""

import pytest


def test_list_all_patterns_sorted_by_name(client):
    # 02_filtering.js F12a: 8 patterns, all language en, sorted by name.
    body = client.get("/scam-patterns").json()
    assert body["count"] == 8
    names = [p["name"] for p in body["items"]]
    assert names == sorted(names)
    # 05_array_queries.js "pview": name, category, severity, keywords (plus _id).
    assert set(body["items"][0]) == {"_id", "name", "category", "severity", "keywords"}
    assert isinstance(body["items"][0]["keywords"], list)


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"language": "en"}, 8),  # 02_filtering.js F12a
        ({"language": "ur"}, 0),  # F12b: nothing other than en
        ({"category": "impersonation", "severity": "high"}, 1),  # 05_array_queries.js A18
        ({"category": "impersonation"}, 2),  # bank impersonation + family member in trouble
        ({"severity": "high"}, 5),  # counted in mongosh
    ],
)
def test_filters(client, params, expected):
    assert client.get("/scam-patterns", params=params).json()["count"] == expected


def test_invalid_severity_is_422(client):
    assert client.get("/scam-patterns", params={"severity": "critical"}).status_code == 422
