"""Scam rule engine (Phase 7, step 7.4). Pure Python: no AI model, no database, no network.

analyze_scam_content(text, patterns, segments=None, language=None) returns the `scam_analysis` sub-document of an
`analyses` document, exactly as the analyses validator (db/schemas/validators.js) and docs/database-design.md
section 4.3 require:

    { "label": "none_detected" | "possible_scam" | "likely_scam",
      "matched_patterns": [ { "category", "severity", "matched_text", ["pattern_id"], ["start_sec"] } ],
      "status": "completed" | "failed" }

HOW MATCHING WORKS
  * Case-insensitive, on WHOLE WORDS / PHRASES only. The text and every keyword are cut into words (letters and digits;
    an apostrophe inside a word stays: it's, don't). Punctuation, extra spaces and hyphens between words are ignored.
    A keyword matches only when all its words appear next to each other, so "prize" never matches inside "surprised",
    and "pin" never matches inside "spinning". There is no stemming: "gift card" does not match the keyword "gift cards".
  * Spelled-out letters. Whisper often writes spoken letters apart ("O T P", "O.T.P.", "o-t-p", "P. I. N."). A run of 3 or
    more single letters separated only by spaces, dots, hyphens or commas is read as one word, so those match the keyword
    "OTP" / "PIN". (Runs of 1 or 2 single letters are left alone, so ordinary text like "I saw a cat" is never merged.)
  * `matched_text` is the text exactly as it appears in the transcript (original capitalisation and punctuation).
  * Each (pattern, keyword) is reported once, at its first occurrence, in the order they appear in the text. If one
    keyword's words lie inside a longer keyword of the same pattern that also matched, only the longer one is kept.
  * `pattern_id` is added when the pattern has an `_id` (a reference to scam_patterns, optional in the design).
  * `start_sec`: when Whisper segments are given, the start time of the first segment whose text contains the phrase.
    This is the SEGMENT's start, not the exact word time. A phrase split across two segments gets no start_sec.
  * `language`: if given, only patterns written in that language are used (patterns carry an ISO 639-1 code).

HOW THE LABEL IS DECIDED  (PROVISIONAL: it must be reviewed together with the real detector; it follows the seed examples)
  Every distinct match earns points by the severity of its pattern: high 3, medium 2, low 1. Add them up.
      0 points            -> none_detected
      1 to 5 points       -> possible_scam
      6 or more points    -> likely_scam
  Seed check (db/seed/01_seed.js): one high match (3 points) is "possible_scam"; the seed's four-match results (9 to 11
  points) are "likely_scam". Two high matches, or three medium ones, are enough for "likely_scam"; one high plus one
  medium (5 points) stays "possible_scam".

STATUS
  * text is None (no transcript could be produced): status "failed", label "none_detected", no matches. As in the seed
    data, "none_detected" then means NOTHING WAS CHECKED, not "clean". The risk engine treats it that way.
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

_WORD = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)*")
_LETTER_SEPARATORS = set(" \t\r\n.-,")
MIN_SPELLED_LETTERS = 3


@dataclass(frozen=True)
class _Word:
    norm: str   # lower case, curly apostrophes made straight
    start: int  # offset in the original text
    end: int


# ------------------------------------------------------------------ words ----
def _words(text: str) -> list[_Word]:
    """Cut text into words and read runs of spelled-out letters as single words."""
    raw = [_Word(m.group().lower().replace("’", "'"), m.start(), m.end()) for m in _WORD.finditer(text)]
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
    return merged


def _find(words: Sequence[_Word], phrase: Sequence[str]) -> int | None:
    """Index of the first place where `phrase` (a list of words) appears as consecutive words, else None."""
    n = len(phrase)
    for i in range(len(words) - n + 1):
        if all(words[i + k].norm == phrase[k] for k in range(n)):
            return i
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
    if points >= LIKELY_AT:
        return "likely_scam"
    return "possible_scam" if points >= POSSIBLE_AT else "none_detected"


# ------------------------------------------------------------------ the rule ----
def analyze_scam_content(text: str | None, patterns: Iterable[Mapping[str, Any]], segments: Iterable[Any] | None = None,
                         language: str | None = None) -> dict[str, Any]:
    """Return the scam_analysis sub-document for a transcript (see the module docstring for every rule)."""
    if text is None:
        return {"label": "none_detected", "matched_patterns": [], "status": "failed"}
    if not isinstance(text, str):
        raise TypeError("text must be a string, or None when no transcript could be produced")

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
                hits.append((at, at + len(phrase), phrase))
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

    matched = [m for _, m in sorted(found, key=lambda pair: pair[0])]
    return {"label": label_for_points(scam_points(matched)), "matched_patterns": matched, "status": "completed"}
