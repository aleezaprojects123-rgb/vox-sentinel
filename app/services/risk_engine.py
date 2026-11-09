"""Risk engine (Phase 7, step 7.5). Pure Python: no AI model, no database, no network.

assess_risk(voice_analysis, scam_analysis) combines the two INDEPENDENT results into the `risk_assessment` sub-document
(level, score, explanation, recommendation) exactly as docs/database-design.md section 4.3 and the analyses validator
require. It is the only place where voice and scam results meet; neither result is changed or merged.

THE RULES  (every level, score and band below is PROVISIONAL, like the labels in docs/database-design.md)
  Score bands (the same as the simulation): Safe below 20, Suspicious 20 to 79, High Risk 80 and above.

  Both checks completed:
                          scam: none_detected   possible_scam      likely_scam
      voice likely_genuine    Safe 10             Suspicious 55      High Risk 80..90
      voice likely_synthetic  Suspicious 45       Suspicious 70      High Risk 87..97
      voice uncertain         Suspicious 35       Suspicious 60      High Risk 80..90
    (For likely_scam the score rises with the evidence: +1 per scam point above 6, at most +10.)
  * A synthetic voice ALONE is never High Risk: High Risk needs a likely scam in the transcript.
  * A genuine voice NEVER hides scam indicators: any matched pattern makes the level at least Suspicious.
  * An uncertain voice stays uncertain: it counts as no evidence either way, and the explanation says so.

  PARTIAL FAILURE  (PROPOSAL, not yet reviewed: Aleeza must review this rule)
  A check counts as "not checked" when its status is anything other than "completed" (failed or still pending).
  * Both checks not completed: nothing can be assessed. assess_risk raises RiskAssessmentError and the caller must save
    NOTHING.
  * One check not completed: the other check is used alone, the explanation says clearly which part was NOT checked, and
    the level is NEVER Safe (at least Suspicious), because an unchecked recording is not a clean one:
        scam checked alone:   none_detected Suspicious 30 | possible_scam Suspicious 55 | likely_scam High Risk 80..90
        voice checked alone:  likely_genuine Suspicious 30 | uncertain Suspicious 40 | likely_synthetic Suspicious 50
      (A voice result alone is never High Risk, for the same reason as above.)

  Inconsistent input is treated cautiously: matched patterns with the label none_detected count as at least possible_scam.
  Unknown labels raise RiskAssessmentError.
"""

from __future__ import annotations

from typing import Any, Mapping

from app.services.scam_rules import LIKELY_AT, scam_points

VOICE_LABELS = ("likely_genuine", "likely_synthetic", "uncertain")
SCAM_LABELS = ("none_detected", "possible_scam", "likely_scam")
SAFE_BELOW = 20          # provisional score bands
HIGH_RISK_FROM = 80

_SCAM_LEVEL = {"none_detected": 0, "possible_scam": 1, "likely_scam": 2}

# (level, score) when both checks completed, by (voice label, scam level 0/1/2). likely_scam scores are bases (see bonus).
_BOTH = {
    ("likely_genuine", 0): ("Safe", 10), ("likely_genuine", 1): ("Suspicious", 55), ("likely_genuine", 2): ("High Risk", 80),
    ("likely_synthetic", 0): ("Suspicious", 45), ("likely_synthetic", 1): ("Suspicious", 70), ("likely_synthetic", 2): ("High Risk", 87),
    ("uncertain", 0): ("Suspicious", 35), ("uncertain", 1): ("Suspicious", 60), ("uncertain", 2): ("High Risk", 80),
}
_SCAM_ONLY = {0: ("Suspicious", 30), 1: ("Suspicious", 55), 2: ("High Risk", 80)}
_VOICE_ONLY = {"likely_genuine": ("Suspicious", 30), "uncertain": ("Suspicious", 40), "likely_synthetic": ("Suspicious", 50)}

_VOICE_TEXT = {
    "likely_genuine": "The voice is rated likely genuine.",
    "likely_synthetic": "The voice is rated likely synthetic (it may be AI-generated or manipulated).",
    "uncertain": "The voice result is uncertain: the system could not tell whether the voice is real or AI-generated, "
                 "and this is not counted as evidence either way.",
}


class RiskAssessmentError(Exception):
    """No risk assessment can be made (both checks incomplete, or unusable input). Nothing should be saved."""


