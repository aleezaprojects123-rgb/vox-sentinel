"""Scam patterns (read-only)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Query

from app.utils.db import get_database
from app.utils.serialize import to_jsonable

router = APIRouter(prefix="/scam-patterns", tags=["scam patterns"])

Severity = Literal["low", "medium", "high"]  # VOX_ENUMS.severity in db/schemas/validators.js

# The pattern view used in db/queries/05_array_queries.js ("pview").
PATTERN_VIEW = {"name": 1, "category": 1, "severity": 1, "keywords": 1}


@router.get("")
def list_scam_patterns(
    language: str | None = Query(None, description="ISO 639-1 code, e.g. en"),
    category: str | None = Query(None),
    severity: Severity | None = Query(None),
) -> dict[str, Any]:
    """The scam pattern catalogue, sorted by name. Optional filters are combined with AND."""
    # Mirrors db/queries/02_filtering.js F12a (scam_patterns.find({ language }, ...).sort({ name: 1 })) and
    # 05_array_queries.js A18 (find({ category, severity }, pview)). Projection: pview from 05_array_queries.js.
    # Filters are only added when given; with none, the filter is {} (the whole catalogue).
    query: dict[str, Any] = {}
    if language is not None:
        query["language"] = language
    if category is not None:
        query["category"] = category
    if severity is not None:
        query["severity"] = severity
    docs = list(get_database().scam_patterns.find(query, PATTERN_VIEW).sort([("name", 1)]))
    return {"count": len(docs), "items": to_jsonable(docs)}
