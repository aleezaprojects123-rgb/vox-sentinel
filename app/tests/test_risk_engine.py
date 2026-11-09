"""Step 7.5: app/services/risk_engine.py. Pure Python; the validator checks use $documents and write nothing."""

from __future__ import annotations

import itertools
from datetime import datetime, timezone

import pytest
from bson import ObjectId

from app.services.risk_engine import RiskAssessmentError, assess_risk, level_for_score
from app.services.scam_rules import analyze_scam_content
from test_analysis_simulation import count_valid
from test_scam_rules import SEED_TRANSCRIPTS, SEED_WITH_IDS

VOICE_LABELS = ("likely_genuine", "likely_synthetic", "uncertain")
STATUSES = ("completed", "failed", "pending")


def voice(label="likely_genuine", status="completed"):
    return {"label": label, "confidence": 0.9, "model_name": "m", "status": status}


def scam(label="none_detected", n=0, severity="high", status="completed"):
    matches = [{"category": f"cat_{i}", "severity": severity, "matched_text": f"phrase {i}"} for i in range(n)]
    return {"label": label, "matched_patterns": matches, "status": status}


NONE, POSSIBLE, LIKELY = scam(), scam("possible_scam", 1), scam("likely_scam", 4)


def document(v, s, risk):
    text = "x" if s["status"] == "completed" else ""
    return {"audio_id": ObjectId(), "voice_analysis": v,
            "transcript": {"text": text, "status": "completed" if text else "failed"},
            "scam_analysis": s, "risk_assessment": risk, "created_at": datetime.now(timezone.utc)}


# ------------------------------------------------------------ four scenarios ----
def test_genuine_harmless_is_safe():
    r = assess_risk(voice("likely_genuine"), NONE)
    assert (r["level"], r["score"]) == ("Safe", 10.0)
    assert "likely genuine" in r["explanation"] and "No scam patterns matched" in r["explanation"]


def test_genuine_scam_is_high_risk_and_says_a_genuine_voice_is_not_safe():
    r = assess_risk(voice("likely_genuine"), LIKELY)
    assert r["level"] == "High Risk" and r["score"] >= 80
    assert "A genuine voice does not make the content safe" in r["explanation"]


def test_synthetic_harmless_is_suspicious_not_high_risk():
    r = assess_risk(voice("likely_synthetic"), NONE)
    assert (r["level"], r["score"]) == ("Suspicious", 45.0)
    assert "A synthetic voice alone is not evidence of a scam" in r["explanation"]


def test_synthetic_scam_is_high_risk():
    r = assess_risk(voice("likely_synthetic"), LIKELY)
    assert r["level"] == "High Risk" and r["score"] >= 87


def test_uncertain_voice_stays_uncertain_and_is_not_counted_either_way():
    for scam_result, level in ((NONE, "Suspicious"), (POSSIBLE, "Suspicious"), (LIKELY, "High Risk")):
        r = assess_risk(voice("uncertain"), scam_result)
        assert r["level"] == level
        assert "uncertain" in r["explanation"] and "not counted as evidence either way" in r["explanation"]
        assert "likely genuine" not in r["explanation"] and "likely synthetic" not in r["explanation"]
    assert assess_risk(voice("uncertain"), NONE)["score"] == 35.0


def test_possible_scam_rows():
    assert (assess_risk(voice("likely_genuine"), POSSIBLE)["level"], assess_risk(voice("likely_genuine"), POSSIBLE)["score"]) == ("Suspicious", 55.0)
    assert (assess_risk(voice("likely_synthetic"), POSSIBLE)["level"], assess_risk(voice("likely_synthetic"), POSSIBLE)["score"]) == ("Suspicious", 70.0)
    assert assess_risk(voice("uncertain"), POSSIBLE)["score"] == 60.0


def test_the_score_rises_with_the_scam_evidence_but_stays_in_its_band():
    low = assess_risk(voice("likely_genuine"), scam("likely_scam", 2))             # 6 points
    high = assess_risk(voice("likely_genuine"), scam("likely_scam", 10))           # 30 points, capped
    assert low["score"] == 80.0 and high["score"] == 90.0
    synthetic = assess_risk(voice("likely_synthetic"), scam("likely_scam", 10))
    assert synthetic["score"] == 97.0 <= 100