def level_for_score(score: float) -> str:
    if score >= HIGH_RISK_FROM:
        return "High Risk"
    return "Suspicious" if score >= SAFE_BELOW else "Safe"


# ----------------------------------------------------------------- helpers ----
def _not_checked_phrase(status: Any) -> str:
    return "did not finish yet" if status == "pending" else "failed"


def _scam_sentence(scam: Mapping[str, Any], level: int) -> str:
    matches = scam.get("matched_patterns") or []
    if not matches:
        return "No scam patterns matched in the transcript."
    categories = list(dict.fromkeys(str(m.get("category", "")).replace("_", " ") for m in matches))
    count = len(matches)
    strength = "a likely scam" if level == 2 else "a possible scam"
    return (f"The transcript matched {count} scam phrase{'s' if count != 1 else ''} "
            f"({', '.join(categories)}), which points to {strength}.")


def _recommendation(level: str, voice_ok: bool, scam_ok: bool) -> str:
    if level == "High Risk":
        text = ("Do not send money and do not share personal details, PINs or codes. End the contact and check with the "
                "organisation or person using a number you already know.")
    elif level == "Suspicious":
        text = "Be careful. Check who is contacting you through an official channel before you act, and do not share codes or send money."
    else:
        text = "No action needed."
    if not (voice_ok and scam_ok):
        missing = "voice" if not voice_ok else "scam"
        text += f" The {missing} check is missing, so treat that part as unknown and run the analysis again."
    return text


# --------------------------------------------------------------- the engine ----
def assess_risk(voice_analysis: Mapping[str, Any], scam_analysis: Mapping[str, Any]) -> dict[str, Any]:
    """Combine voice_analysis and scam_analysis into a risk_assessment dict (see the module docstring for the rules)."""
    voice_ok = voice_analysis.get("status") == "completed"
    scam_ok = scam_analysis.get("status") == "completed"
    if not voice_ok and not scam_ok:
        raise RiskAssessmentError("Both the voice check and the scam check did not complete, so no risk assessment can be made. Nothing should be saved.")

    voice_label = voice_analysis.get("label")
    if voice_ok and voice_label not in VOICE_LABELS:
        raise RiskAssessmentError(f"Unknown voice label: {voice_label!r}")
    scam_level = 0
    if scam_ok:
        label = scam_analysis.get("label")
        if label not in SCAM_LABELS:
            raise RiskAssessmentError(f"Unknown scam label: {label!r}")
        matches = scam_analysis.get("matched_patterns") or []
        scam_level = max(_SCAM_LEVEL[label], 1 if matches else 0)  # matches with the label none_detected: be cautious
    points = scam_points(scam_analysis.get("matched_patterns") or []) if scam_ok else 0

    if voice_ok and scam_ok:
        level, score = _BOTH[(voice_label, scam_level)]
    elif scam_ok:
        level, score = _SCAM_ONLY[scam_level]
    else:
        level, score = _VOICE_ONLY[voice_label]
    if level == "High Risk":
        score += min(10, max(0, points - LIKELY_AT))
    assert level == level_for_score(score), "internal error: score and level disagree"

    # ---- plain-language explanation: which evidence led to the level
    parts = []
    parts.append(_VOICE_TEXT[voice_label] if voice_ok else
                 f"The voice check {_not_checked_phrase(voice_analysis.get('status'))}, so the voice was NOT checked.")
    parts.append(_scam_sentence(scam_analysis, scam_level) if scam_ok else
                 f"The scam check {_not_checked_phrase(scam_analysis.get('status'))}, so the transcript was NOT checked for scam language.")
    if not (voice_ok and scam_ok):
        used = "scam check" if scam_ok else "voice check"
        parts.append(f"Because part of the analysis is missing, this result rests on the {used} alone and is never rated Safe.")
    elif voice_label == "likely_genuine" and scam_level > 0:
        parts.append("A genuine voice does not make the content safe.")
    elif voice_label == "likely_synthetic" and scam_level < 2:
        parts.append("A synthetic voice alone is not evidence of a scam, so it is not rated High Risk.")
    parts.append(f"Overall risk: {level}.")

    return {
        "level": level,
        "score": float(score),
        "explanation": " ".join(parts),
        "recommendation": _recommendation(level, voice_ok, scam_ok),
    }
