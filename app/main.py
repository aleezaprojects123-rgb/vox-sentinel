"""Vox Sentinel API - entry point (Phase 6, steps 6.1 and 6.2).

Run from the repository root:
    .venv\\Scripts\\python.exe -m uvicorn app.main:app --reload

Only the health endpoint exists so far. Other endpoints are added in later steps.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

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


@app.get("/health", tags=["system"])
def health() -> JSONResponse:
    """Confirms that the API can reach MongoDB and see the VoxSentinel database.

    200 when the server is reachable and all four collections exist;
    503 when the server is unreachable or the database is not fully set up.
    """
    result = db.check_connection()
    return JSONResponse(content=result, status_code=200 if result["status"] == "ok" else 503)
