"""Users (read-only)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.utils.db import get_database
from app.utils.ids import parse_object_id
from app.utils.serialize import to_jsonable

router = APIRouter(prefix="/users", tags=["users"])


@router.get("")
def list_users(email: str | None = Query(None, description="Exact e-mail address (stored lower-case)")) -> dict[str, Any]:
    """List users, oldest first. Optional exact-match filter on e-mail."""
    # Mirrors db/queries/02_filtering.js F1 (first step: users.findOne({ email })) and
    # db/queries/01_crud.js R1 (findOne user by email). The e-mail filter is that exact { email } filter.
    # No db/queries script lists ALL users; with no filter this is an unfiltered find with the
    # { created_at: 1 } sort the other scripts use (F1, F6). Whole documents: users have only 3 fields.
    query: dict[str, Any] = {} if email is None else {"email": email}
    docs = list(get_database().users.find(query).sort([("created_at", 1), ("_id", 1)]))
    return {"count": len(docs), "items": to_jsonable(docs)}


@router.get("/{user_id}")
def get_user(user_id: str) -> dict[str, Any]:
    """One user by id."""
    # Mirrors db/queries/01_crud.js R1 (findOne on users) and 02_filtering.js F1 (users.findOne).
    # Those scripts find the user by e-mail; this is the same findOne with the { _id } filter.
    doc = get_database().users.find_one({"_id": parse_object_id(user_id, "user_id")})
    if doc is None:
        raise HTTPException(status_code=404, detail="User not found")
    return to_jsonable(doc)
