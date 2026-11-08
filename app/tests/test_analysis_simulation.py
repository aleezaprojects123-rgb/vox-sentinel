"""Simulated analysis  (step 6.5): app/services/analysis_service.py and POST /submissions/{audio_id}/analyses

Two kinds of test:
  * pure tests of analyze_audio(), which write nothing. Their documents are checked against the REAL
    analyses validator, read from the VoxSentinel collection options and applied with $documents, so
    nothing is inserted;
  * HTTP tests that upload a generated WAV, run the analysis and read the stored document back. The
    fixture removes every submission, file and analysis they create; the session fixture in conftest.py
    then checks that the counts are back to 5 / 10 / 10 / 8.
"""

from __future__ import annotations

import os
from datetime import datetime
from hashlib import sha256

import pytest
from bson import ObjectId

from app.config import REPO_ROOT
from app.services.analysis_service import SCENARIOS, AnalysisFailed, analyze_audio, scenario_for
from app.utils.db import get_database
from conftest import SEED_COUNTS
# Reuse the upload test setup: a throw-away upload folder, generated WAV bytes and the cleanup of everything created.
from test_upload import env, make_wav  # noqa: F401  (env is a pytest fixture)


# ---------------------------------------------------------------- helpers ----
def fake_submission(label: str = "x") -> dict:
    return {"_id": ObjectId(), "file_hash": sha256(label.encode()).hexdigest()}


def real_validator() -> dict:
    """Aleeza's analyses validator exactly as stored in MongoDB (applied by db/schemas/01_apply_validators.js)."""
    info = get_database().command("listCollections", filter={"name": "analyses"})["cursor"]["firstBatch"][0]
    assert info["options"]["validationLevel"] == "strict" and info["options"]["validationAction"] == "error"
    return info["options"]["validator"]["$jsonSchema"]


def count_valid(documents: list[dict]) -> int:
    """How many of these (not stored) documents pass the real validator. Uses $documents, so nothing is written."""
    pipeline = [{"$documents": documents}, {"$match": {"$jsonSchema": real_validator()}}, {"$count": "n"}]
    result = list(get_database().aggregate(pipeline))
    return result[0]["n"] if result else 0


def stored_passes_validator(analysis_id: str) -> bool:
    return get_database().analyses.count_documents({"_id": ObjectId(analysis_id), "$jsonSchema": real_validator()}) == 1


def analyses_count() -> int:
    return get_database().analyses.count_documents({})


HASHES = [sha256(str(i).encode()).hexdigest() for i in range(120)]


@pytest.fixture
def lab(env):
    """The upload environment plus cleanup of the analyses created for its submissions (runs before env's cleanup)."""
    yield env
    audio_ids = [doc["_id"] for doc in env.documents()]
    get_database().analyses.delete_many({"audio_id": {"$in": audio_ids}})


def upload(lab) -> dict:
    r = lab.upload(make_wav())
    assert r.status_code == 201, r.text
    return r.json()


# ===================================================== pure analyze_audio() ====
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_every_scenario_passes_the_real_validator(client, scenario):
    documents = [analyze_audio({"_id": ObjectId(), "file_hash": h}, scenario=scenario) for h in HASHES[:20]]
    assert count_valid(documents) == len(documents)


def test_the_validator_check_itself_can_fail(client):
    """Guard against a check that always says yes: deliberately broken documents must NOT pass."""
    good = analyze_audio(fake_submission())
    bad_level = {**good, "risk_assessment": {**good["risk_assessment"], "level": "Medium"}}
    bad_label = {**good, "voice_analysis": {**good["voice_analysis"], "label": "fake"}}
    bad_extra = {**good, "user_id": ObjectId()}
    bad_missing = {k: v for k, v in good.items() if k != "transcript"}
    assert count_valid([good]) == 1
    assert count_valid([bad_level, bad_label, bad_extra, bad_missing]) == 0


def test_hash_chosen_results_pass_the_real_validator_and_cover_all_scenarios(client):
    documents = [analyze_audio({"_id": ObjectId(), "file_hash": h}) for h in HASHES]
    assert count_valid(documents) == len(documents)
    assert {scenario_for(h) for h in HASHES} == set(SCENARIOS)


