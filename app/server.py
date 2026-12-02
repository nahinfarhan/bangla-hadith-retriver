"""
server.py — FastAPI application entry point
============================================
Serves the html_claude/ static frontend and the /api/search JSON endpoint.
Search logic lives in search_service.py; this file owns routing, validation,
startup/shutdown, and static file mounting.

Run:
    uvicorn app.server:app --host 0.0.0.0 --port 7860 --workers 1
"""

import asyncio
import logging
import os
import sys
from pathlib import Path

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

# ── Path setup ────────────────────────────────────────────────────────────────
_APP_DIR = Path(__file__).parent.absolute()
_ROOT    = _APP_DIR.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("server")

# ── Static root ───────────────────────────────────────────────────────────────
STATIC_DIR = _ROOT / "html_claude"

# ── App state ─────────────────────────────────────────────────────────────────
_search_service = None   # set during startup
_ready          = False

# ── FastAPI app ───────────────────────────────────────────────────────────────
app = FastAPI(title="IslamicAsk API", docs_url=None, redoc_url=None)


# ── Health check ──────────────────────────────────────────────────────────────

@app.get("/healthz")
async def healthz():
    if not _ready:
        return JSONResponse({"status": "loading"}, status_code=503)
    return {"status": "ok"}


# ── Search API ────────────────────────────────────────────────────────────────

@app.get("/api/search")
async def api_search(
    q:     str = Query(default="",  description="Search query"),
    limit: int = Query(default=40,  ge=1, le=60, description="Max results (1–60)"),
):
    if not _ready:
        return JSONResponse({"error": "Index is loading, please retry shortly"}, status_code=503)

    q = q.strip()
    if not q:
        return JSONResponse({"error": "Query cannot be empty"}, status_code=400)
    if len(q) > 300:
        return JSONResponse({"error": "Query too long (max 300 characters)"}, status_code=400)

    try:
        results = await asyncio.get_event_loop().run_in_executor(
            None, _search_service.search, q, limit
        )
        return {"query": q, "total": len(results), "results": results}
    except Exception as exc:
        log.exception("Search error for query %r", q)
        return JSONResponse({"error": "Search failed, please try again"}, status_code=500)


# ── Feedback API ──────────────────────────────────────────────────────────────

@app.post("/api/feedback")
async def api_feedback(request: Request):
    """
    POST /api/feedback
    Body: {"hadith_id": str, "book": str, "query": str, "vote": "up"|"down"}
    """
    if not _ready:
        return JSONResponse({"error": "Service not ready"}, status_code=503)
    try:
        body = await request.json()
        hadith_id = str(body.get("hadith_id", "")).strip()
        book      = str(body.get("book", "")).strip()
        query     = str(body.get("query", "")).strip()
        vote      = str(body.get("vote", "")).strip()

        if vote not in ("up", "down"):
            return JSONResponse({"error": "vote must be 'up' or 'down'"}, status_code=400)
        if not hadith_id or not book:
            return JSONResponse({"error": "hadith_id and book are required"}, status_code=400)

        # Fire-and-forget: post to log queue; never block the response
        await asyncio.get_event_loop().run_in_executor(
            None, _search_service.log_feedback, hadith_id, book, query, vote
        )
        return {"status": "ok"}
    except Exception as exc:
        log.exception("Feedback error")
        return JSONResponse({"error": "Failed to record feedback"}, status_code=500)


# ── Startup ───────────────────────────────────────────────────────────────────

@app.on_event("startup")
async def startup():
    global _search_service, _ready
    log.info("Starting up — loading models and indexes…")
    try:
        # Import here so the import itself (which loads heavy libs) doesn't
        # block the event loop — we run it in a thread executor.
        from search_service import SearchService
        loop = asyncio.get_event_loop()
        _search_service = await loop.run_in_executor(None, SearchService)
        _ready = True
        log.info("✅ Ready — all models loaded.")
    except Exception as exc:
        log.exception("Startup failed: %s", exc)
        # App stays in loading state; /healthz returns 503


# ── Shutdown ──────────────────────────────────────────────────────────────────

@app.on_event("shutdown")
async def shutdown():
    if _search_service is not None:
        try:
            _search_service.close()
        except Exception:
            pass


# ── Static files (mounted last — API routes above take priority) ─────────────
app.mount(
    "/",
    StaticFiles(directory=str(STATIC_DIR), html=True),
    name="static",
)
