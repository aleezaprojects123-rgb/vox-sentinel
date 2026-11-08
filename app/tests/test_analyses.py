"""Analysis endpoints  (mirror db/queries/01_crud.js R2, 02_filtering.js, 04_nested_queries.js, 05_array_queries.js)

Expected counts are the ones stated in Aleeza's query scripts for the unmodified seed data
(script and query id in each comment); a few were counted directly in mongosh with the same filter.
"""

import pytest

from conftest import ISO_UTC, OBJECT_ID

SUMMARY_FIELDS = {"_id", "audio_id", "voice_analysis", "scam_analysis", "risk_assessment", "created_at"}


# ------------------------------------------------ analyses of one submission ----
def test_reanalysed_submission_has_two_analyses(client, submissions_by_name):
    # 07_explain_comparison.js EX-A: the { audio_id } filter on bank_call_recording.wav returns 2.
    sub_id = submissions_by_name["bank_call_recording.wav"]["_id"]
    body = client.get(f"/submissions/{sub_id}/analyses").json()
    assert body["count"] == 2
    dates = [a["created_at"] for a in body["items"]]
    assert dates == sorted(dates)
    first = body["items"][0]
    assert OBJECT_ID.match(first["_id"]) and OBJECT_ID.match(first["audio_id"])
    assert ISO_UTC.match(first["created_at"])
    assert {"voice_analysis", "transcript", "scam_analysis", "risk_assessment"} <= set(first)  # the whole analysis


def test_submission_without_analysis_returns_empty_list(client, submissions_by_name):
    # 06_lookup_queries.js W5: exactly one submission has no analysis yet.
    sub_id = submissions_by_name["voicemail_waiting_analysis.mp3"]["_id"]
    r = client.get(f"/submissions/{sub_id}/analyses")
    assert r.status_code == 200
    assert r.json()["count"] == 0


def test_analyses_of_unknown_submission_is_404(client):
    assert client.get("/submissions/000000000000000000000000/analyses").status_code == 404


def test_analyses_with_malformed_submission_id_is_422(client):
    assert client.get("/submissions/abc/analyses").status_code == 422


# ------------------------------------------------------------------- search ----
@pytest.mark.parametrize(
    ("params", "expected_total", "source"),
    [
        ({}, 10, "03_projection_sort_limit.js K2 (10 analyses)"),
        ({"risk_level": "High Risk"}, 4, "02_filtering.js F14"),
        ({"risk_level": "Safe"}, 2, "02_filtering.js F15"),
        ({"risk_level": "Suspicious"}, 4, "F16 (Suspicious + High Risk = 8) minus F14"),
        ({"voice_label": "likely_synthetic"}, 3, "04_nested_queries.js N1"),
        ({"voice_label": "uncertain"}, 1, "04_nested_queries.js N4"),
        ({"voice_label": "likely_genuine"}, 6, "02_filtering.js F20 (not genuine = 4)"),
        ({"scam_label": "none_detected"}, 5, "02_filtering.js F19 (not none_detected = 5)"),
        ({"scam_label": "possible_scam"}, 1, "counted in mongosh"),
        ({"scam_label": "likely_scam"}, 4, "counted in mongosh"),
        ({"scam_category": "credential_request"}, 3, "05_array_queries.js A1"),
        ({"scam_category": "impersonation"}, 4, "05_array_queries.js A2 (category filter alone)"),
        ({"scam_category": "no_such_category"}, 0, "counted in mongosh"),
        ({"date_from": "2026-10-01"}, 5, "02_filtering.js F7"),
        ({"date_from": "2026-09-15", "date_to": "2026-10-01"}, 3, "counted in mongosh (same $gte/$lt as F6, on analyses)"),
        ({"risk_level": "High Risk", "date_from": "2026-10-01"}, 3, "02_filtering.js F8"),
        ({"voice_label": "likely_genuine", "scam_label": "likely_scam"}, 2, "counted in mongosh"),
    ],
)
def test_search_totals_match_the_query_scripts(client, params, expected_total, source):
    body = client.get("/analyses", params=params).json()
    assert body["total"] == expected_total, source
    assert body["count"] == expected_total  # all of them fit on one page (limit 50)
    assert len(body["items"]) == expected_total


def test_search_returns_the_risk_view_oldest_first(client):
    items = client.get("/analyses", params={"risk_level": "High Risk"}).json()["items"]
    assert set(items[0]) == SUMMARY_FIELDS  # 02_filtering.js riskView projection
    assert set(items[0]["voice_analysis"]) == {"label"}
    assert set(items[0]["risk_assessment"]) == {"level", "score"}
    assert all(i["risk_assessment"]["level"] == "High Risk" for i in items)
    dates = [i["created_at"] for i in items]
    assert dates == sorted(dates)


def test_search_date_time_with_zone_is_read_as_utc(client):
    # "2026-10-01T00:00:00Z" and "2026-10-01" are the same instant.
    a = client.get("/analyses", params={"date_from": "2026-10-01T00:00:00Z"}).json()["total"]
    assert a == 5


def test_search_paging_follows_g1_g2(client):
    # 03_projection_sort_limit.js G1/G2: pages of 3, oldest first, 10 analyses in all.
    page1 = client.get("/analyses", params={"limit": 3, "skip": 0}).json()
    page2 = client.get("/analyses", params={"limit": 3, "skip": 3}).json()
    assert page1["total"] == page2["total"] == 10
    assert page1["count"] == page2["count"] == 3
    ids1 = {i["_id"] for i in page1["items"]}
    ids2 = {i["_id"] for i in page2["items"]}
    assert ids1.isdisjoint(ids2)
    assert max(i["created_at"] for i in page1["items"]) <= min(i["created_at"] for i in page2["items"])


@pytest.mark.parametrize(
    "params",
    [
        {"risk_level": "Medium"},
        {"voice_label": "fake"},
        {"scam_label": "scam"},
        {"limit": 0},
        {"limit": 201},
        {"skip": -1},
        {"date_from": "yesterday"},
    ],
)
def test_search_rejects_invalid_parameters(client, params):
    assert client.get("/analyses", params=params).status_code == 422