def test_documents_have_exactly_the_expected_shape(client):
    doc = analyze_audio(fake_submission())
    assert set(doc) == {"audio_id", "voice_analysis", "transcript", "scam_analysis", "risk_assessment", "created_at"}
    assert isinstance(doc["created_at"], datetime) and isinstance(doc["audio_id"], ObjectId)
    assert set(doc["voice_analysis"]) == {"label", "confidence", "model_name", "status"}
    assert set(doc["transcript"]) == {"text", "language", "status"}      # no invented words or confidence
    assert set(doc["scam_analysis"]) == {"label", "matched_patterns", "status"}
    assert set(doc["risk_assessment"]) == {"level", "score", "explanation", "recommendation"}
    for item in doc["scam_analysis"]["matched_patterns"]:
        assert set(item) == {"category", "severity", "matched_text"}      # no start_sec / pattern_id claimed
    assert "user_id" not in doc and "_id" not in doc
    assert type(doc["voice_analysis"]["confidence"]) is float and type(doc["risk_assessment"]["score"]) is float


def test_four_main_scenarios_follow_the_project_rules():
    h = HASHES[0]
    a = analyze_audio({"_id": ObjectId(), "file_hash": h}, scenario="genuine_harmless")
    assert (a["voice_analysis"]["label"], a["scam_analysis"]["label"], a["risk_assessment"]["level"]) == ("likely_genuine", "none_detected", "Safe")
    assert a["scam_analysis"]["matched_patterns"] == []

    b = analyze_audio({"_id": ObjectId(), "file_hash": h}, scenario="genuine_scam")
    assert (b["voice_analysis"]["label"], b["scam_analysis"]["label"], b["risk_assessment"]["level"]) == ("likely_genuine", "likely_scam", "High Risk")
    assert len(b["scam_analysis"]["matched_patterns"]) >= 1     # a genuine voice does not hide scam indicators

    c = analyze_audio({"_id": ObjectId(), "file_hash": h}, scenario="synthetic_harmless")
    assert (c["voice_analysis"]["label"], c["scam_analysis"]["label"]) == ("likely_synthetic", "none_detected")
    assert c["risk_assessment"]["level"] != "High Risk"        # a synthetic voice alone never means scam
    assert c["scam_analysis"]["matched_patterns"] == []

    d = analyze_audio({"_id": ObjectId(), "file_hash": h}, scenario="synthetic_scam")
    assert (d["voice_analysis"]["label"], d["scam_analysis"]["label"], d["risk_assessment"]["level"]) == ("likely_synthetic", "likely_scam", "High Risk")
    assert len(d["scam_analysis"]["matched_patterns"]) >= 1


def test_uncertain_scenario_uses_the_uncertain_label_with_completed_status():
    doc = analyze_audio(fake_submission(), scenario="uncertain")
    assert doc["voice_analysis"]["label"] == "uncertain"
    assert doc["voice_analysis"]["status"] == "completed"
    assert doc["transcript"]["status"] == "completed" and doc["scam_analysis"]["status"] == "completed"
    assert doc["risk_assessment"]["level"] == "Suspicious"          # inconclusive, as in the seed data


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_project_invariants_hold_for_many_hashes(scenario):
    for h in HASHES[:40]:
        doc = analyze_audio({"_id": ObjectId(), "file_hash": h}, scenario=scenario)
        voice, scam, risk = doc["voice_analysis"], doc["scam_analysis"], doc["risk_assessment"]
        matched = scam["matched_patterns"]
        # voice, scam and risk are consistent with each other
        assert (scam["label"] == "none_detected") == (matched == [])
        if voice["label"] == "likely_genuine" and matched:
            assert risk["level"] != "Safe"                                    # genuine voice never hides scam indicators
        if voice["label"] == "likely_synthetic" and not matched:
            assert risk["level"] != "High Risk"                               # synthetic alone never means scam
        # provisional score bands: Safe < 20, Suspicious 20-79, High Risk >= 80
        band = {"Safe": (0, 20), "Suspicious": (20, 80), "High Risk": (80, 100.01)}[risk["level"]]
        assert band[0] <= risk["score"] < band[1]
        # every matched phrase really occurs in the (fictional) transcript text
        assert all(item["matched_text"] in doc["transcript"]["text"] for item in matched)
        assert 0.0 <= voice["confidence"] <= 1.0


