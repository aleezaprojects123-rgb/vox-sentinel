"""Audio submissions (read-only)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.services.submission_service import UploadError, create_submission
from app.utils.db import get_database
from app.utils.ids import parse_object_id
from app.utils.serialize import to_jsonable

router = APIRouter(tags=["submissions"])


@router.post("/submissions", status_code=201)
def upload_submission(
    user_id: str = Form(..., description="The user who submits the recording (24-character id)"),
    file: UploadFile = File(..., description="wav, mp3, m4a, ogg, opus or flac, at most MAX_UPLOAD_MB"),
    source_app: Literal["web_app", "phone_call", "whatsapp", "voicemail", "telegram", "email", "other"] = Form("web_app"),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    """Upload one audio file. Creates only the audio_submissions document (no analysis).

    201: stored; the body is the stored document and `Location` points to it.
    404 unknown user, 422 malformed user_id, 415 unsupported type, 400 empty file,
    413 too large, 422 unreadable/corrupt audio or metadata that cannot be read reliably,
    409 the exact same file was uploaded before (body names the existing submission).
    """
    # New in step 6.4: a write endpoint, so no db/queries script mirrors it. The document it stores follows
    # docs/database-design.md section 4.2 and the audio_submissions validator in db/schemas/validators.js;
    # the user check is the same lookup as db/queries/02_filtering.js F1 (users.findOne).
    db = get_database()
    oid = parse_object_id(user_id, "user_id")
    if db.users.find_one({"_id": oid}, {"_id": 1}) is None:
        raise HTTPException(status_code=404, detail="User not found")
    try:
        document = create_submission(db=db, settings=settings, user_id=oid, original_name=file.filename, stream=file.file, source_app=source_app)
    except UploadError as exc:
        detail = {"error": exc.code, "message": exc.message, **exc.extra}
        return JSONResponse(status_code=exc.status_code, content={"detail": detail})
    return JSONResponse(
        status_code=201,
        content=to_jsonable(document),
        headers={"Location": f"/submissions/{document['_id']}"},
    )


@router.get("/users/{user_id}/submissions")
def list_user_submissions(user_id: str) -> dict[str, Any]:
    """One user's submission history, oldest first."""
    # Mirrors db/queries/02_filtering.js F1: first find the user, then
    #   audio_submissions.find({ user_id }, { file_name: 1, source_app: 1, created_at: 1 }).sort({ created_at: 1 })
    # (_id is added to the sort only as a tie-breaker, the way 03_projection_sort_limit.js G1/G2 does.)
    db = get_database()
    oid = parse_object_id(user_id, "user_id")
    if db.users.find_one({"_id": oid}, {"_id": 1}) is None:
        raise HTTPException(status_code=404, detail="User not found")
    projection = {"file_name": 1, "source_app": 1, "created_at": 1}
    docs = list(db.audio_submissions.find({"user_id": oid}, projection).sort([("created_at", 1), ("_id", 1)]))
    return {"user_id": user_id, "count": len(docs), "items": to_jsonable(docs)}


@router.get("/submissions/{audio_id}")
def get_submission(audio_id: str) -> dict[str, Any]:
    """One submission by id (all stored fields; the audio file itself is never in MongoDB)."""
    # Mirrors db/queries/01_crud.js R1 (findOne) applied to audio_submissions with an { _id } filter;
    # the fields shown come from the 03_projection_sort_limit.js P5 / 04_nested_queries.js N17-N19 views,
    # but with no projection so the whole stored submission is returned.
    doc = get_database().audio_submissions.find_one({"_id": parse_object_id(audio_id, "audio_id")})
    if doc is None:
        raise HTTPException(status_code=404, detail="Submission not found")
    return to_jsonable(doc)
