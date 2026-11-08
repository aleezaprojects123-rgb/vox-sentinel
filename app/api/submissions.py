"""Audio submissions (read-only)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.utils.db import get_database
from app.utils.ids import parse_object_id
from app.utils.serialize import to_jsonable

router = APIRouter(tags=["submissions"])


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