def test_every_explanation_starts_with_simulated_and_everything_is_labelled_fictional():
    for scenario in SCENARIOS:
        doc = analyze_audio(fake_submission(scenario), scenario=scenario)
        assert doc["risk_assessment"]["explanation"].startswith("[SIMULATED]")
        assert doc["risk_assessment"]["recommendation"].startswith("[SIMULATED]")
        assert doc["transcript"]["text"].startswith("[SIMULATED SAMPLE TEXT")
        assert "fictional" in doc["transcript"]["text"] or "made-up" in doc["transcript"]["text"]
        assert doc["voice_analysis"]["model_name"].startswith("simulated")


def test_same_hash_always_gives_the_same_result_apart_from_the_time():
    sub = {"_id": ObjectId(), "file_hash": HASHES[7]}
    first, second = analyze_audio(sub), analyze_audio(sub)
    first.pop("created_at"), second.pop("created_at")
    assert first == second
    assert scenario_for(HASHES[7]) == SCENARIOS[int(HASHES[7][:8], 16) % 5]
    # the file name, id and anything else about the submission do not matter, only the hash
    other = analyze_audio({"_id": ObjectId(), "file_hash": HASHES[7], "file_name": "different.mp3"})
    other.pop("created_at"), other.pop("audio_id")
    first.pop("audio_id")
    assert other == first


def test_different_hashes_give_varied_values():
    docs = [analyze_audio({"_id": ObjectId(), "file_hash": h}, scenario="genuine_harmless") for h in HASHES[:30]]
    assert len({d["voice_analysis"]["confidence"] for d in docs}) > 5
    assert len({d["risk_assessment"]["score"] for d in docs}) > 3


def test_no_audio_is_read_only_the_id_and_hash_are_used():
    doc = analyze_audio({"_id": ObjectId(), "file_hash": HASHES[1]})  # no audio_url, no file name, no metadata at all
    assert doc["risk_assessment"]["explanation"].startswith("[SIMULATED]")


@pytest.mark.parametrize("bad", [{}, {"_id": ObjectId()}, {"file_hash": HASHES[0]}, {"_id": ObjectId(), "file_hash": "xyz"},
                                 {"_id": ObjectId(), "file_hash": HASHES[0].upper()}, {"_id": ObjectId(), "file_hash": None}])
def test_unusable_submissions_make_the_simulation_fail(bad):
    with pytest.raises(AnalysisFailed):
        analyze_audio(bad)


def test_unknown_scenario_fails():
    with pytest.raises(AnalysisFailed):
        analyze_audio(fake_submission(), scenario="synthetic_maybe")


# =============================================================== over HTTP ====
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_post_analysis_for_each_scenario_stores_a_valid_document(lab, client, scenario):
    sub = upload(lab)
    before = analyses_count()
    r = client.post(f"/submissions/{sub['_id']}/analyses", params={"scenario": scenario})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["audio_id"] == sub["_id"]
    assert body["risk_assessment"]["explanation"].startswith("[SIMULATED]")
    assert r.headers["location"] == f"/submissions/{sub['_id']}/analyses"
    assert analyses_count() == before + 1
    assert stored_passes_validator(body["_id"])                       # the stored document passes Aleeza's validator
    stored = get_database().analyses.find_one({"_id": ObjectId(body["_id"])})
    assert isinstance(stored["created_at"], datetime) and "user_id" not in stored
    # readable through the existing GET endpoint
    listed = client.get(f"/submissions/{sub['_id']}/analyses").json()
    assert listed["count"] == 1 and listed["items"][0]["_id"] == body["_id"]


def test_without_a_scenario_the_file_hash_chooses_and_the_same_file_always_gets_the_same_result(lab, client):
    sub = upload(lab)
    first = client.post(f"/submissions/{sub['_id']}/analyses").json()
    second = client.post(f"/submissions/{sub['_id']}/analyses").json()
    for body in (first, second):
        body.pop("_id"), body.pop("created_at")
    assert first == second
    expected = analyze_audio({"_id": ObjectId(sub["_id"]), "file_hash": sub["file_hash"]})
    assert first["voice_analysis"]["label"] == expected["voice_analysis"]["label"]
    assert first["risk_assessment"]["level"] == expected["risk_assessment"]["level"]
    assert first["voice_analysis"]["confidence"] == expected["voice_analysis"]["confidence"]


