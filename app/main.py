"""Vox Sentinel API - entry point (Phase 6, steps 6.1 to 6.4).

Run from the repository root:
    .venv\\Scripts\\python.exe -m uvicorn app.main:app --reload

Endpoints so far: /health, the read-only GET endpoints for users, submissions,
analyses and scam patterns, the audio upload (POST /submissions), the simulated
analysis (POST /submissions/{audio_id}/analyses), and the web pages at "/".
Reports come in a later step.
"""

from __future__ import annotations

import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import analyses, scam_patterns, submissions, ui, users
from app.config import get_settings
from app.services import model_preload
from app.utils import db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Step 7.8: with ANALYSIS_MODE=real and PRELOAD_MODELS=true the models load in a background thread, so the server
    # is up (and /health answers) immediately. In simulated mode, or without PRELOAD_MODELS, nothing is loaded.
    model_preload.start_preload(get_settings())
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
app.include_router(ui.router)  # the queries behind the web screens (reads, plus user and scam pattern changes)


# Step 6.6: the web pages (plain HTML, CSS and JavaScript in app/static/, no external resources).
# "/" serves the page; "/static" serves its files. Nothing is mounted as a catch-all at "/", so unknown paths
# still get the same JSON "Not Found" answer as before.
STATIC_DIR = Path(__file__).resolve().parent / "static"
PAGE_HEADERS = {
    # Scripts and data come only from this server. The one outside source is Google Fonts (the design's typefaces);
    # without internet the page still works, with the system font.
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; img-src 'self' data:; media-src blob:; connect-src 'self'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
# Windows can map .js to text/plain in its registry, and the page sends "nosniff", so a browser would refuse to run the
# script. Register the two types explicitly before the files are mounted, so the answer never depends on the registry.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", headers=PAGE_HEADERS)


@app.get("/health", tags=["system"])
def health() -> JSONResponse:
    """Confirms that the API can reach MongoDB and see the VoxSentinel database.

    200 when the server is reachable and all four collections exist;
    503 when the server is unreachable or the database is not fully set up.

    Also reports `analysis_mode` ("simulated" or "real") and `models_ready` (true when no models are needed, or when Whisper and
    the voice detector are loaded; false while they are loading or not loaded yet). Neither reveals paths or model details.
    """
    settings = get_settings()
    result = db.check_connection()
    result["analysis_mode"] = settings.analysis_mode
    result["models_ready"] = model_preload.models_ready(settings)
    return JSONResponse(content=result, status_code=200 if result["status"] == "ok" else 503)
