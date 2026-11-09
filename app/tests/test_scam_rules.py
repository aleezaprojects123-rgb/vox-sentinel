"""Step 7.4: app/services/scam_rules.py and scam_pattern_loader.py.

The rule tests are pure Python and need no database. Two tests read the real `scam_patterns` collection (read-only) and
check produced documents against the real analyses validator with $documents (nothing is written).
"""

from __future__ import annotations

import types
from datetime import datetime, timezone

import pytest
from bson import ObjectId

from app.services.scam_pattern_loader import load_scam_patterns
from app.services.scam_rules import analyze_scam_content, find_scam_matches, label_for_points, scam_points
from app.utils.db import get_database
from conftest import ALLOWED_PATTERN_COUNTS
from test_analysis_simulation import count_valid

# The seed catalogue (db/seed/01_seed.js), without ids.
SEED_PATTERNS = [
    {"name": "Urgent action demanded", "category": "urgency", "severity": "medium", "language": "en",
     "keywords": ["act now", "immediately", "right away", "last warning", "within 24 hours"]},
    {"name": "Immediate payment request", "category": "payment_request", "severity": "high", "language": "en",
     "keywords": ["send money", "transfer the amount", "pay the fee", "wire the payment"]},
    {"name": "Account suspension or compromise threat", "category": "account_security_threat", "severity": "high", "language": "en",
     "keywords": ["account has been compromised", "account will be suspended", "your card is blocked", "unauthorized login"]},
    {"name": "Bank or fraud department impersonation", "category": "impersonation", "severity": "high", "language": "en",
     "keywords": ["this is the fraud department", "bank security department", "calling from your bank"]},
    {"name": "Family member in trouble", "category": "impersonation", "severity": "medium", "language": "en",
     "keywords": ["it's me, I'm in trouble", "I lost my phone", "don't tell anyone"]},
    {"name": "OTP, PIN, or code request", "category": "credential_request", "severity": "high", "language": "en",
     "keywords": ["tell me your PIN", "verification code", "one-time password", "read out the code"]},
    {"name": "Payment by gift card or crypto", "category": "suspicious_financial_request", "severity": "high", "language": "en",
     "keywords": ["gift cards", "cryptocurrency", "prepaid card", "western union"]},
    {"name": "Prize that requires a fee", "category": "suspicious_financial_request", "severity": "medium", "language": "en",
     "keywords": ["you have won", "processing fee", "claim your prize"]},
]
SEED_WITH_IDS = [{"_id": ObjectId(), **p} for p in SEED_PATTERNS]


def one(keywords, severity="high", category="test_category", **extra):
    return [{"name": "t", "category": category, "severity": severity, "keywords": keywords, "language": "en", **extra}]


def texts(result):
    return [m["matched_text"] for m in result["matched_patterns"]]


# ------------------------------------------------------- whole words, case ----
@pytest.mark.parametrize(("text", "expected"), [
    ("Congratulations, you will get a prize today", True),
    ("I was surprised by the result", False),          # "prize" must not match inside "surprised"
    ("The prizes are big", True),                       # singular and plural are the same word (tuning step)
    ("PRIZE", True), ("Prize!", True), ("(prize)", True), ("a prize-winning idea", True),
    ("noprize", False), ("prizeless", False),
])
def test_matching_is_case_insensitive_and_whole_word_only(text, expected):
    result = analyze_scam_content(text, one(["prize"]))
    assert bool(result["matched_patterns"]) is expected


def test_pin_does_not_match_inside_other_words():
    patterns = one(["pin"])
    for text in ["I was spinning around", "the pinned message", "pinning it down", "shopping"]:
        assert analyze_scam_content(text, patterns)["matched_patterns"] == []
    assert len(analyze_scam_content("tell me your PIN now", patterns)["matched_patterns"]) == 1


def test_multi_word_phrases_need_all_words_in_order_with_at_most_two_filler_words():
    # Since the tuning step up to two filler words may sit between neighbouring words of a keyword (see test_scam_rules_tolerant.py).
    patterns = one(["claim your prize"])
    assert analyze_scam_content("You can CLAIM   your    Prize today", patterns)["matched_patterns"]
    assert analyze_scam_content("claim now your prize", patterns)["matched_patterns"]               # one filler word
    assert analyze_scam_content("claim your big prize", patterns)["matched_patterns"]               # one filler word
    assert not analyze_scam_content("claim one more of your prize", patterns)["matched_patterns"]   # three filler words: too many
    assert not analyze_scam_content("prize your claim", patterns)["matched_patterns"]               # the order matters