def test_running_it_again_adds_another_analysis_and_overwrites_nothing(lab, client):
    # docs/database-design.md section 5: a recording can be re-analysed without overwriting the earlier result.
    sub = upload(lab)
    a = client.post(f"/submissions/{sub['_id']}/analyses").json()
    b = client.post(f"/submissions/{sub['_id']}/analyses").json()
    assert a["_id"] != b["_id"]
    listed = client.get(f"/submissions/{sub['_id']}/analyses").json()
    assert listed["count"] == 2
    assert {item["_id"] for item in listed["items"]} == {a["_id"], b["_id"]}


def test_analysis_works_even_if_the_audio_file_is_gone_because_no_audio_is_read(lab, client):
    sub = upload(lab)
    (REPO_ROOT / sub["audio_url"]).unlink()
    r = client.post(f"/submissions/{sub['_id']}/analyses")
    assert r.status_code == 201
    assert r.json()["risk_assessment"]["explanation"].startswith("[SIMULATED]")


def test_search_endpoint_sees_the_new_analysis(lab, client):
    sub = upload(lab)
    created = client.post(f"/submissions/{sub['_id']}/analyses", params={"scenario": "synthetic_scam"}).json()
    found = client.get("/analyses", params={"scam_category": "suspicious_financial_request", "voice_label": "likely_synthetic"}).json()
    assert created["_id"] in {item["_id"] for item in found["items"]}


# ------------------------------------------------------------- error cases ----
def test_unknown_submission_is_404_and_stores_nothing(client):
    before = analyses_count()
    assert client.post("/submissions/000000000000000000000000/analyses").status_code == 404
    assert analyses_count() == before


@pytest.mark.parametrize("bad_id", ["not-an-id", "123", "g" * 24])
def test_malformed_submission_id_is_422_and_stores_nothing(client, bad_id):
    before = analyses_count()
    assert client.post(f"/submissions/{bad_id}/analyses").status_code == 422
    assert analyses_count() == before


def test_unknown_scenario_value_is_422_and_stores_nothing(lab, client):
    sub = upload(lab)
    before = analyses_count()
    r = client.post(f"/submissions/{sub['_id']}/analyses", params={"scenario": "synthetic_maybe"})
    assert r.status_code == 422
    assert analyses_count() == before


def test_failed_simulation_returns_an_error_and_saves_nothing(lab, client, monkeypatch):
    sub = upload(lab)
    before = analyses_count()

    def fails(submission, *, scenario=None):
        raise AnalysisFailed("simulated failure")

    monkeypatch.setattr("app.api.analyses.analyze_audio", fails)
    r = client.post(f"/submissions/{sub['_id']}/analyses")
    assert r.status_code == 500
    assert r.json()["detail"]["error"] == "analysis_failed"
    assert "Nothing was saved" in r.json()["detail"]["message"]
    assert analyses_count() == before


def test_unexpected_crash_in_the_simulation_also_saves_nothing(lab, client, monkeypatch):
    sub = upload(lab)
    before = analyses_count()

    def crashes(submission, *, scenario=None):
        raise RuntimeError("boom")

    monkeypatch.setattr("app.api.analyses.analyze_audio", crashes)
    r = client.post(f"/submissions/{sub['_id']}/analyses")
    assert r.status_code == 500
    assert r.json()["detail"]["error"] == "analysis_failed"
    assert analyses_count() == before


def test_failed_insert_returns_an_error_and_saves_nothing(lab, client, monkeypatch):
    from pymongo.errors import PyMongoError

    sub = upload(lab)
    before = analyses_count()

    def refuses(db, document):
        raise PyMongoError("simulated insert failure")

    monkeypatch.setattr("app.api.analyses._insert_analysis", refuses)
    r = client.post(f"/submissions/{sub['_id']}/analyses")
    assert r.status_code == 500
    assert r.json()["detail"]["error"] == "database_error"
    assert analyses_count() == before


def test_seed_analyses_are_untouched_by_all_of_this(client):
    assert get_database().analyses.count_documents({"voice_analysis.model_name": {"$regex": "^simulated"}}) == 0
    assert get_database().analyses.count_documents({}) == SEED_COUNTS["analyses"]
