"""Endpoints behind the seven screens of the web app (everything under /ui).

Each screen action runs a MongoDB query here: find / aggregate to read, insert / update / delete to change users and
scam patterns. No schema, index or collection is changed. The answers use the field names the screens expect.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError, WriteError

from app.utils.db import get_database
from app.utils.ids import parse_object_id

router = APIRouter(prefix="/ui", tags=["web app"])

RISK = Literal["", "Safe", "Suspicious", "High Risk"]
VOICE_LABELS = {"likely_genuine": "Likely genuine", "uncertain": "Uncertain", "likely_synthetic": "Likely synthetic"}
SCAM_LABELS = {"none_detected": "None detected", "possible_scam": "Possible scam", "likely_scam": "Likely scam"}
SOURCE_LABELS = {"whatsapp": "WhatsApp", "web_app": "Web App", "email": "Email Attachment"}
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")  # the same rule as the users validator


def source_label(value: str | None) -> str:
    if not value:
        return "Other"
    return SOURCE_LABELS.get(value, value.replace("_", " ").title())


def day(value: datetime | None) -> str:
    """The calendar day of a stored (UTC) time, as seen on this computer's clock."""
    return value.replace(tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d") if value else ""


def day_start(value: date) -> datetime:
    """Local midnight at the start of a day, as the naive UTC time MongoDB compares."""
    return datetime.combine(value, time.min).astimezone(timezone.utc).replace(tzinfo=None)


def contains(text: str) -> dict[str, str]:
    """A case-insensitive "contains" filter. The text is escaped, so it is never read as a regular expression."""
    return {"$regex": re.escape(text), "$options": "i"}


# ------------------------------------------------------------ analyses joined with submission, user and patterns ----
JOIN_SUBMISSION = [
    {"$lookup": {"from": "audio_submissions", "localField": "audio_id", "foreignField": "_id", "as": "sub"}},
    {"$unwind": "$sub"},
]
JOIN_USER_AND_PATTERNS = [
    {"$lookup": {"from": "users", "localField": "sub.user_id", "foreignField": "_id", "as": "user"}},
    {"$unwind": {"path": "$user", "preserveNullAndEmptyArrays": True}},
    {"$lookup": {"from": "scam_patterns", "localField": "scam_analysis.matched_patterns.pattern_id",
                 "foreignField": "_id", "as": "patterns"}},
]
SORTS = {
    "newest": {"created_at": -1, "_id": -1},
    "oldest": {"created_at": 1, "_id": 1},
    "risk_desc": {"risk_assessment.score": -1, "created_at": -1},
    "risk_asc": {"risk_assessment.score": 1, "created_at": -1},
    "name_asc": {"sub.file_name": 1, "_id": 1},
}


def to_record(doc: dict[str, Any]) -> dict[str, Any]:
    sub, user = doc["sub"], doc.get("user") or {}
    voice, scam = doc["voice_analysis"], doc["scam_analysis"]
    transcript, risk = doc["transcript"], doc["risk_assessment"]
    names = {p["_id"]: p["name"] for p in doc.get("patterns", [])}
    voice_ok = voice.get("status") == "completed"
    return {
        "id": str(doc["_id"]),
        "userId": str(sub["user_id"]),
        "userName": user.get("name", "Unknown"),
        "fileName": sub["file_name"],
        "durationSec": sub.get("duration", 0),
        "uploadedAt": day(doc.get("created_at")),
        "sourceApp": source_label(sub.get("source_app")),
        "language": transcript.get("language", ""),
        "voiceLabel": VOICE_LABELS[voice["label"]] if voice_ok else "Not available",
        "voiceScore": voice.get("confidence") if voice_ok else None,
        "scamLabel": SCAM_LABELS[scam["label"]] if scam.get("status") == "completed" else "Not available",
        "riskLevel": risk["level"],
        "riskScore": round(risk["score"]),
        "transcript": transcript.get("text", "") if transcript.get("status") == "completed" else "Not available",
        "matchedPatterns": [
            {"name": names.get(m.get("pattern_id"), m["category"]), "category": m["category"],
             "severity": m["severity"], "matchedText": m["matched_text"]}
            for m in scam.get("matched_patterns", [])
        ],
        "explanation": risk["explanation"],
        "recommendation": risk["recommendation"],
    }


def find_records(match: dict, sub_match: dict, sort: str, skip: int, limit: int) -> tuple[list[dict], int]:
    """One aggregation: filter the analyses, join, sort, then return one page and the total number of matches."""
    pipeline: list[dict] = [{"$match": match}, *JOIN_SUBMISSION]
    if sub_match:
        pipeline.append({"$match": sub_match})
    pipeline += [
        {"$sort": SORTS[sort]},
        {"$facet": {"items": [{"$skip": skip}, {"$limit": limit}, *JOIN_USER_AND_PATTERNS],
                    "total": [{"$count": "n"}]}},
    ]
    result = next(get_database().analyses.aggregate(pipeline))
    total = result["total"][0]["n"] if result["total"] else 0
    return [to_record(d) for d in result["items"]], total


@router.get("/records")
def recent_records(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    items, total = find_records({}, {}, "newest", 0, limit)
    return {"total": total, "items": items}


@router.get("/records/{analysis_id}")
def one_record(analysis_id: str) -> dict[str, Any]:
    items, _ = find_records({"_id": parse_object_id(analysis_id, "analysis_id")}, {}, "newest", 0, 1)
    if not items:
        raise HTTPException(status_code=404, detail="Analysis not found")
    return items[0]


@router.get("/search")
def search(
    risk: RISK = "",
    voice: Literal["", "Likely genuine", "Uncertain", "Likely synthetic"] = "",
    category: str = "",
    date_from: date | None = None,
    date_to: date | None = None,
    sort: Literal["newest", "oldest", "risk_desc", "risk_asc", "name_asc"] = "newest",
    page: int = Query(1, ge=1),
    page_size: int = Query(5, ge=1, le=100),
) -> dict[str, Any]:
    match: dict[str, Any] = {}
    if risk:
        match["risk_assessment.level"] = risk
    if voice:
        match["voice_analysis.label"] = next(k for k, v in VOICE_LABELS.items() if v == voice)
        match["voice_analysis.status"] = "completed"
    if category:
        match["scam_analysis.matched_patterns.category"] = category
    created: dict[str, datetime] = {}
    if date_from:
        created["$gte"] = day_start(date_from)
    if date_to:  # the whole of the last day is included
        created["$lt"] = day_start(date_to + timedelta(days=1))
    if created:
        match["created_at"] = created
    items, total = find_records(match, {}, sort, (page - 1) * page_size, page_size)
    return {"total": total, "items": items}


@router.get("/categories")
def categories() -> dict[str, Any]:
    db = get_database()
    found = set(db.scam_patterns.distinct("category")) | set(db.analyses.distinct("scam_analysis.matched_patterns.category"))
    return {"items": sorted(c for c in found if c)}  # distinct() can report null for recordings with no matches


@router.get("/history/{user_id}")
def history(
    user_id: str,
    risk: RISK = "",
    q: str = Query("", max_length=100),
    sort: Literal["newest", "oldest", "highest-risk", "lowest-risk", "name-asc"] = "newest",
    limit: int = Query(3, ge=1, le=500),
) -> dict[str, Any]:
    owner = {"sub.user_id": parse_object_id(user_id, "user_id")}
    counted = get_database().analyses.aggregate(
        [*JOIN_SUBMISSION, {"$match": owner}, {"$group": {"_id": "$risk_assessment.level", "n": {"$sum": 1}}}])
    counts = {row["_id"]: row["n"] for row in counted}
    match = {"risk_assessment.level": risk} if risk else {}
    sub_match: dict[str, Any] = dict(owner)
    if q.strip():
        sub_match["$or"] = [{"sub.file_name": contains(q.strip())}, {"sub.source_app": contains(q.strip().replace(" ", "_"))}]
    server_sort = {"highest-risk": "risk_desc", "lowest-risk": "risk_asc", "name-asc": "name_asc"}.get(sort, sort)
    items, total = find_records(match, sub_match, server_sort, 0, limit)
    return {"counts": counts, "total": total, "items": items}


# -------------------------------------------------------------------------------------------------- dashboard ----
@router.get("/dashboard")
def dashboard() -> dict[str, Any]:
    db = get_database()

    def group_by(field: str) -> list[dict]:
        return [{"$group": {"_id": field, "n": {"$sum": 1}}}]

    facets = next(db.analyses.aggregate([{"$facet": {
        "risk": group_by("$risk_assessment.level"),
        "voice": [{"$match": {"voice_analysis.status": "completed"}}, *group_by("$voice_analysis.label")],
        "scam": group_by("$scam_analysis.label"),
        "months": [
            {"$group": {"_id": {"ym": {"$dateToString": {"format": "%Y-%m", "date": "$created_at", "timezone": datetime.now().astimezone().strftime("%z")}},
                                "level": "$risk_assessment.level"}, "n": {"$sum": 1}}},
        ],
        "categories": [
            {"$unwind": "$scam_analysis.matched_patterns"},
            # one count per recording and category, however many phrases matched
            {"$group": {"_id": {"analysis": "$_id", "category": "$scam_analysis.matched_patterns.category"}}},
            *group_by("$_id.category"),
            {"$sort": {"n": -1, "_id": 1}},
            {"$limit": 4},
        ],
        "topUsers": [
            *JOIN_SUBMISSION,
            {"$group": {"_id": "$sub.user_id", "total": {"$sum": 1},
                        "high": {"$sum": {"$cond": [{"$eq": ["$risk_assessment.level", "High Risk"]}, 1, 0]}}}},
            {"$match": {"high": {"$gt": 0}}},
            {"$sort": {"high": -1, "total": -1}},
            {"$limit": 4},
            {"$lookup": {"from": "users", "localField": "_id", "foreignField": "_id", "as": "user"}},
            {"$unwind": "$user"},
        ],
    }}]))

    sources = db.audio_submissions.aggregate(
        [{"$group": {"_id": "$source_app", "n": {"$sum": 1}}}, {"$sort": {"n": -1, "_id": 1}}, {"$limit": 4}])

    months: dict[str, dict[str, Any]] = {}
    for row in facets["months"]:
        ym, level = row["_id"]["ym"], row["_id"]["level"]
        entry = months.setdefault(ym, {"ym": ym, "safe": 0, "suspicious": 0, "high": 0, "total": 0})
        entry[{"Safe": "safe", "Suspicious": "suspicious"}.get(level, "high")] += row["n"]
        entry["total"] += row["n"]

    risk = {r["_id"]: r["n"] for r in facets["risk"]}
    voice = {VOICE_LABELS[r["_id"]]: r["n"] for r in facets["voice"]}
    scam = {r["_id"]: r["n"] for r in facets["scam"]}
    recent, _ = find_records({"risk_assessment.level": "High Risk"}, {}, "newest", 0, 4)
    return {
        "total": sum(risk.values()),
        "userCount": db.users.count_documents({}),
        "risk": risk,
        "voice": voice,
        "likelyScams": scam.get("likely_scam", 0),
        "months": [months[k] for k in sorted(months)][-6:],
        "categories": [[r["_id"], r["n"]] for r in facets["categories"]],
        "sources": [[source_label(r["_id"]), r["n"]] for r in sources],
        "topUsers": [{"id": str(r["_id"]), "name": r["user"]["name"], "total": r["total"], "high": r["high"]}
                     for r in facets["topUsers"]],
        "recentHigh": recent,
    }


# ------------------------------------------------------------------------------------------------------ users ----
@router.get("/users")
def users(
    q: str = Query("", max_length=100),
    sort: Literal["name_asc", "name_desc", "newest", "uploads_desc", "high_risk_desc"] = "name_asc",
) -> dict[str, Any]:
    db = get_database()
    pipeline: list[dict] = []
    if q.strip():
        pipeline.append({"$match": {"$or": [{"name": contains(q.strip())}, {"email": contains(q.strip())}]}})
    pipeline += [
        {"$lookup": {"from": "audio_submissions", "localField": "_id", "foreignField": "user_id", "as": "subs"}},
        {"$lookup": {"from": "analyses", "localField": "subs._id", "foreignField": "audio_id", "as": "results"}},
        {"$project": {"name": 1, "email": 1, "created_at": 1, "uploadCount": {"$size": "$subs"},
                      "highCount": {"$size": {"$filter": {
                          "input": "$results", "cond": {"$eq": ["$$this.risk_assessment.level", "High Risk"]}}}}}},
        {"$sort": {"name_asc": {"name": 1}, "name_desc": {"name": -1}, "newest": {"created_at": -1},
                   "uploads_desc": {"uploadCount": -1, "name": 1},
                   "high_risk_desc": {"highCount": -1, "uploadCount": -1}}[sort]},
    ]
    items = [{"id": str(u["_id"]), "name": u["name"], "email": u["email"], "registeredAt": day(u["created_at"]),
              "uploadCount": u["uploadCount"], "highCount": u["highCount"]} for u in db.users.aggregate(pipeline)]

    month_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    with_high = next(db.analyses.aggregate([
        {"$match": {"risk_assessment.level": "High Risk"}}, *JOIN_SUBMISSION,
        {"$group": {"_id": "$sub.user_id"}}, {"$count": "n"}]), {"n": 0})["n"]
    return {"items": items, "total": db.users.count_documents({}),
            "newThisMonth": db.users.count_documents({"created_at": {"$gte": month_start}}), "withHighRisk": with_high}


class NewUser(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: str = Field(max_length=200)


@router.post("/users", status_code=201)
def add_user(body: NewUser) -> dict[str, Any]:
    name, email = body.name.strip(), body.email.strip().lower()
    if len(name) < 2 or not EMAIL.match(email):
        raise HTTPException(status_code=422, detail={"message": "Enter a name and a valid email."})
    db = get_database()
    duplicate = HTTPException(status_code=409, detail={"error": "duplicate_email", "message": "This email already exists"})
    if db.users.find_one({"email": email}, {"_id": 1}) is not None:
        raise duplicate
    try:
        inserted = db.users.insert_one({"name": name, "email": email, "created_at": datetime.now(timezone.utc)})
    except DuplicateKeyError:
        raise duplicate from None
    return {"id": str(inserted.inserted_id), "name": name, "email": email}


# ----------------------------------------------------------------------------------------------- scam patterns ----
class Pattern(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=100)
    keywords: list[str] = Field(min_length=1, max_length=100)
    severity: Literal["low", "medium", "high"]
    language: str = Field(pattern="^[a-z]{2}$")

    def document(self) -> dict[str, Any]:
        keywords = list(dict.fromkeys(k.strip() for k in self.keywords if k.strip()))
        name, category = self.name.strip(), self.category.strip()
        if not (name and category and keywords):
            raise HTTPException(status_code=422, detail={"message": "Name, category and at least one keyword are needed."})
        return {"name": name, "category": category, "keywords": keywords,
                "severity": self.severity, "language": self.language}


@router.get("/patterns")
def patterns(
    language: str = "",
    category: str = "",
    severity: Literal["", "low", "medium", "high"] = "",
    q: str = Query("", max_length=100),
) -> dict[str, Any]:
    coll = get_database().scam_patterns
    query: dict[str, Any] = {k: v for k, v in (("language", language), ("category", category), ("severity", severity)) if v}
    if q.strip():
        query["$or"] = [{field: contains(q.strip())} for field in ("name", "category", "keywords")]
    items = [{"id": str(p["_id"]), "name": p["name"], "category": p["category"], "keywords": p["keywords"],
              "severity": p["severity"], "language": p["language"]} for p in coll.find(query).sort([("name", 1)])]
    by_severity = {r["_id"]: r["n"] for r in coll.aggregate([{"$group": {"_id": "$severity", "n": {"$sum": 1}}}])}
    return {"items": items, "total": sum(by_severity.values()), "bySeverity": by_severity,
            "languages": sorted(coll.distinct("language")), "categories": sorted(coll.distinct("category"))}


@router.post("/patterns", status_code=201)
def add_pattern(body: Pattern) -> dict[str, Any]:
    try:
        inserted = get_database().scam_patterns.insert_one(body.document())
    except WriteError:
        raise HTTPException(status_code=422, detail={"message": "The database rejected this pattern."}) from None
    return {"id": str(inserted.inserted_id)}


@router.put("/patterns/{pattern_id}")
def edit_pattern(pattern_id: str, body: Pattern) -> dict[str, Any]:
    try:
        result = get_database().scam_patterns.update_one(
            {"_id": parse_object_id(pattern_id, "pattern_id")}, {"$set": body.document()})
    except WriteError:
        raise HTTPException(status_code=422, detail={"message": "The database rejected this pattern."}) from None
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail={"message": "Pattern not found."})
    return {"id": pattern_id}


@router.delete("/patterns/{pattern_id}")
def delete_pattern(pattern_id: str) -> dict[str, Any]:
    # Earlier results keep their own copy of what matched (the snapshot in matched_patterns), so history is unchanged.
    result = get_database().scam_patterns.delete_one({"_id": parse_object_id(pattern_id, "pattern_id")})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail={"message": "Pattern not found."})
    return {"deleted": pattern_id}