@pytest.mark.parametrize("text", [
    "Please claim... your   prize!!!", "claim, your; prize", "claim-your-prize", "claim\nyour\tprize", '"Claim your prize."',
])
def test_extra_punctuation_and_spacing_are_ignored(text):
    result = analyze_scam_content(text, one(["claim your prize"]))
    assert len(result["matched_patterns"]) == 1


def test_matched_text_is_the_original_text_with_its_capitalisation_and_punctuation():
    # find_scam_matches shows every phrase found; this one is "medium" and alone would not flag the message (the weak-phrase rule)
    result = {"matched_patterns": find_scam_matches("Hi grandma, It’s me, I’m in trouble. Please help.", SEED_PATTERNS)}
    assert texts(result) == ["It’s me, I’m in trouble"]
    result = analyze_scam_content("then CLAIM   YOUR\n PRIZE!", one(["claim your prize"]))
    assert texts(result) == ["CLAIM   YOUR\n PRIZE"]


def test_apostrophes_are_normalised():
    assert analyze_scam_content("don’t tell anyone", one(["don't tell anyone"]))["matched_patterns"]
    assert analyze_scam_content("don't tell anyone", one(["don’t tell anyone"]))["matched_patterns"]


# --------------------------------------------------------- spelled letters ----
@pytest.mark.parametrize("text", [
    "Please read me the O T P", "Please read me the O.T.P.", "Please read me the o-t-p", "Please read me the O. T. P.",
    "Please read me the o t p", "Please read me the OTP", "Please read me the O , T , P",
])
def test_spelled_out_letters_match_a_keyword_written_as_one_word(text):
    result = analyze_scam_content(text, one(["OTP"]))
    assert len(result["matched_patterns"]) == 1


@pytest.mark.parametrize("text", ["tell me your P I N", "tell me your P.I.N.", "tell me your p-i-n", "tell me your P. I. N", "tell me your PIN"])
def test_spelled_pin_inside_a_longer_phrase(text):
    result = analyze_scam_content(text, SEED_PATTERNS)
    assert [m["category"] for m in result["matched_patterns"]] == ["credential_request"]
    assert result["label"] == "possible_scam"


def test_matched_text_for_spelled_letters_is_the_original_spelling():
    assert texts(analyze_scam_content("Say the O.T.P. now", one(["OTP"]))) == ["O.T.P"]
    assert texts(analyze_scam_content("Say the O T P now", one(["OTP"]))) == ["O T P"]


def test_a_keyword_may_itself_be_written_with_spaced_letters():
    assert analyze_scam_content("read the OTP", one(["O T P"]))["matched_patterns"]


def test_only_runs_of_three_or_more_single_letters_are_merged():
    assert analyze_scam_content("my I D is ready", one(["ID"]))["matched_patterns"] == []   # two letters are left alone
    assert analyze_scam_content("I saw a cat", one(["isa"]))["matched_patterns"] == []
    assert analyze_scam_content("plan A or plan B", one(["ab"]))["matched_patterns"] == []
    assert analyze_scam_content("letters A B C", one(["abc"]))["matched_patterns"]            # three are merged (documented)
    assert analyze_scam_content("O T P is not O Tea P", one(["otp"]))["matched_patterns"]     # the first run still matches


def test_letters_separated_by_other_punctuation_or_words_are_not_merged():
    for text in ["O; T; P", "O and T and P", "O: T: P"]:
        assert analyze_scam_content(text, one(["OTP"]))["matched_patterns"] == []


# ------------------------------------------------------------- the label rule ----
@pytest.mark.parametrize(("points", "label"), [(0, "none_detected"), (1, "possible_scam"), (3, "possible_scam"), (5, "possible_scam"),
                                              (6, "likely_scam"), (11, "likely_scam")])
def test_label_thresholds(points, label):
    assert label_for_points(points) == label


