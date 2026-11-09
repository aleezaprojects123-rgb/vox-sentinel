"""The REAL analysis pipeline (Phase 7, step 7.6), used when ANALYSIS_MODE=real.

analyze_real(submission, db, settings) turns one stored submission into a complete `analyses` document (audio_id,
voice_analysis, transcript, scam_analysis, risk_assessment, created_at). It reads from MongoDB (the scam_patterns catalogue,
one read-only find) but never writes: the caller inserts the document through the same path the simulation uses, so the
analyses validator still checks it.

  1. find the stored audio file (missing file: nothing can run, see below);
  2. convert it to a 16 kHz mono WAV in a temporary folder that is ALWAYS deleted afterwards (app/utils/media.py);
  3. faster-whisper (app/services/transcriber.py) gives the transcript and the segments with start times;
  4. the voice detector (app/services/voice_detector.py) judges the same WAV;
  5. the scam rules (app/services/scam_rules.py) read the transcript, with the patterns from the scam_patterns collection;
  6. the risk engine (app/services/risk_engine.py) combines the two results, with its partial-failure rule.

THE TWO PATHS STAY INDEPENDENT. The voice check and the scam check never depend on each other's result: if one fails, the
other still runs and is stored. (The scam check does need a transcript, and the transcript is its own step, so "transcription
failed" means the scam check could not run, but the voice check is unaffected.)

WHEN THINGS FAIL  (nothing is guessed; every failure is stored as status "failed" for that part)
  * both the voice check and the scam check failed (this includes a missing audio file and a failed conversion): nothing is
    returned to save. AnalysisFailed is raised with a generic message and the caller saves NOTHING.
  * only one of them failed: the document is still created. The risk engine uses the other path alone, says in the explanation
    which part was NOT checked, and never rates the recording Safe (its partial-failure rule, a proposal Aleeza must review).

DECISIONS TAKEN HERE (all flagged in app/README.md)
  * EMPTY TRANSCRIPT (silence, music, no speech). The transcript validator allows text "" and requires a status. Whisper did run,
    so the honest record is transcript {"text": "", "status": "completed"} (no language: it cannot be detected from nothing),
    and scam_analysis completed / none_detected, because there is nothing to match. But "nothing said" is not "nothing
    suspicious": such a recording is NEVER rated Safe. If the risk engine says Safe, it becomes Suspicious (score 30), and the
    explanation says that no speech was found.
  * LANGUAGE WITHOUT PATTERNS. The patterns are written in one language each. If Whisper detects a language for which the
    catalogue has no patterns (or the catalogue is empty or cannot be read), the scam check is recorded as FAILED, never as
    "clean": it could not run.
  * The document has no field for the Whisper model or the settings used (the validator allows no extra fields), so only the
    voice model name (voice_analysis.model_name, with its revision) is recorded.

PRIVACY. Transcript text and file paths are never logged and never put in an error message. Failures are logged with the
exception TYPE only.

MEMORY. Whisper and the voice detector are loaded once, lazily. One analysis runs at a time (_INFERENCE_LOCK), so two uploads
cannot load a model twice or run two heavy inferences at once on a laptop.
"""

from __future__ import annotations

import logging
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from app.config import REPO_ROOT, Settings
from app.services import scam_pattern_loader, transcriber, voice_detector
from app.services.analysis_service import AnalysisFailed
from app.services.risk_engine import RiskAssessmentError, assess_risk
from app.services.scam_rules import analyze_scam_content
from app.utils import media

log = logging.getLogger("app.real_analysis")

_INFERENCE_LOCK = threading.Lock()
_LANGUAGE_CODE = re.compile(r"^[a-z]{2}$")  # the transcript validator accepts only a 2-letter code
NO_SPEECH_NOTE = "No speech was found in the recording, so it could not be checked for scam language."


def _stored_audio(submission: Mapping[str, Any], settings: Settings) -> Path | None:
    """The stored audio file of a submission, or None. Only files inside the upload folder are ever used."""
    url = submission.get("audio_url")
    if not isinstance(url, str) or not url.strip():
        return None
    upload_root = (REPO_ROOT / settings.upload_dir).resolve()
    candidate = (REPO_ROOT / url).resolve()
    return candidate if upload_root in candidate.parents and candidate.is_file() else None


