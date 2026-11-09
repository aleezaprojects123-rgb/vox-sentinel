"""Scam rule engine (Phase 7, step 7.4, made more tolerant in the tuning step). Pure Python: no AI model, no database, no network.

analyze_scam_content(text, patterns, segments=None, language=None) returns the `scam_analysis` sub-document of an
`analyses` document, exactly as the analyses validator (db/schemas/validators.js) and docs/database-design.md
section 4.3 require:

    { "label": "none_detected" | "possible_scam" | "likely_scam",
      "matched_patterns": [ { "category", "severity", "matched_text", ["pattern_id"], ["start_sec"] } ],
      "status": "completed" | "failed" }

HOW MATCHING WORKS  (all of it is explainable; there is no machine learning)
  * Case-insensitive, on WHOLE WORDS only. The text and every keyword are cut into words (letters and digits; an apostrophe
    inside a word stays: it's, don't). Punctuation and extra spaces between words are ignored. "prize" never matches inside
    "surprised", and "pin" never matches inside "spinning".
  * The words of a keyword must appear IN THE SAME ORDER. Up to MAX_FILLER_WORDS (2) other words may sit between two
    neighbouring words of the keyword, so the keyword "tell me the code" matches "tell me the six digit code" and
    "give me your pin" matches "give me, please, your pin". More than two filler words, or a filler region that crosses the end
    of a sentence (. ! ? ;), is not a match. Directly neighbouring words may still be separated by any punctuation.
  * Equivalent forms. Before comparing, every word is brought to a simple standard form, on both sides:
      - is / are / was / were / am / be / been, and the pairs has been / have been / had been / will be / would be / may be /
        could be / is being ... all become the single word "is". So "account is suspended", "account has been suspended" and
        "account will be suspended" are the same phrase. (Also "you may be arrested" = "you will be arrested".)
      - a plural becomes its singular by a few plain rules (cards -> card, savings -> saving, ies -> y, ches/shes/xes
        -> drop es, a final s -> dropped when the word is longer than 3 letters and does not end in ss, us or is).
    There is no other stemming: "arrest" and "arrested" are different words.
  * Spelled-out letters. Whisper often writes spoken letters apart ("O T P", "O.T.P.", "o-t-p", "P. I. N."). A run of 3 or
    more single letters separated only by spaces, dots, hyphens or commas is read as one word, so those match "OTP" / "PIN".
  * `matched_text` is the text exactly as it appears in the transcript, from the first to the last matched word (filler words
    included), with the original capitalisation and punctuation.
  * Each (pattern, keyword) is reported once, at its first occurrence, in the order they appear. If one keyword's words lie
    inside a longer keyword of the same pattern that also matched, only the longer one is kept.
  * `pattern_id` is added when the pattern has an `_id`. `start_sec` is the start of the first Whisper segment whose text
    contains the phrase (a segment start, not the exact word; a phrase split across two segments gets none).
  * `language`: if given, only patterns written in that language are used.

WHEN A MESSAGE IS FLAGGED  (the weak-phrase rule; PROVISIONAL)
  A single weak phrase must not flag a message. Every match has a severity (from its pattern). The message is FLAGGED only if
      * at least one match has severity "high", OR
      * the matches come from at least TWO DIFFERENT CATEGORIES.
  A low or medium match on its own, or several low/medium matches that all belong to ONE category, do not flag the message.
  Then the result is label "none_detected" with NO matched_patterns (so "none_detected" always means "no list of matches",
  as in docs/database-design.md). The weak phrases are still available to tools through find_scam_matches().

HOW THE LABEL IS DECIDED FOR A FLAGGED MESSAGE  (PROVISIONAL, unchanged since step 7.4; it follows the seed)
  Every distinct match earns points by the severity of its pattern: high 3, medium 2, low 1. Add them up:
      1 to 5 points    -> possible_scam
      6 or more points -> likely_scam
  (An unflagged message is none_detected whatever its points.) One high match (3) is "possible_scam"; the seed's four-match
  results are "likely_scam"; two high matches, or three medium ones from two categories, reach "likely_scam".

STATUS
  * text is None (no transcript could be produced): status "failed", label "none_detected", no matches. As in the seed data,
    "none_detected" then means NOTHING WAS CHECKED, not "clean". The risk engine treats it that way.
  * text is "" or only blanks (a transcript with no speech): status "completed", label "none_detected".
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

SEVERITIES = ("low", "medium", "high")
SEVERITY_POINTS = {"low": 1, "medium": 2, "high": 3}
POSSIBLE_AT = 1   # provisional thresholds, see the module docstring
LIKELY_AT = 6
MAX_FILLER_WORDS = 2          # filler words allowed between two neighbouring words of a keyword
MIN_CATEGORIES_TO_FLAG = 2    # matches from this many different categories flag a message even without a "high" match

_WORD = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)*")
_LETTER_SEPARATORS = set(" \t\r\n.-,")
_SENTENCE_BREAK = re.compile(r"[.!?;\n]")
MIN_SPELLED_LETTERS = 3

# Forms of "to be" that all become the single word "is" (so "is", "has been" and "will be" are the same).
_BE_WORDS = {"is", "are", "was", "were", "am", "be", "been", "being"}
_BE_PAIRS = {("has", "been"), ("have", "been"), ("had", "been"), ("will", "be"), ("would", "be"), ("shall", "be"), ("should", "be"),
             ("may", "be"), ("might", "be"), ("could", "be"), ("can", "be"), ("is", "being"), ("are", "being"), ("was", "being")}


@dataclass(frozen=True)
class _Word:
    norm: str          # the standard form used for comparing (lower case, "to be" -> "is", plural -> singular)
    start: int         # offset in the original text
    end: int
    brk: bool = False  # True if a sentence break (. ! ? ; or a new line) follows this word before the next one


# ------------------------------------------------------------------ words ----
def _stem(word: str) -> str:
    """The simple plural -> singular rule described in the module docstring."""
    if "'" in word or len(word) <= 3 or word.isdigit():
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("sses", "shes", "ches", "xes")):
        return word[:-2]
    if word.endswith(("ss", "us", "is")):
        return word
    return word[:-1] if word.endswith("s") else word


def _words(text: str) -> list[_Word]:
    """Cut text into words in their standard form: spelled-out letters joined, forms of "to be" unified, plurals made singular."""
    raw = [_Word(m.group().lower().replace("’", "'"), m.start(), m.end()) for m in _WORD.finditer(text)]

    # 1. a run of 3 or more spelled-out single letters becomes one word
    merged: list[_Word] = []
    i = 0
    while i < len(raw):
        j = i
        while (j + 1 < len(raw) and len(raw[j].norm) == 1 and raw[j].norm.isalpha() and len(raw[j + 1].norm) == 1
               and raw[j + 1].norm.isalpha() and set(text[raw[j].end:raw[j + 1].start]) <= _LETTER_SEPARATORS):
            j += 1
        if j - i + 1 >= MIN_SPELLED_LETTERS:
            merged.append(_Word("".join(w.norm for w in raw[i:j + 1]), raw[i].start, raw[j].end))
            i = j + 1
        else:
            merged.append(raw[i])
            i += 1

    # 2. "has been" / "will be" / ... and a lone "is" / "was" / "be" ... all become "is"; 3. plurals become singular
    unified: list[_Word] = []
    i = 0
    while i < len(merged):
        w = merged[i]
        if i + 1 < len(merged) and (w.norm, merged[i + 1].norm) in _BE_PAIRS:
            unified.append(_Word("is", w.start, merged[i + 1].end))
            i += 2
            continue
        unified.append(_Word("is" if w.norm in _BE_WORDS else _stem(w.norm), w.start, w.end))
        i += 1

    # 4. remember where sentences end, so filler words never reach across a sentence
    result = []
    for k, w in enumerate(unified):
        gap = text[w.end:unified[k + 1].start] if k + 1 < len(unified) else ""
        result.append(_Word(w.norm, w.start, w.end, bool(_SENTENCE_BREAK.search(gap))))
    return result


def _extend(words: Sequence[_Word], phrase: Sequence[str], k: int, last: int) -> int | None:
    """Match phrase[k:] after the word at index `last`; return the index of the final matched word, or None."""
    if k == len(phrase):
        return last
    for gap in range(MAX_FILLER_WORDS + 1):
        j = last + 1 + gap
        if j >= len(words):
            break
        if gap > 0 and any(words[m].brk for m in range(last, j)):   # filler words may not cross the end of a sentence
            break
        if words[j].norm == phrase[k]:
            end = _extend(words, phrase, k + 1, j)
            if end is not None:
                return end
    return None


def _find(words: Sequence[_Word], phrase: Sequence[str]) -> tuple[int, int] | None:
    """(index of the first matched word, index of the last matched word) of the first place `phrase` matches, else None."""
    for i in range(len(words)):
        if words[i].norm == phrase[0]:
            end = _extend(words, phrase, 1, i)
            if end is not None:
                return i, end
    return None


# ------------------------------------------------------------------ inputs ----
def _clean_pattern(pattern: Mapping[str, Any]) -> tuple[Any, str, str, list[list[str]]] | None:
    """(pattern_id, category, severity, keyword word-lists) for a usable pattern, or None (unusable patterns are skipped)."""
    category, severity, keywords = pattern.get("category"), pattern.get("severity"), pattern.get("keywords")
    if not isinstance(category, str) or not category.strip() or severity not in SEVERITIES or not isinstance(keywords, (list, tuple)):
        return None
    phrases = [[w.norm for w in _words(k)] for k in keywords if isinstance(k, str)]
    phrases = [p for p in phrases if p]
    return (pattern.get("_id"), category, severity, phrases) if phrases else None


def _segment(item: Any) -> tuple[str, float] | None:
    """(text, start seconds) of a Whisper segment given as an object (.text/.start) or a dict, else None."""
    text = item.get("text") if isinstance(item, Mapping) else getattr(item, "text", None)
    start = item.get("start") if isinstance(item, Mapping) else getattr(item, "start", None)
    if not isinstance(text, str) or isinstance(start, bool) or not isinstance(start, (int, float)) or not math.isfinite(start) or start < 0:
        return None
    return text, float(start)


def scam_points(matched_patterns: Iterable[Mapping[str, Any]]) -> int:
    """The points of a list of matches (high 3, medium 2, low 1)."""
    return sum(SEVERITY_POINTS.get(m.get("severity"), 0) for m in matched_patterns)


def label_for_points(points: int) -> str:
    """The label for a number of points, WITHOUT the weak-phrase rule (see label_for_matches for the full decision)."""
    if points >= LIKELY_AT:
        return "likely_scam"
    return "possible_scam" if points >= POSSIBLE_AT else "none_detected"


def is_flagged(matched_patterns: Iterable[Mapping[str, Any]]) -> bool:
    """The weak-phrase rule: flagged only with a high-severity match, or matches from at least two different categories."""
    matches = list(matched_patterns)
    if any(m.get("severity") == "high" for m in matches):
        return True
    return len({m.get("category") for m in matches}) >= MIN_CATEGORIES_TO_FLAG


def label_for_matches(matched_patterns: Iterable[Mapping[str, Any]]) -> str:
    """The label for a list of matches: none_detected unless the message is flagged, then by points."""
    matches = list(matched_patterns)
    return label_for_points(scam_points(matches)) if is_flagged(matches) else "none_detected"


# ------------------------------------------------------------------ the rule ----
def find_scam_matches(text: str | None, patterns: Iterable[Mapping[str, Any]], segments: Iterable[Any] | None = None,
                      language: str | None = None) -> list[dict[str, Any]]:
    """EVERY phrase found in the text, weak ones included, in the order said (no flagging rule applied)."""
    if not text or not isinstance(text, str):
        return []
    words = _words(text)
    segment_words = [(_words(t), start) for t, start in filter(None, (_segment(s) for s in (segments or [])))]

    found: list[tuple[int, dict[str, Any]]] = []  # (position in the text, match)
    for pattern in patterns:
        if language is not None and pattern.get("language") != language:
            continue
        cleaned = _clean_pattern(pattern)
        if cleaned is None:
            continue
        pattern_id, category, severity, phrases = cleaned

        hits = []  # (first word index, last word index + 1, phrase)
        for phrase in phrases:
            at = _find(words, phrase)
            if at is not None:
                hits.append((at[0], at[1] + 1, phrase))
        # a keyword lying inside a longer keyword of the same pattern that also matched is not reported twice
        hits = [h for h in hits if not any(o is not h and o[0] <= h[0] and h[1] <= o[1] and (o[1] - o[0]) > (h[1] - h[0]) for o in hits)]

        for first, last, phrase in hits:
            start_char, end_char = words[first].start, words[last - 1].end
            match: dict[str, Any] = {"category": category, "severity": severity, "matched_text": text[start_char:end_char]}
            if pattern_id is not None:
                match["pattern_id"] = pattern_id
            for seg_words, seg_start in segment_words:
                if _find(seg_words, phrase) is not None:
                    match["start_sec"] = seg_start
                    break
            found.append((start_char, match))
    return [m for _, m in sorted(found, key=lambda pair: pair[0])]


def analyze_scam_content(text: str | None, patterns: Iterable[Mapping[str, Any]], segments: Iterable[Any] | None = None,
                         language: str | None = None) -> dict[str, Any]:
    """Return the scam_analysis sub-document for a transcript (see the module docstring for every rule)."""
    if text is None:
        return {"label": "none_detected", "matched_patterns": [], "status": "failed"}
    if not isinstance(text, str):
        raise TypeError("text must be a string, or None when no transcript could be produced")

    matches = find_scam_matches(text, patterns, segments, language)
    if not is_flagged(matches):   # weak phrases alone do not flag a message, and "none_detected" carries no list of matches
        return {"label": "none_detected", "matched_patterns": [], "status": "completed"}
    return {"label": label_for_points(scam_points(matches)), "matched_patterns": matches, "status": "completed"}