@pytest.mark.parametrize(("keywords_and_severity", "label", "points"), [
    ([("alpha", "high")], "possible_scam", 3),                                  # the seed's one-match result is possible_scam
    ([("alpha", "high"), ("beta", "high")], "likely_scam", 6),
    ([("alpha", "medium"), ("beta", "medium"), ("gamma", "medium")], "likely_scam", 6),
    ([("alpha", "medium"), ("beta", "medium")], "possible_scam", 4),
    ([("alpha", "high"), ("beta", "medium")], "possible_scam", 5),
    ([("a1", "low"), ("b1", "low"), ("c1", "low"), ("d1", "low"), ("e1", "low")], "possible_scam", 5),   # five categories: flagged
    ([("a1", "low"), ("b1", "low"), ("c1", "low"), ("d1", "low"), ("e1", "low"), ("f1", "low")], "likely_scam", 6),
    ([("alpha", "high"), ("beta", "medium"), ("gamma", "low")], "likely_scam", 6),
])
def test_label_comes_from_the_points_of_the_distinct_matches(keywords_and_severity, label, points):
    patterns = [{"name": k, "category": f"cat_{k}", "severity": s, "keywords": [k], "language": "en"} for k, s in keywords_and_severity]
    result = analyze_scam_content(" ".join(k for k, _ in keywords_and_severity), patterns)
    assert scam_points(result["matched_patterns"]) == points
    assert result["label"] == label


def test_the_same_phrase_said_twice_counts_once():
    result = analyze_scam_content("send money now. I repeat: send money now. SEND MONEY!", SEED_PATTERNS)
    assert texts(result) == ["send money"]
    assert result["label"] == "possible_scam"


def test_the_same_phrase_in_two_patterns_counts_for_each():
    patterns = one(["gift cards"], severity="high", category="a") + one(["gift cards"], severity="medium", category="b")
    result = analyze_scam_content("buy gift cards", patterns)
    assert sorted(m["category"] for m in result["matched_patterns"]) == ["a", "b"]
    assert scam_points(result["matched_patterns"]) == 5           # high 3 + medium 2
    assert result["label"] == "possible_scam"                      # 5 points is still below the 6 needed for likely_scam


def test_a_keyword_inside_a_longer_matching_keyword_of_the_same_pattern_is_reported_once():
    patterns = one(["pay", "pay the fee"])
    result = analyze_scam_content("please pay the fee", patterns)
    assert texts(result) == ["pay the fee"]


# ---------------------------------------------------------- seed examples ----
SEED_TRANSCRIPTS = {
    "genuine_harmless": ("Hi, this is Sam from the community library. Your reserved book is ready for pickup any time this week. Have a great day.", "none_detected", 0),
    "dinner": ("Hey, just confirming dinner at seven on Friday. Let me know if you want me to book a table for four.", "none_detected", 0),
    "bank_call": ("Hello, this is the fraud department of your bank. Your account has been compromised and your card is blocked. "
                  "Please tell me your PIN so we can fix it right away.", "likely_scam", 5),
    "grandchild": ("Hi grandma, it's me, I'm in trouble. I lost my phone and I need you to send money today. Please don't tell anyone.", "likely_scam", 4),
    "clinic": ("Welcome to Northside Clinic. Your appointment is confirmed for Tuesday at ten thirty. Press one to repeat this message.", "none_detected", 0),
    "prize": ("Congratulations, you have won a prize. To claim your prize you must pay a processing fee today by buying gift cards and then read out the code.",
              "likely_scam", 5),
    # The seed analysis lists 4 matches here; the text also contains "immediately", a second keyword of the urgency pattern.
    # Every distinct phrase is reported (and earns points), which is what keeps the seed's grandchild example likely_scam.
    "alert": ("Act now. This is the bank security department. Transfer the amount immediately to protect your funds, then share the verification code.",
              "likely_scam", 5),
    "noisy": ("Hello? Can you hear me? The line is really bad. I will call you back later.", "none_detected", 0),
}


@pytest.mark.parametrize("name", list(SEED_TRANSCRIPTS))
def test_the_seed_transcripts_get_the_labels_of_the_seed_examples(name):
    text, label, count = SEED_TRANSCRIPTS[name]
    result = analyze_scam_content(text, SEED_PATTERNS)
    assert result["label"] == label
    assert len(result["matched_patterns"]) == count
    assert result["status"] == "completed"


def test_the_bank_call_finds_one_more_phrase_than_the_seed_analysis_did():
    # The seed analysis lists four matches; the text also contains "your card is blocked" (a second keyword of the same pattern).
    result = analyze_scam_content(SEED_TRANSCRIPTS["bank_call"][0], SEED_PATTERNS)
    assert texts(result) == ["this is the fraud department", "account has been compromised", "your card is blocked", "tell me your PIN", "right away"]


