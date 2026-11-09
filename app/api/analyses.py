"""Analyses (read-only)."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pymongo.errors import PyMongoError

from app.config import Settings, get_settings
from app.services import real_analysis
from app.services.analysis_service import AnalysisFailed, analyze_audio
from app.utils.db import get_database
from app.utils.ids import parse_object_id
from app.utils.serialize import as_mongo_datetime, to_jsonable

router = APIRouter(tags=["analyses"])
log = logging.getLogger("app.analysis")

# Allowed values come from VOX_ENUMS in db/schemas/validators.js (all provisional there).
RiskLevel = Literal["Safe", "Suspicious", "High Risk"]
VoiceLabel = Literal["likely_genuine", "likely_synthetic", "uncertain"]
ScamLabel = Literal["none_detected", "possible_scam", "likely_scam"]
# Demo scenarios of the simulated analysis (see app/services/analysis_service.py).
Scenario = Literal["genuine_harmless", "genuine_scam", "synthetic_harmless", "synthetic_scam", "uncertain"]

# The summary view used throughout db/queries/02_filtering.js ("riskView").
RISK_VIEW = {
    "audio_id": 1,
    "voice_analysis.label": 1,
    "scam_analysis.label": 1,
    "risk_assessment.level": 1,
    "risk_assessment.score": 1,
    "created_at": 1,
}


@router.get("/submissions/{audio_id}/analyses")
def list_submission_analyses(audio_id: str) -> dict[str, Any]:
    """The analysis (or analyses) of one submission, oldest first.

    A submission can have more than one analysis (re-analysis) or none yet, so this is a list.
    """
    # Mirrors db/queries/01_crud.js R2 ("find analysis by audio_id") and 02_filtering.js F2 (analyses reached
    # through the audio_id reference, sorted { created_at: 1 }); 07_explain_comparison.js EX-A runs the same
    # { audio_id } filter. R2 projects only the three statuses; here the whole analysis is returned because
    # returning the result is the purpose of this endpoint. Filter and sort are unchanged.
    db = get_database()
    oid = parse_object_id(audio_id, "audio_id")
    if db.audio_submissions.find_one({"_id": oid}, {"_id": 1}) is None:
        raise HTTPException(status_code=404, detail="Submission not found")
    docs = list(db.analyses.find({"audio_id": oid}).sort([("created_at", 1), ("_id", 1)]))
    return {"audio_id": audio_id, "count": len(docs), "items": to_jsonable(docs)}


def _insert_analysis(db, document: dict[str, Any]):
    return db.analyses.insert_one(document).inserted_id


@router.post("/submissions/{audio_id}/analyses", status_code=201)
def create_simulated_analysis(
    audio_id: str,
    scenario: Scenario | None = Query(
        None,
        description="DEMO ONLY (simulated mode): force one of the five simulated outcomes. Without it, the outcome is chosen from "
                    "the file hash. Rejected with 400 when ANALYSIS_MODE=real.",
    ),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    """Analyse a submission and store the result as a new `analyses` document. What "analyse" means depends on ANALYSIS_MODE.

    simulated (the default): no audio is read; the result is a labelled placeholder (the risk explanation starts with
    "[SIMULATED]"), the same file always gives the same result, and ?scenario= is available for demos.
    real: the audio is converted with FFmpeg, transcribed with Whisper, judged by the voice detector, checked with the scam
    rules and combined by the risk engine. It takes roughly 15 to 20 seconds on a laptop, and ?scenario= is refused (400).

    Calling it again adds another analysis (re-analysis); earlier analyses are never overwritten.

    201 stored (body is the stored document); 400 ?scenario= in real mode; 404 unknown submission; 422 malformed id or unknown
    scenario; 500 if the analysis or the insert fails (in real mode also when neither the voice check nor the scam check could be
    completed), in which case nothing is saved.
    """
    # New in step 6.5: a write endpoint, so no db/queries script mirrors it. The submission lookup is the same
    # findOne on audio_submissions as db/queries/01_crud.js R1; the stored document follows docs/database-design.md
    # section 4.3, the analyses validator in db/schemas/validators.js and the seed analyses in db/seed/01_seed.js.
    # Re-analysis: docs/database-design.md section 5 ("a recording can be re-analysed ... without overwriting
    # the earlier result"), as in the seed data where one submission has two analyses.
    db = get_database()
    oid = parse_object_id(audio_id, "audio_id")
    real = settings.analysis_mode == "real"
    if real and scenario is not None:
        return JSONResponse(status_code=400, content={"detail": {
            "error": "scenario_not_allowed",
            "message": "The scenario option only exists in simulated mode. The server is running real analyses, so it cannot be used. Nothing was saved."}})
    submission = db.audio_submissions.find_one({"_id": oid})
    if submission is None:
        raise HTTPException(status_code=404, detail="Submission not found")

    try:
        if real:  # step 7.6: Whisper + voice detector + scam rules + risk engine (see app/services/real_analysis.py)
            document = real_analysis.analyze_real(submission, db, settings)
        else:     # unchanged: the simulation
            document = analyze_audio(submission, scenario=scenario)
    except AnalysisFailed as exc:
        return JSONResponse(status_code=500, content={"detail": {"error": "analysis_failed", "message": f"{exc} Nothing was saved."}})
    except Exception:  # any unexpected failure: nothing is saved
        log.exception("simulated analysis failed")
        return JSONResponse(status_code=500, content={"detail": {"error": "analysis_failed", "message": "The analysis failed. Nothing was saved."}})

    try:
        document["_id"] = _insert_analysis(db, document)
    except PyMongoError:
        log.exception("analysis insert failed")
        return JSONResponse(status_code=500, content={"detail": {"error": "database_error", "message": "The analysis could not be saved."}})
    return JSONResponse(status_code=201, content=to_jsonable(document), headers={"Location": f"/submissions/{audio_id}/analyses"})


@router.get("/analyses")
def search_analyses(
    risk_level: RiskLevel | None = Query(None, description="risk_assessment.level"),
    voice_label: VoiceLabel | None = Query(None, description="voice_analysis.label"),
    scam_label: ScamLabel | None = Query(None, description="scam_analysis.label"),
    scam_category: str | None = Query(None, description="any matched pattern with this category"),
    date_from: datetime | None = Query(None, description="created_at >= this (UTC if no zone is given)"),
    date_to: datetime | None = Query(None, description="created_at < this (UTC if no zone is given)"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    """Search analyses. All given filters are combined with AND. Oldest first, paged with skip/limit."""
    # Each filter is the one Aleeza's scripts use, combined the way F8 and F13 combine them:
    #   risk_level     {"risk_assessment.level": v}                   02_filtering.js F14, F15
    #   voice_label    {"voice_analysis.label": v}                    04_nested_queries.js N1, N4
    #   scam_label     {"scam_analysis.label": v}                     04_nested_queries.js N7, N8
    #   scam_category  {"scam_analysis.matched_patterns.category": v} 05_array_queries.js A1
    #   date_from      created_at {$gte: ...}                         02_filtering.js F7, F8
    #   date_to        created_at {$lt: ...} (half-open, with $gte)    02_filtering.js F6
    # Projection: the RISK_VIEW summary of 02_filtering.js. Sort { created_at: 1, _id: 1 } and skip/limit:
    # 03_projection_sort_limit.js G1/G2. "total" is countDocuments of the same filter, as in K1.
    query: dict[str, Any] = {}
    if risk_level is not None:
        query["risk_assessment.level"] = risk_level
    if voice_label is not None:
        query["voice_analysis.label"] = voice_label
    if scam_label is not None:
        query["scam_analysis.label"] = scam_label
    if scam_category is not None:
        query["scam_analysis.matched_patterns.category"] = scam_category
    date_filter: dict[str, datetime] = {}
    if date_from is not None:
        date_filter["$gte"] = as_mongo_datetime(date_from)
    if date_to is not None:
        date_filter["$lt"] = as_mongo_datetime(date_to)
    if date_filter:
        query["created_at"] = date_filter

    coll = get_database().analyses
    total = coll.count_documents(query)
    docs = list(coll.find(query, RISK_VIEW).sort([("created_at", 1), ("_id", 1)]).skip(skip).limit(limit))
    return {"total": total, "count": len(docs), "skip": skip, "limit": limit, "items": to_jsonable(docs)}
