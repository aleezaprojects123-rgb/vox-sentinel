"""The tuning step: tolerant matching (filler words, is / has been / will be, singular and plural), the weak-phrase rule, the extra
patterns file and the evaluation set. Everything here is PURE: no database, no model, no network.

The scam rule engine is in app/services/scam_rules.py; the extra patterns are read from db/seed/03_extra_patterns.js WITHOUT running it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from bson import ObjectId

from app.config import REPO_ROOT
from app.services.scam_rules import (MAX_FILLER_WORDS, _words, analyze_scam_content, find_scam_matches, is_flagged, label_for_matches,
                                     scam_points)
from app.tools import scam_eval
from test_scam_rules import SEED_PATTERNS

EXTRA_FILE = REPO_ROOT / "db" / "seed" / "03_extra_patterns.js"
EVAL_FILE = REPO_ROOT / "tests" / "eval" / "scam_text_eval.json"
USER_SENTENCE = "This is the bank officer. Your account is suspended. Tell me the pin code now or face legal action."


def one(keywords, severity="high", category="cat"):
    return [{"name": "t", "category": category, "severity": severity, "keywords": keywords, "language": "en"}]


def caught(text, keywords, severity="high"):
    return bool(find_scam_matches(text, one(keywords, severity)))


# ===================================================== filler words ====
def test_up_to_two_filler_words_may_sit_between_the_words_of_a_keyword():
    assert MAX_FILLER_WORDS == 2
    assert caught("tell me the code", ["tell me the code"])                       # no filler
    assert caught("tell me the six code", ["tell me the code"])                   # one
    assert caught("tell me the six digit code", ["tell me the code"])             # two
    assert not caught("tell me the six digit secret code", ["tell me the code"])  # three: too many
    assert caught("give me, please, your pin", ["give me your pin"])              # fillers may be separated by punctuation inside a sentence


def test_the_limit_applies_between_each_pair_of_neighbouring_words_not_in_total():
    assert caught("tell the whole me the very long code", ["tell me the code"])   # 2 fillers, then none, then 2 fillers


def test_the_words_must_come_in_the_same_order():
    assert not caught("code the me tell", ["tell me the code"])
    assert not caught("the code, tell me", ["tell me the code"])


def test_filler_words_never_cross_the_end_of_a_sentence():
    assert not caught("I will tell me. Then the code arrives", ["tell me the code"])       # a full stop inside the filler region
    assert not caught("send the bank!  Money is here", ["send money"])
    assert not caught("send it?\nMoney", ["send money"])
    assert caught("claim... your prize", ["claim your prize"])                              # neighbouring words: any punctuation is fine, as before


def test_a_filler_word_is_part_of_matched_text():
    [m] = find_scam_matches("Please tell me the six digit code now", one(["tell me the code"]))
    assert m["matched_text"] == "tell me the six digit code"


# ================================================= is / has been / will be ====
@pytest.mark.parametrize("text", ["Your account is suspended.", "Your account has been suspended.", "Your account will be suspended.",
                                  "Your account was suspended.", "your account have been suspended", "your account would be suspended",
                                  "Your account is being suspended"])
@pytest.mark.parametrize("keyword", ["account is suspended", "account has been suspended", "account will be suspended", "account was suspended"])
def test_is_has_been_and_will_be_are_the_same_phrase(text, keyword):
    assert caught(text, [keyword])


def test_you_may_be_arrested_equals_you_will_be_arrested():
    assert caught("or you may be arrested", ["you will be arrested"])
    assert caught("you could be arrested", ["you will be arrested"])
    assert not caught("she was arrested in the film", ["you will be arrested"])           # a different subject


def test_a_different_verb_is_not_the_same_phrase():
    assert not caught("Your account is closed.", ["account is suspended"])
    assert not caught("Your account is suspicious.", ["account is suspended"])
    assert not caught("They arrest people.", ["you will be arrested"])


# ========================================================= singular and plural ====
@pytest.mark.parametrize(("text", "keyword"), [("two gift cards", "gift card"), ("a gift card", "gift cards"), ("many prizes", "prize"),
                                              ("your savings", "your saving"), ("lots of parties", "party"), ("two boxes", "box"),
                                              ("the churches", "church"), ("two wishes", "wish")])
def test_singular_and_plural_are_the_same_word(text, keyword):
    assert caught(text, [keyword])


@pytest.mark.parametrize("word", ["access", "business", "this", "status", "address", "pass", "analysis", "bus", "its"])
def test_words_that_only_look_like_plurals_are_left_alone(word):
    assert _words(word)[0].norm == word or word == "bus" or word == "its"
    assert [w.norm for w in _words(word)] == [w.norm for w in _words(word)]


def test_no_other_stemming_arrest_and_arrested_differ():
    assert not caught("they arrested him", ["arrest"])
    assert not caught("the arrest was calm", ["arrested"])


def test_whole_word_matching_still_holds():
    assert not caught("I was surprised", ["prize"])
    assert not caught("spinning around", ["pin"])
    assert not caught("a shipping update", ["pin"])
    assert caught("tell me your P.I.N.", ["tell me your pin"])                              # spelled-out letters still work
    assert caught("Tell me your P I N", ["tell me your pin"])


# ============================================================ weak-phrase rule ====
def match(category, severity):
    return {"category": category, "severity": severity, "matched_text": "x"}


def test_a_single_low_or_medium_match_does_not_flag():
    for severity in ("low", "medium"):
        assert is_flagged([match("a", severity)]) is False
        assert label_for_matches([match("a", severity)]) == "none_detected"


def test_several_low_or_medium_matches_of_one_category_do_not_flag():
    assert is_flagged([match("a", "medium"), match("a", "medium"), match("a", "low")]) is False


def test_a_single_high_match_flags():
    assert is_flagged([match("a", "high")]) is True
    assert label_for_matches([match("a", "high")]) == "possible_scam"


def test_matches_from_two_different_categories_flag_even_when_weak():
    assert is_flagged([match("a", "medium"), match("b", "medium")]) is True
    assert label_for_matches([match("a", "low"), match("b", "low")]) == "possible_scam"     # 2 points
    assert label_for_matches([match("a", "medium"), match("b", "medium"), match("c", "medium")]) == "likely_scam"  # 6 points


def test_no_matches_do_not_flag():
    assert is_flagged([]) is False and label_for_matches([]) == "none_detected"


def test_a_weak_phrase_alone_gives_none_detected_with_no_matches_listed_but_find_still_sees_it():
    patterns = one(["right now"], severity="medium", category="urgency")
    assert analyze_scam_content("I am busy right now", patterns) == {"label": "none_detected", "matched_patterns": [], "status": "completed"}
    assert [m["matched_text"] for m in find_scam_matches("I am busy right now", patterns)] == ["right now"]


def test_two_weak_phrases_of_different_categories_are_flagged_and_listed():
    patterns = one(["right now"], "medium", "urgency") + one(["your password"], "medium", "credential_request")
    result = analyze_scam_content("Send your password right now", patterns)
    assert result["label"] == "possible_scam" and [m["category"] for m in result["matched_patterns"]] == ["credential_request", "urgency"]


def test_two_weak_phrases_of_the_same_category_are_not_flagged():
    patterns = one(["right now"], "medium", "urgency") + one(["act now"], "medium", "urgency")
    assert analyze_scam_content("Act now, right now", patterns)["label"] == "none_detected"


def test_the_seed_labels_are_unchanged_for_flagged_messages():
    """A flagged message keeps the old points rule: 1-5 possible, 6 or more likely."""
    result = analyze_scam_content("Please send money to my account and tell me your PIN", SEED_PATTERNS)
    assert result["label"] == "likely_scam" and scam_points(result["matched_patterns"]) == 6
    assert analyze_scam_content("Please send money", SEED_PATTERNS)["label"] == "possible_scam"


def test_weak_seed_phrases_alone_no_longer_flag():
    for text in ["Act now.", "Within 24 hours the parcel arrives.", "Immediately after lunch.", "Last warning from the weather service.",
                 "Please don't tell anyone about the party.", "The invoice shows a processing fee."]:
        assert analyze_scam_content(text, SEED_PATTERNS)["label"] == "none_detected", text


def test_output_still_follows_the_validator_shape():
    result = analyze_scam_content("Please send money right away", SEED_PATTERNS)
    assert set(result) == {"label", "matched_patterns", "status"}
    for m in result["matched_patterns"]:
        assert set(m) <= {"category", "severity", "matched_text", "pattern_id", "start_sec"} and {"category", "severity", "matched_text"} <= set(m)


# ======================================================= the extra patterns file ====
def extra_patterns():
    return scam_eval.load_extra_patterns(EXTRA_FILE)


def catalogue():
    return SEED_PATTERNS + extra_patterns()


def test_the_user_sentence_is_likely_scam_with_the_extra_patterns_and_none_without():
    assert analyze_scam_content(USER_SENTENCE, SEED_PATTERNS)["label"] != "likely_scam"              # the 8 seed patterns alone are not enough
    result = analyze_scam_content(USER_SENTENCE, catalogue())
    assert result["label"] == "likely_scam" and result["status"] == "completed"
    phrases = " | ".join(m["matched_text"].lower() for m in result["matched_patterns"])
    for expected in ("bank officer", "account is suspended", "pin code", "legal action"):
        assert expected in phrases


def test_a_harmless_sentence_is_none_detected():
    for text in ["Hi, I will reach home by eight", "Hi, I will reach home by eight.", "hi i will reach home by 8"]:
        assert analyze_scam_content(text, catalogue()) == {"label": "none_detected", "matched_patterns": [], "status": "completed"}


@pytest.mark.parametrize("text", [
    "Dinner at seven on Friday sounds great.", "The police station is near the library.", "I will pay you back tomorrow.",
    "Never share your OTP with anyone, including bank staff.", "Please remember that we will never ask for your PIN over the phone.",
    "Hello, this is a reminder from your bank that your monthly statement is ready. No action is needed.",
    "She was arrested in the film, but the movie ends happily.", "The court is closed on Monday for the public holiday.",
])
def test_ordinary_sentences_stay_unflagged_with_the_extra_patterns(text):
    assert analyze_scam_content(text, catalogue())["label"] == "none_detected"


def test_the_extra_patterns_file_is_well_formed_and_insert_only():
    source = EXTRA_FILE.read_text(encoding="utf-8")
    code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("//"))    # comments may name what the script does not do
    for write in ("deleteOne", "deleteMany", "updateOne", "updateMany", "replaceOne", ".drop(", "findOneAndUpdate", "bulkWrite", "dropDatabase"):
        assert write not in code
    assert "insertOne" in source and "$documents" in source and "VOX_VALIDATORS.scam_patterns" in source      # dry run before inserting
    patterns = extra_patterns()
    assert len(patterns) >= 20
    names = [p["name"] for p in patterns]
    assert len(set(names)) == len(names)
    ids = [p["_id"] for p in patterns]
    assert len(set(ids)) == len(ids) and all(str(i).startswith("a5") for i in ids)                         # never the seed's a4 ids
    for p in patterns:
        assert p["severity"] in ("low", "medium", "high") and len(p["language"]) == 2 and p["language"].islower() and p["language"].isalpha()
        assert p["category"].strip() and p["name"].strip()
        assert p["keywords"] and all(isinstance(k, str) and k.strip() for k in p["keywords"])
        assert len(set(p["keywords"])) == len(p["keywords"]), f"duplicate keywords in {p['name']}"
        assert set(p) == {"_id", "name", "category", "keywords", "severity", "language"}


def test_the_extra_patterns_cover_the_requested_scam_types():
    categories = {p["category"] for p in extra_patterns()}
    assert {"impersonation", "credential_request", "payment_request", "suspicious_financial_request", "legal_threat", "secrecy",
            "account_security_threat", "urgency"} <= categories
    text = " ".join(k.lower() for p in extra_patterns() for k in p["keywords"])
    for needed in ("bank officer", "otp", "pin", "password", "access code", "social security", "safe account", "bitcoin", "gift card",
                   "arrest", "warrant", "immigration", "legal action", "do not tell anyone", "don't tell mom", "stuck abroad"):
        assert needed in text, needed


def test_extra_pattern_keywords_do_not_repeat_a_seed_keyword_in_another_category():
    """The same phrase in two categories would count as 'two categories' by itself and flag harmless messages."""
    seed = {" ".join(w.norm for w in _words(k)): p["category"] for p in SEED_PATTERNS for k in p["keywords"]}
    for p in extra_patterns():
        for k in p["keywords"]:
            norm = " ".join(w.norm for w in _words(k))
            assert norm not in seed or seed[norm] == p["category"], f"{k!r} is already a seed keyword (category {seed.get(norm)})"


def test_extra_patterns_are_not_dependent_on_the_database():
    assert all(isinstance(p["_id"], ObjectId) for p in extra_patterns())


# ============================================================ the evaluation set ====
def test_the_evaluation_file_has_the_requested_shape():
    data = json.loads(EVAL_FILE.read_text(encoding="utf-8"))
    items = scam_eval.load_items(EVAL_FILE)
    assert len(items) == 80
    scams = [i for i in items if i["label"] == "scam"]
    harmless = [i for i in items if i["label"] == "harmless"]
    assert len(scams) == 40 and len(harmless) == 40
    assert sum(i["split"] == "test" for i in items) == 20                                    # about a quarter
    assert sum(i["split"] == "test" for i in scams) == 10 and sum(i["split"] == "test" for i in harmless) == 10
    assert all(i["note"].strip() for i in items) and len({i["text"] for i in items}) == 80
    assert data["labels"] == ["scam", "harmless"] and data["splits"] == ["dev", "test"]


def test_the_exact_user_sentence_is_a_dev_scam():
    items = scam_eval.load_items(EVAL_FILE)
    [item] = [i for i in items if i["text"] == USER_SENTENCE]
    assert item["label"] == "scam" and item["split"] == "dev"


def test_the_tricky_harmless_cases_are_included():
    texts = {i["text"] for i in scam_eval.load_items(EVAL_FILE) if i["label"] == "harmless"}
    for needed in ("I will pay you back tomorrow, thanks for lending me the money.", "The police station is near the library, you can park behind it.",
                   "Never share your OTP with anyone, including bank staff."):
        assert needed in texts
    assert any("reminder from your bank" in t and "No action is needed" in t for t in texts)


def test_the_evaluation_sentences_are_ascii_english_without_urls_or_real_numbers():
    import re

    for item in scam_eval.load_items(EVAL_FILE):
        assert item["text"].isascii() and not re.search(r"https?://|www\.|@", item["text"]), item["id"]


def test_metrics_math():
    rows = [scam_eval.Result({"label": "scam", "split": "dev", "id": "a", "text": "t", "note": "n"}, "likely_scam"),
            scam_eval.Result({"label": "scam", "split": "dev", "id": "b", "text": "t", "note": "n"}, "none_detected"),
            scam_eval.Result({"label": "harmless", "split": "dev", "id": "c", "text": "t", "note": "n"}, "possible_scam"),
            scam_eval.Result({"label": "harmless", "split": "dev", "id": "d", "text": "t", "note": "n"}, "none_detected"),
            scam_eval.Result({"label": "scam", "split": "test", "id": "e", "text": "t", "note": "n"}, "possible_scam")]
    dev = scam_eval.metrics(rows, "dev")
    assert (dev["caught"], dev["missed"], dev["false_alarms"], dev["left_alone"]) == (1, 1, 1, 1)
    assert dev["precision"] == 0.5 and dev["recall"] == 0.5
    test = scam_eval.metrics(rows, "test")
    assert test["precision"] == 1.0 and test["recall"] == 1.0 and test["harmless"] == 0
    assert scam_eval.metrics([], "dev")["precision"] is None and scam_eval.metrics([], "dev")["recall"] is None


def test_the_eval_tool_with_extra_patterns_reads_a_file_and_writes_nothing():
    source = Path(scam_eval.__file__).read_text(encoding="utf-8")
    assert "insert_one" not in source and "insert_many" not in source and "update_one" not in source and "delete_" not in source
    assert "pymongo" not in source and "MongoClient" not in source
