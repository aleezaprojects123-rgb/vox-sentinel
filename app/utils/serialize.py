"""Turn MongoDB documents into plain JSON values.

ObjectId -> 24-character hex string.
datetime -> ISO 8601 text in UTC with milliseconds and a trailing "Z",
            e.g. "2026-09-21T20:26:00.000Z" (the same text mongosh prints).
PyMongo returns naive datetimes that are already UTC, so a naive value is treated as UTC.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from bson import ObjectId


def iso_text(value: datetime) -> str:
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"


def to_jsonable(value: Any) -> Any:
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return iso_text(value)
    if isinstance(value, dict):
        return {key: to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    return value


def as_mongo_datetime(value: datetime) -> datetime:
    """A query-parameter datetime as the naive-UTC value PyMongo stores and compares.

    A value without a time zone is taken as UTC (the same as ISODate("...Z") in the scripts).
    """
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value