# ---------------------------------------------------------- partial failure ----
@pytest.mark.parametrize("scam_status", ["failed", "pending"])
@pytest.mark.parametrize("scam_label", ["none_detected", "possible_scam", "likely_scam"])
@pytest.mark.parametrize("voice_label", VOICE_LABELS)
def test_scam_check_not_completed_uses_the_voice_alone_and_is_never_safe_or_high(voice_label, scam_label, scam_status):
    r = assess_risk(voice(voice_label), scam(scam_label, 0, status=scam_status))
    assert r["level"] == "Suspicious"                                                  # never Safe; a voice alone is never High Risk
    assert "NOT checked for scam language" in r["explanation"]
    assert "rests on the voice check alone and is never rated Safe" in r["explanation"]
    assert "scam check is missing" in r["recommendation"]
    assert r["score"] == {"likely_genuine": 30.0, "uncertain": 40.0, "likely_synthetic": 50.0}[voice_label]   # the label of an unchecked scam path is ignored


@pytest.mark.parametrize("voice_status", ["failed", "pending"])
@pytest.mark.parametrize("voice_label", VOICE_LABELS)
def test_voice_check_not_completed_uses_the_scam_alone_and_is_never_safe(voice_label, voice_status):
    r_none = assess_risk(voice(voice_label, voice_status), NONE)
    r_possible = assess_risk(voice(voice_label, voice_status), POSSIBLE)
    r_likely = assess_risk(voice(voice_label, voice_status), LIKELY)
    assert (r_none["level"], r_none["score"]) == ("Suspicious", 30.0)               # nothing found is NOT the same as safe
    assert (r_possible["level"], r_possible["score"]) == ("Suspicious", 55.0)
    assert r_likely["level"] == "High Risk"
    for r in (r_none, r_possible, r_likely):
        assert "voice was NOT checked" in r["explanation"]
        assert "rests on the scam check alone and is never rated Safe" in r["explanation"]
        assert "voice check is missing" in r["recommendation"]
        assert voice_label not in r["explanation"]                                    # the voice label of an unchecked path is not used


def test_failed_and_pending_are_described_differently():
    assert "failed" in assess_risk(voice(status="failed"), NONE)["explanation"]
    assert "did not finish yet" in assess_risk(voice(status="pending"), NONE)["explanation"]


@pytest.mark.parametrize(("v", "s"), list(itertools.product(("failed", "pending"), repeat=2)))
def test_both_checks_not_completed_is_an_error_and_nothing_is_returned(v, s):
    with pytest.raises(RiskAssessmentError, match="Nothing should be saved"):
        assess_risk(voice(status=v), scam(status=s))


def test_unknown_status_counts_as_not_checked():
    assert assess_risk(voice(status="weird"), NONE)["level"] == "Suspicious"
    with pytest.raises(RiskAssessmentError):
        assess_risk({"label": "likely_genuine"}, {"label": "none_detected", "matched_patterns": []})  # no status at all on either


# ------------------------------------------------- invariants, exhaustively ----
ALL_CASES = [(vl, vs, sl, n, ss) for vl in VOICE_LABELS for vs in STATUSES for sl in ("none_detected", "possible_scam", "likely_scam")
             for n in (0, 1, 2, 5) for ss in STATUSES]


def run(vl, vs, sl, n, ss):
    return assess_risk(voice(vl, vs), scam(sl, n, status=ss))


