"""MongoDB connection (PyMongo).

One shared MongoClient is created on first use and reused. PyMongo connects lazily,
so creating the client never fails; problems show up on the first real operation.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from app.config import APPROVED_COLLECTIONS, get_settings


@lru_cache(maxsize=1)
def get_client() -> MongoClient:
    settings = get_settings()
    return MongoClient(
        settings.mongodb_uri,
        serverSelectionTimeoutMS=settings.mongodb_timeout_ms,
    )


def get_database() -> Database:
    return get_client()[get_settings().mongodb_db_name]


def close_client() -> None:
    """Close the shared client (called when the API shuts down)."""
    if get_client.cache_info().currsize:
        get_client().close()
        get_client.cache_clear()


def check_connection() -> dict[str, Any]:
    """Ping the server and report on the VoxSentinel database.

    Read-only: only a ping, a collection listing and document counts. Never writes,
    and the connection string (which could contain credentials) is never returned.

    status:
      "ok"          server reachable and all four approved collections exist
      "degraded"    server reachable but the database or some collections are missing
                    (run the scripts in db/seed/ and db/schemas/)
      "unavailable" the server could not be reached
    """
    settings = get_settings()
    result: dict[str, Any] = {"status": "unavailable", "database": settings.mongodb_db_name}
    try:
        client = get_client()
        client.admin.command("ping")
        result["server_version"] = client.server_info().get("version")

        db = client[settings.mongodb_db_name]
        present = set(db.list_collection_names())
        missing = [c for c in APPROVED_COLLECTIONS if c not in present]
        extra = sorted(present - set(APPROVED_COLLECTIONS))

        result["collections"] = {c: db[c].estimated_document_count() for c in APPROVED_COLLECTIONS if c in present}
        result["missing_collections"] = missing
        if extra:
            result["unexpected_collections"] = extra
        result["status"] = "ok" if not missing else "degraded"
    except PyMongoError as exc:
        # Class name only: the message may include host details.
        result["error"] = type(exc).__name__
    return result
