"""Simulated analysis of a submission (Phase 6, step 6.5).

analyze_audio(submission) returns one complete `analyses` document: audio_id, voice_analysis,
transcript, scam_analysis, risk_assessment and created_at. It is a SIMULATION:

  * No audio is read, nothing is transcribed and no voice detection runs. Only the submission's
    `_id` and `file_hash` are used. Every result is a placeholder and says so: the transcript is
    labelled fictional sample text, the model name starts with "simulated", and the risk
    explanation and recommendation start with "[SIMULATED]".
  * The result is chosen deterministically from the file hash, so the same file always gets the
    same result (apart from `created_at`).
  * Voice authenticity and scam content are independent, as in docs/database-design.md: a
    synthetic voice alone never means scam, and a genuine voice never hides scam indicators.
    Only risk_assessment combines the two.

Labels, status values and field names are exactly those of docs/database-design.md, the validators in
db/schemas/validators.js and the seed analyses in db/seed/01_seed.js. Nothing here touches the database,
so Phase 7 can replace the inside of analyze_audio (FFmpeg, Whisper, the voice model and the rule engine)
without changing the endpoint or any database code.

Risk levels and scores are PROVISIONAL (the thresholds are not defined yet): in these simulations
Safe is below 20, Suspicious is 20-79 and High Risk is 80 and above, which is consistent with the seed data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

SCENARIOS = ("genuine_harmless", "genuine_scam", "synthetic_harmless", "synthetic_scam", "uncertain")

SIMULATED = "[SIMULATED]"
SAMPLE_BANNER = "[SIMULATED SAMPLE TEXT - fictional, not a real transcript]"
MODEL_NAME = "simulated-voice-detector-v0"

_HASH = re.compile(r"^[a-f0-9]{64}$")


class AnalysisFailed(Exception):
    """The simulation could not produce a complete result. Nothing must be saved."""


@dataclass(frozen=True)
class _Scenario:
    voice_label: str
    voice_confidence: tuple[float, float]       # fictional model-score range
    transcript: str                             # obviously fictional sample text
    matches: tuple[tuple[str, str, str], ...]   # (category, severity, phrase that appears in the text)
    scam_label: str
    risk_level: str
    risk_score: tuple[int, int]                 # provisional score range
    explanation: str
    recommendation: str


_SCENARIOS: dict[str, _Scenario] = {
    # Genuine voice + harmless content
    "genuine_harmless": _Scenario(
        voice_label="likely_genuine",
        voice_confidence=(0.80, 0.95),
        transcript=f"{SAMPLE_BANNER} Hello, this is a made-up example message about a fictional library book that is ready for pickup.",
        matches=(),
        scam_label="none_detected",
        risk_level="Safe",
        risk_score=(5, 15),
        explanation=f"{SIMULATED} Placeholder result, no audio was analysed. The voice is rated likely genuine and no scam patterns matched in the sample text.",
        recommendation=f"{SIMULATED} Example advice for a low-risk result: no action needed.",
    ),
    # Genuine voice + scam indicators: a genuine voice does not make the content safe
    "genuine_scam": _Scenario(
        voice_label="likely_genuine",
        voice_confidence=(0.80, 0.95),
        transcript=(f"{SAMPLE_BANNER} This is a made-up example of a scam call. This is the fraud department. "
                    "Your account will be suspended. Tell me your PIN right away."),
        matches=(
            ("impersonation", "high", "this is the fraud department"),
            ("account_security_threat", "high", "account will be suspended"),
            ("credential_request", "high", "Tell me your PIN"),
            ("urgency", "medium", "right away"),
        ),
        scam_label="likely_scam",
        risk_level="High Risk",
        risk_score=(80, 90),
        explanation=(f"{SIMULATED} Placeholder result, no audio was analysed. The voice is rated likely genuine, but the sample text matched "
                     "impersonation, account-threat, credential-request and urgency patterns. A genuine voice does not make the content safe."),
        recommendation=f"{SIMULATED} Example advice for a high-risk result: do not share a PIN or codes; end the call and contact the organisation on a number you already know.",
    ),
    # Synthetic voice + harmless content: a synthetic voice alone is not a scam
    "synthetic_harmless": _Scenario(
        voice_label="likely_synthetic",
        voice_confidence=(0.85, 0.97),
        transcript=f"{SAMPLE_BANNER} Welcome to the made-up Example Clinic. Your fictional appointment is confirmed. Press one to repeat this message.",
        matches=(),
        scam_label="none_detected",
        risk_level="Suspicious",
        risk_score=(40, 50),
        explanation=(f"{SIMULATED} Placeholder result, no audio was analysed. The voice is rated likely synthetic, but no scam patterns matched in the "
                     "sample text. A synthetic voice alone is not evidence of a scam."),
        recommendation=f"{SIMULATED} Example advice: no scam content found; if you did not expect an automated call, verify the sender.",
    ),
    # Synthetic voice + scam indicators
    "synthetic_scam": _Scenario(
        voice_label="likely_synthetic",
        voice_confidence=(0.85, 0.97),
        transcript=(f"{SAMPLE_BANNER} This is a made-up example of a scam call. Congratulations, you have won a prize. "
                    "To claim your prize you must pay a processing fee with gift cards."),
        matches=(
            ("suspicious_financial_request", "medium", "you have won"),
            ("suspicious_financial_request", "medium", "claim your prize"),
            ("suspicious_financial_request", "medium", "processing fee"),
            ("suspicious_financial_request", "high", "gift cards"),
        ),
        scam_label="likely_scam",
        risk_level="High Risk",
        risk_score=(90, 98),
        explanation=(f"{SIMULATED} Placeholder result, no audio was analysed. The voice is rated likely synthetic and the sample text matched "
                     "prize-fee and gift-card payment patterns."),
        recommendation=f"{SIMULATED} Example advice for a high-risk result: do not pay or share codes; delete the message and report it.",
    ),
    # Uncertain voice result, completed: inconclusive, not a failure
    "uncertain": _Scenario(
        voice_label="uncertain",
        voice_confidence=(0.45, 0.60),
        transcript=f"{SAMPLE_BANNER} Hello? This is a made-up example of a noisy line. I will call back later.",
        matches=(),
        scam_label="none_detected",
        risk_level="Suspicious",
        risk_score=(30, 40),
        explanation=(f"{SIMULATED} Placeholder result, no audio was analysed. The voice result is uncertain and no scam patterns matched in the "
                     "sample text, so the result is inconclusive."),
        recommendation=f"{SIMULATED} Example advice for an inconclusive result: re-record in a quieter place if the content matters.",
    ),
}


def _fraction(file_hash: str, offset: int) -> float:
    """A stable number in [0, 1] taken from 8 hex digits of the hash."""
    return int(file_hash[offset:offset + 8], 16) / 0xFFFFFFFF


def scenario_for(file_hash: str) -> str:
    """The scenario chosen for a file hash (the same hash always gives the same scenario)."""
    if not isinstance(file_hash, str) or not _HASH.match(file_hash):
        raise AnalysisFailed("The submission has no valid SHA-256 file_hash, so no simulated result can be chosen.")
    return SCENARIOS[int(file_hash[:8], 16) % len(SCENARIOS)]


def analyze_audio(submission: Mapping[str, Any], *, scenario: str | None = None) -> dict[str, Any]:
    """Return a complete simulated `analyses` document for a submission (not yet inserted).

    `scenario` is for demos and tests only; without it the scenario comes from the file hash.
    Raises AnalysisFailed if no complete result can be produced.
    """
    try:
        audio_id = submission["_id"]
        file_hash = submission["file_hash"]
    except (KeyError, TypeError) as exc:
        raise AnalysisFailed("The submission has no _id or file_hash.") from exc

    chosen = scenario if scenario is not None else scenario_for(file_hash)
    if chosen not in _SCENARIOS:
        raise AnalysisFailed(f"Unknown scenario '{chosen}'. Known scenarios: {', '.join(SCENARIOS)}.")
    if not isinstance(file_hash, str) or not _HASH.match(file_hash):
        raise AnalysisFailed("The submission has no valid SHA-256 file_hash.")
    spec = _SCENARIOS[chosen]

    text = spec.transcript
    matched = []
    for category, severity, phrase in spec.matches:
        # Case-insensitive, as db/seed/01_seed.js does; matched_text keeps the text's own capitalisation.
        position = text.lower().find(phrase.lower())
        if position == -1:  # a matched phrase must really occur in the sample text
            raise AnalysisFailed(f"Internal error: '{phrase}' is not in the sample text.")
        matched.append((position, {"category": category, "severity": severity, "matched_text": text[position:position + len(phrase)]}))
    matched_patterns = [item for _, item in sorted(matched, key=lambda pair: pair[0])]

    low, high = spec.voice_confidence
    score_low, score_high = spec.risk_score
    return {
        "audio_id": audio_id,
        "voice_analysis": {
            "label": spec.voice_label,
            "confidence": round(low + (high - low) * _fraction(file_hash, 8), 2),
            "model_name": MODEL_NAME,
            "status": "completed",
        },
        "transcript": {
            "text": text,
            "language": "en",
            "status": "completed",
        },
        "scam_analysis": {
            "label": spec.scam_label,
            "matched_patterns": matched_patterns,
            "status": "completed",
        },
        "risk_assessment": {
            "level": spec.risk_level,
            "score": float(round(score_low + (score_high - score_low) * _fraction(file_hash, 16))),
            "explanation": spec.explanation,
            "recommendation": spec.recommendation,
        },
        "created_at": datetime.now(timezone.utc),
    }
