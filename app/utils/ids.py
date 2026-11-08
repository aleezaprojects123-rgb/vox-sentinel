"""Safe conversion of id strings from a URL into ObjectId."""

from __future__ import annotations

import re

from bson import ObjectId
from fastapi import HTTPException

_HEX24 = re.compile(r"^[0-9a-fA-F]{24}$")


def parse_object_id(value: str, label: str = "id") -> ObjectId:
    """Return the ObjectId for a 24-character hex string, or raise HTTP 422."""
    if not _HEX24.match(value):
        raise HTTPException(status_code=422, detail=f"{label} must be a 24-character hex string")
    return ObjectId(value)
