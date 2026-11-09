"""GET /scam-patterns  (mirrors db/queries/02_filtering.js F12a and 05_array_queries.js A18)

The catalogue holds Aleeza's 8 seed patterns (ids a4...) and, once db/seed/03_extra_patterns.js has been run, the extra patterns
(ids a5...). These tests check the SEED patterns by their ids, so they give the same answer before and after the extras are
inserted, and they check that the total is either 8 or 8 plus the number of extras.
"""

import pytest

from conftest import ALLOWED_PATTERN_COUNTS, SEED_PATTERN_ID_PREFIX


def seed_only(items):
    return [p for p in items if p["_id"].startswith(SEED_PATTERN_ID_PREFIX)]


def test_list_all_patterns_sorted_by_name(client):
    # 02_filtering.js F12a: the 8 seed patterns, all language en, sorted by name (plus the extras, if they have been inserted).
    body = client.get("/scam-patterns").json()
    assert body["count"] in ALLOWED_PATTERN_COUNTS
    assert len(seed_only(body["items"])) == 8
    names = [p["name"] for p in body["items"]]
    assert names == sorted(names)
    # 05_array_queries.js "pview": name, category, severity, keywords (plus _id).
    assert set(body["items"][0]) == {"_id", "name", "category", "severity", "keywords"}
    assert isinstance(body["items"][0]["keywords"], list)


@pytest.mark.parametrize(
    ("params", "expected_seed"),
    [
        ({"language": "en"}, 8),  # 02_filtering.js F12a
        ({"language": "ur"}, 0),  # F12b: nothing other than en
        ({"category": "impersonation", "severity": "high"}, 1),  # 05_array_queries.js A18
        ({"category": "impersonation"}, 2),  # bank impersonation + family member in trouble
        ({"severity": "high"}, 5),  # counted in mongosh
    ],
)
def test_filters(client, params, expected_seed):
    body = client.get("/scam-patterns", params=params).json()
    items = body["items"]
    assert body["count"] == len(items)
    assert len(seed_only(items)) == expected_seed                      # the seed patterns, whatever else is in the catalogue
    if params == {"language": "en"}:
        assert len(items) in ALLOWED_PATTERN_COUNTS                    # every pattern is English: 8 seed patterns, or 37 with the extras
    if params == {"language": "ur"}:
        assert items == []
    # every pattern returned really matches the filter (the list view does not show language, so that key cannot be compared)
    assert all(all(p[k] == v for k, v in params.items() if k in p) for p in items)


def test_invalid_severity_is_422(client):
    assert client.get("/scam-patterns", params={"severity": "critical"}).status_code == 422