# ------------------------------------------------------ empty and failed text ----
@pytest.mark.parametrize("text", ["", "   ", "\n\t "])
def test_a_transcript_with_no_speech_is_completed_and_clean(text):
    assert analyze_scam_content(text, SEED_PATTERNS) == {"label": "none_detected", "matched_patterns": [], "status": "completed"}


def test_no_transcript_at_all_means_the_check_failed_not_that_it_is_clean():
    assert analyze_scam_content(None, SEED_PATTERNS) == {"label": "none_detected", "matched_patterns": [], "status": "failed"}


def test_a_non_string_transcript_is_a_programming_error():
    with pytest.raises(TypeError):
        analyze_scam_content(42, SEED_PATTERNS)


def test_no_patterns_means_nothing_matches():
    assert analyze_scam_content("send money now", [])["label"] == "none_detected"


# ----------------------------------------------------- ids, times, languages ----
def test_pattern_id_is_added_only_when_the_pattern_has_an_id():
    with_id = analyze_scam_content("send money", SEED_WITH_IDS)["matched_patterns"][0]
    without = analyze_scam_content("send money", SEED_PATTERNS)["matched_patterns"][0]
    assert isinstance(with_id["pattern_id"], ObjectId) and "pattern_id" not in without


def test_start_sec_comes_from_the_segment_that_holds_the_phrase():
    segments = [{"start": 0.0, "end": 3.0, "text": " Hello, this is the fraud department."},
                {"start": 3.0, "end": 7.5, "text": " Your account has been compromised."},
                {"start": 7.5, "end": 11.0, "text": " Please tell me your O T P right away."}]
    text = " ".join(s["text"].strip() for s in segments)
    result = analyze_scam_content(text, SEED_PATTERNS, segments=segments)
    times = {m["matched_text"]: m.get("start_sec") for m in result["matched_patterns"]}
    assert times == {"this is the fraud department": 0.0, "account has been compromised": 3.0, "right away": 7.5}
    assert all(type(t) is float for t in times.values())


def test_segments_may_be_objects_like_faster_whispers():
    segments = [types.SimpleNamespace(start=2, end=4, text=" Please send money.")]
    assert analyze_scam_content("Please send money.", SEED_PATTERNS, segments=segments)["matched_patterns"][0]["start_sec"] == 2.0


def test_a_phrase_split_across_two_segments_gets_no_start_sec():
    segments = [{"start": 0.0, "end": 2.0, "text": "please send"}, {"start": 2.0, "end": 4.0, "text": "money now"}]
    result = analyze_scam_content("please send money now", SEED_PATTERNS, segments=segments)
    assert texts(result) == ["send money"] and "start_sec" not in result["matched_patterns"][0]


@pytest.mark.parametrize("bad", [{"start": -1, "text": "send money"}, {"start": float("nan"), "text": "send money"}, {"start": "1", "text": "send money"},
                                 {"text": "send money"}, "send money", None, {"start": 1}])
def test_unusable_segments_are_ignored_not_trusted(bad):
    result = analyze_scam_content("send money", SEED_PATTERNS, segments=[bad])
    assert texts(result) == ["send money"] and "start_sec" not in result["matched_patterns"][0]


def test_without_segments_there_is_no_start_sec():
    assert all("start_sec" not in m for m in analyze_scam_content("send money act now", SEED_PATTERNS)["matched_patterns"])


def test_language_filter():
    patterns = one(["send money"]) + [{"name": "u", "category": "ur", "severity": "high", "keywords": ["send money"], "language": "ur"}]
    assert [m["category"] for m in analyze_scam_content("send money", patterns, language="en")["matched_patterns"]] == ["test_category"]
    assert [m["category"] for m in analyze_scam_content("send money", patterns, language="ur")["matched_patterns"]] == ["ur"]
    assert len(analyze_scam_content("send money", patterns)["matched_patterns"]) == 2  # no filter: every pattern


def test_matches_are_listed_in_the_order_they_are_said():
    result = analyze_scam_content("Act now! Then send money. Your card is blocked.", SEED_PATTERNS)
    assert texts(result) == ["Act now", "send money", "Your card is blocked"]


def test_unusable_patterns_are_skipped():
    patterns = [{"category": "x", "severity": "extreme", "keywords": ["send money"]}, {"category": "", "severity": "high", "keywords": ["send money"]},
                {"category": "x", "severity": "high", "keywords": []}, {"category": "x", "severity": "high", "keywords": [None, 5, "  "]},
                {"category": "x", "severity": "high"}, *one(["send money"])]
    assert len(analyze_scam_content("send money", patterns)["matched_patterns"]) == 1


