"""Vox Sentinel API - entry point (Phase 6, steps 6.1 to 6.4).

Run from the repository root:
    .venv\\Scripts\\python.exe -m uvicorn app.main:app --reload

Endpoints so far: /health, the read-only GET endpoints for users, submissions,
analyses and scam patterns, and the audio upload (POST /submissions).
Analysis creation and reports come in later steps.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import analyses, scam_patterns, submissions, users
from app.config import get_settings
from app.utils import db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    db.close_client()


app = FastAPI(
    title="Vox Sentinel API",
    version="0.1.0",
    description="Backend for the Vox Sentinel MongoDB project (Phase 6).",
    lifespan=lifespan,
)


@app.middleware("http")
async def reject_oversized_uploads(request: Request, call_next):
    """Refuse an obviously too-large upload from its Content-Length header, before the body is buffered.

    The upload service still counts the real bytes, so a client that sends no Content-Length is caught too.
    """
    if request.method == "POST" and request.url.path == "/submissions":
        declared = request.headers.get("content-length", "")
        allowed = get_settings().max_upload_bytes + 1024 * 1024  # room for the multipart envelope
        if declared.isdigit() and int(declared) > allowed:
            detail = {"error": "file_too_large", "message": f"The file is larger than the {get_settings().max_upload_mb} MB limit."}
            return JSONResponse(status_code=413, content={"detail": detail})
    return await call_next(request)


# Step 6.3: read-only GET endpoints. Step 6.4: the upload endpoint (POST /submissions) is the only one that writes.
app.include_router(users.router)
app.include_router(submissions.router)
app.include_router(analyses.router)
app.include_router(scam_patterns.router)


@app.get("/health", tags=["system"])
def health() -> JSONResponse:
    """Confirms that the API can reach MongoDB and see the VoxSentinel database.

    200 when the server is reachable and all four collections exist;
    503 when the server is unreachable or the database is not fully set up.
    """
    result = db.check_connection()
    return JSONResponse(content=result, status_code=200 if result["status"] == "ok" else 503)