@pytest.mark.parametrize("case", ALL_CASES)
def test_invariants_hold_for_every_combination(case):
    vl, vs, sl, n, ss = case
    if vs != "completed" and ss != "completed":
        with pytest.raises(RiskAssessmentError):
            run(*case)
        return
    r = run(*case)
    assert set(r) == {"level", "score", "explanation", "recommendation"}
    assert r["level"] in ("Safe", "Suspicious", "High Risk") and type(r["score"]) is float and 0 <= r["score"] <= 100
    assert r["level"] == level_for_score(r["score"])                                   # provisional bands: <20 / 20-79 / >=80
    assert r["explanation"].strip() and r["recommendation"].strip()
    assert not r["explanation"].startswith("[SIMULATED]")
    both = vs == "completed" and ss == "completed"
    evidence = both and (sl != "none_detected" or n > 0) or (ss == "completed" and (sl != "none_detected" or n > 0))
    if not both:
        assert r["level"] != "Safe"                                                    # never Safe when any part is unchecked
        assert "NOT checked" in r["explanation"]                                       # and it says which part
    if vs == "completed" and vl == "likely_genuine" and ss == "completed" and (sl != "none_detected" or n > 0):
        assert r["level"] != "Safe"                                                    # a genuine voice never hides scam indicators
    scam_likely = ss == "completed" and sl == "likely_scam"
    if not scam_likely:
        assert r["level"] != "High Risk"                                               # synthetic (or anything) without a likely scam is never High Risk
    if vs == "completed" and vl == "uncertain":
        assert "uncertain" in r["explanation"]


def test_matches_with_the_label_none_detected_are_treated_cautiously():
    r = assess_risk(voice("likely_genuine"), scam("none_detected", 2))
    assert r["level"] != "Safe"


@pytest.mark.parametrize(("v", "s"), [({"label": "fake", "status": "completed"}, NONE), (voice(), {"label": "maybe", "matched_patterns": [], "status": "completed"})])
def test_unknown_labels_raise(v, s):
    with pytest.raises(RiskAssessmentError):
        assess_risk(v, s)


def test_the_explanation_names_the_evidence():
    result = analyze_scam_content(SEED_TRANSCRIPTS["bank_call"][0], SEED_WITH_IDS)
    r = assess_risk(voice("likely_genuine"), result)
    for category in ("impersonation", "account security threat", "credential request", "urgency"):
        assert category in r["explanation"]
    assert f"matched {len(result['matched_patterns'])} scam phrases" in r["explanation"]
    assert "do not share" in r["recommendation"].lower()


def test_inputs_are_not_changed():
    v, s = voice(), scam("likely_scam", 3)
    before = (dict(v), {**s, "matched_patterns": list(s["matched_patterns"])})
    assess_risk(v, s)
    assert (v, s) == before


# ---------------------------------------------------- the real validator ----
def test_every_produced_risk_assessment_passes_the_real_validator(client):
    documents = []
    for vl, vs, sl, n, ss in ALL_CASES:
        if vs != "completed" and ss != "completed":
            continue
        v, s = voice(vl, vs), scam(sl, n, status=ss)
        documents.append(document(v, s, assess_risk(v, s)))
    assert len(documents) == 324 - 144   # all 324 combinations, minus the 144 where both checks are incomplete (an error, no document)
    assert count_valid(documents) == len(documents)


def test_transcript_to_scam_to_risk_to_a_valid_document(client):
    """The whole pure chain on the seed transcripts, with a real validator check of each full document."""
    rows = []
    for name, (text, _, _) in SEED_TRANSCRIPTS.items():
        for vl in VOICE_LABELS:
            s = analyze_scam_content(text, SEED_WITH_IDS)
            r = assess_risk(voice(vl), s)
            rows.append((name, vl, s, r))
    docs = [{"audio_id": ObjectId(), "voice_analysis": voice(vl), "transcript": {"text": SEED_TRANSCRIPTS[name][0], "status": "completed"},
             "scam_analysis": s, "risk_assessment": r, "created_at": datetime.now(timezone.utc)} for name, vl, s, r in rows]
    assert count_valid(docs) == len(docs)
    by = {(name, vl): r["level"] for name, vl, s, r in rows}
    assert by[("grandchild", "likely_genuine")] == "High Risk" and by[("grandchild", "likely_synthetic")] == "High Risk"
    assert by[("clinic", "likely_synthetic")] == "Suspicious" and by[("clinic", "likely_genuine")] == "Safe"
    assert by[("noisy", "uncertain")] == "Suspicious"
