"""Loads the scam pattern catalogue from MongoDB for the rule engine (Phase 7, step 7.4).

Deliberately separate from app/services/scam_rules.py: the rule engine is pure Python and takes a plain list, so its
unit tests never need a database. This loader only READS the `scam_patterns` collection (one find(), no writes).
"""

from __future__ import annotations

import logging
from typing import Any

from app.services.scam_rules import SEVERITIES

log = logging.getLogger("app.scam_patterns")

# The fields the engine uses. `language` is kept so the engine can filter by transcript language.
PROJECTION = {"name": 1, "category": 1, "keywords": 1, "severity": 1, "language": 1}


def load_scam_patterns(db, language: str | None = None) -> list[dict[str, Any]]:
    """Return the catalogue as a list of dicts (each with its `_id`), sorted by name. Read-only.

    Documents that cannot be used (missing category, unknown severity, no usable keywords) are skipped and logged, so one
    bad document never stops an analysis. `language` optionally keeps only patterns written in that ISO 639-1 language.
    """
    query: dict[str, Any] = {} if language is None else {"language": language}
    patterns = []
    for doc in db.scam_patterns.find(query, PROJECTION).sort([("name", 1)]):
        keywords = doc.get("keywords")
        usable = (isinstance(doc.get("category"), str) and doc["category"].strip() and doc.get("severity") in SEVERITIES
                  and isinstance(keywords, list) and any(isinstance(k, str) and k.strip() for k in keywords))
        if not usable:
            log.warning("skipping an unusable scam pattern: %s", doc.get("_id"))
            continue
        patterns.append(doc)
    return patterns