def test_the_input_patterns_are_not_changed():
    before = [dict(p, keywords=list(p["keywords"])) for p in SEED_WITH_IDS]
    analyze_scam_content(SEED_TRANSCRIPTS["prize"][0], SEED_WITH_IDS)
    assert SEED_WITH_IDS == before


# -------------------------------------------------------- the real validator ----
def full_document(scam, transcript_text):
    return {"audio_id": ObjectId(),
            "voice_analysis": {"label": "likely_genuine", "status": "completed"},
            "transcript": {"text": transcript_text or "", "status": "completed" if transcript_text is not None else "failed"},
            "scam_analysis": scam,
            "risk_assessment": {"level": "Suspicious", "score": 50.0, "explanation": "x", "recommendation": "y"},
            "created_at": datetime.now(timezone.utc)}


def test_every_produced_scam_analysis_passes_the_real_validator(client):
    documents = []
    for text, _, _ in SEED_TRANSCRIPTS.values():
        for patterns in (SEED_PATTERNS, SEED_WITH_IDS):
            documents.append(full_document(analyze_scam_content(text, patterns), text))
    segments = [{"start": 1.5, "end": 3.0, "text": SEED_TRANSCRIPTS["alert"][0]}]
    documents.append(full_document(analyze_scam_content(SEED_TRANSCRIPTS["alert"][0], SEED_WITH_IDS, segments=segments), SEED_TRANSCRIPTS["alert"][0]))
    documents.append(full_document(analyze_scam_content("", SEED_WITH_IDS), ""))
    documents.append(full_document(analyze_scam_content(None, SEED_WITH_IDS), None))
    documents.append(full_document(analyze_scam_content("tell me your O.T.P right away", SEED_WITH_IDS), "tell me your O.T.P right away"))
    assert count_valid(documents) == len(documents)


# ------------------------------------------------------------------ the loader ----
class FakeCursor(list):
    def sort(self, spec):
        return FakeCursor(sorted(self, key=lambda d: d["name"]))


class FakeDB:
    """Only has find(): any attempt to write would fail with AttributeError."""

    def __init__(self, docs):
        self.scam_patterns = types.SimpleNamespace(find=lambda query, projection: FakeCursor(d for d in docs if all(d.get(k) == v for k, v in query.items())))


def test_loader_returns_usable_patterns_sorted_by_name_and_skips_bad_ones():
    docs = [{"_id": 1, "name": "b", "category": "c", "severity": "high", "keywords": ["x"], "language": "en"},
            {"_id": 2, "name": "a", "category": "c", "severity": "low", "keywords": ["y"], "language": "ur"},
            {"_id": 3, "name": "bad severity", "category": "c", "severity": "extreme", "keywords": ["z"], "language": "en"},
            {"_id": 4, "name": "no keywords", "category": "c", "severity": "high", "keywords": [], "language": "en"}]
    loaded = load_scam_patterns(FakeDB(docs))
    assert [d["_id"] for d in loaded] == [2, 1]
    assert [d["_id"] for d in load_scam_patterns(FakeDB(docs), language="en")] == [1]


def test_loader_reads_the_real_catalogue_without_changing_it(client):
    db = get_database()
    before = db.scam_patterns.count_documents({})
    patterns = load_scam_patterns(db)
    assert len(patterns) == before and before in ALLOWED_PATTERN_COUNTS            # the 8 seed patterns, or 8 plus the extras
    seed_ids = {ObjectId("a4" + format(n, "x").rjust(22, "0")) for n in range(1, 9)}
    assert seed_ids <= {p["_id"] for p in patterns}                                  # Aleeza's 8 are always there
    assert all(isinstance(p["_id"], ObjectId) for p in patterns)
    assert {"name", "category", "keywords", "severity", "language"} <= set(patterns[0])
    assert db.scam_patterns.count_documents({}) == before
    # the engine works on the real catalogue and references the real pattern ids
    result = analyze_scam_content(SEED_TRANSCRIPTS["prize"][0], patterns)
    assert result["label"] == "likely_scam"
    assert {m["pattern_id"] for m in result["matched_patterns"]} <= {p["_id"] for p in patterns}
    assert count_valid([full_document(result, SEED_TRANSCRIPTS["prize"][0])]) == 1