def _failed_scam() -> dict[str, Any]:
    return {"label": "none_detected", "matched_patterns": [], "status": "failed"}


def _transcribe(wav: Path, settings: Settings) -> tuple[dict[str, Any], str | None, list[dict[str, Any]], str | None]:
    """(transcript sub-document, text or None when it failed, segments, language). Never raises."""
    try:
        result = transcriber.get_transcriber(settings).transcribe(wav)
    except Exception as exc:  # the type only: the message could contain a path
        log.warning("transcription failed (%s)", type(exc).__name__)
        return {"text": "", "status": "failed"}, None, [], None
    text = result.text if isinstance(result.text, str) else ""
    document: dict[str, Any] = {"text": text, "status": "completed"}
    language = result.language if isinstance(result.language, str) and _LANGUAGE_CODE.match(result.language) else None
    if text.strip() and language:
        document["language"] = language  # a language is only recorded when there was speech to detect it from
    return document, text, list(result.segments or []), (language if text.strip() else None)


def _scan_for_scams(text: str | None, segments: list[dict[str, Any]], language: str | None, db) -> dict[str, Any]:
    """The scam_analysis sub-document. Never raises: any failure is a status "failed", never a clean result."""
    if text is None:
        return _failed_scam()                                            # no transcript: the check could not run
    try:
        patterns = scam_pattern_loader.load_scam_patterns(db, language=language)
        if not patterns:                                                 # nothing to check against (empty catalogue or no patterns in this language)
            return _failed_scam()
        return analyze_scam_content(text, patterns, segments=segments)
    except Exception as exc:
        log.warning("scam check failed (%s)", type(exc).__name__)
        return _failed_scam()


def _no_speech_adjusted(risk: dict[str, Any]) -> dict[str, Any]:
    """A recording with no speech is never rated Safe (see the module docstring)."""
    adjusted = dict(risk)
    if risk["level"] == "Safe":
        adjusted.update(level="Suspicious", score=30.0)
        adjusted["recommendation"] = risk["recommendation"].replace("No action needed.", "Re-record with clear speech if the content matters.")
    adjusted["explanation"] = f"{risk['explanation']} {NO_SPEECH_NOTE}" + (" It is not rated Safe." if risk["level"] == "Safe" else "")
    return adjusted


def analyze_real(submission: Mapping[str, Any], db, settings: Settings) -> dict[str, Any]:
    """The real analysis of one stored submission (see the module docstring). Raises AnalysisFailed if nothing can be saved."""
    audio_id = submission.get("_id")
    if audio_id is None:
        raise AnalysisFailed("The submission has no id.")
    audio = _stored_audio(submission, settings)
    if audio is None:
        raise AnalysisFailed("The stored audio file for this submission could not be found, so no part of the analysis could run.")

    with _INFERENCE_LOCK:
        try:
            with media.temporary_wav16k_mono(audio, settings=settings) as wav:   # the temporary folder is deleted on exit, also on errors
                transcript, text, segments, language = _transcribe(wav, settings)
                voice = voice_detector.detect_voice(wav, settings)               # independent of the transcript: runs whatever happened above
        except media.MediaError as exc:
            log.warning("audio conversion failed (%s)", type(exc).__name__)
            raise AnalysisFailed("The audio could not be converted for analysis (is FFmpeg installed?), so no part of the analysis could run.") from None

    scam = _scan_for_scams(text, segments, language, db)
    try:
        risk = assess_risk(voice, scam)
    except RiskAssessmentError:
        raise AnalysisFailed("Neither the voice check nor the scam check could be completed for this recording.") from None
    if transcript["status"] == "completed" and not (text or "").strip():
        risk = _no_speech_adjusted(risk)

    return {
        "audio_id": audio_id,
        "voice_analysis": voice,
        "transcript": transcript,
        "scam_analysis": scam,
        "risk_assessment": risk,
        "created_at": datetime.now(timezone.utc),
    }
