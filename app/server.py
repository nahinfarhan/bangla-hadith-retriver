"""
server.py — FastAPI application entry point
============================================
Serves the html_claude/ static frontend and the /api/search JSON endpoint.
Search logic lives in search_service.py; this file owns routing, validation,
startup/shutdown, and static file mounting.

Two search pipelines run in parallel on every /api/search request:

  Pipeline A (hadith)   — search_service.SearchService.search_with_quran()
                          (local ChromaDB + BM25 for both Hadith & local Quran)

  Pipeline B (MCP)      — quran_mcp_client.search_quran_mcp()
                          (remote quran.ai MCP server via Streamable HTTP)

Both run concurrently via asyncio.gather(); Pipeline B failure/timeout never
delays or breaks Pipeline A results.

Response shape (all keys present; new keys are additive and backward-compatible):
    {
        "query":             str,
        "total":             int,                # hadith result count (unchanged)
        "results":           [...],              # hadith results (unchanged)
        "quran_results":     [...],              # local Quran results (unchanged)
        "quran_mcp_results": {                   # NEW: full MCP result dict
            "status":        "ok"|"error",
            "total_found":   int,
            "results":       [...],
            "pagination":    ...,
            "warnings":      [...],
            "raw_mcp_payload": {...},
        },
        "aggregated_results": [...],             # NEW: interleaved, tagged by source
        "_debug": {                              # NEW: timing & pipeline metadata
            "hadith_ms":        float,
            "quran_local_ms":   float,
            "quran_mcp_ms":     float,
            "total_ms":         float,
            "quran_mcp_status": "ok"|"error"|"skipped",
        }
    }

Run:
    uvicorn app.server:app --host 0.0.0.0 --port 7860 --workers 1
"""

import asyncio
import logging
import os
import sys
import time
from pathlib import Path

from contextlib import asynccontextmanager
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

# ── MCP timeout (seconds) ─────────────────────────────────────────────────────
# Page 1 only: httpx connect=8s, read=20s.  No asyncio.wait_for wrapper needed.
_MCP_TIMEOUT = 30.0   # kept as a safety net only


# ── Lifespan (replaces deprecated on_event) ───────────────────────────────────

@asynccontextmanager
async def lifespan(app_: FastAPI):
    # Startup
    global _search_service, _ready
    log.info("Starting up — loading models and indexes…")
    try:
        from search_service import SearchService
        loop = asyncio.get_event_loop()
        _search_service = await loop.run_in_executor(None, SearchService)
        _ready = True
        log.info("✅ Ready — all models loaded.")
    except Exception as exc:
        log.exception("Startup failed: %s", exc)
    yield
    # Shutdown
    if _search_service is not None:
        try:
            _search_service.close()
        except Exception:
            pass


# ── FastAPI app ───────────────────────────────────────────────────────────────
app = FastAPI(title="IslamicAsk API", docs_url="/docs", redoc_url=None, lifespan=lifespan)


# ── Health check ──────────────────────────────────────────────────────────────

@app.get("/healthz")
async def healthz():
    if not _ready:
        return JSONResponse({"status": "loading"}, status_code=503)
    return {"status": "ok"}


# ── Result aggregator ─────────────────────────────────────────────────────────

def aggregate_results(hadiths: list, quran_mcp: dict) -> list:
    """
    Interleave hadith results (Pipeline A) with quran.ai MCP results (Pipeline B).

    Strategy:
      - Every item is tagged with "source": "hadith" or "source": "quran_mcp".
      - Items are interleaved in rank order: quran_mcp rank-1, hadith rank-1,
        quran_mcp rank-2, hadith rank-2, … until one list is exhausted, then
        the remaining items from the longer list are appended in order.
      - Each item also carries "pipeline_rank" (its rank within its own pipeline).

    Returns a list of dicts safe to serialize as JSON.
    """
    mcp_items = []
    if quran_mcp.get("status") == "ok":
        for r in quran_mcp.get("results", []):
            mcp_items.append({
                **r,
                "source":        "quran_mcp",
                "pipeline_rank": r.get("rank", 0),
            })

    hadith_items = []
    for i, h in enumerate(hadiths, start=1):
        hadith_items.append({
            **h,
            "source":        "hadith",
            "pipeline_rank": i,
        })

    # Interleave
    aggregated = []
    max_len = max(len(mcp_items), len(hadith_items))
    for i in range(max_len):
        if i < len(mcp_items):
            aggregated.append(mcp_items[i])
        if i < len(hadith_items):
            aggregated.append(hadith_items[i])

    return aggregated


# ── Search API ────────────────────────────────────────────────────────────────

@app.get("/api/search")
async def api_search(
    q:     str = Query(default="",  description="Search query"),
    limit: int = Query(default=200, ge=1, le=1000, description="Max results"),
):
    if not _ready:
        return JSONResponse({"error": "Index is loading, please retry shortly"}, status_code=503)

    q = q.strip()
    if not q:
        return JSONResponse({"error": "Query cannot be empty"}, status_code=400)
    if len(q) > 300:
        return JSONResponse({"error": "Query too long (max 300 characters)"}, status_code=400)

    t_total = time.perf_counter()

    try:
        from quran_mcp_client import search_quran_mcp_page1

        loop = asyncio.get_event_loop()

        # ── Pipeline A: hadith + local Quran ─────────────────────────────────
        t_a = time.perf_counter()
        hadith_task = loop.run_in_executor(
            None, _search_service.search_with_quran, q, limit
        )

        # ── Pipeline B: quran.ai MCP — page 1 only, no extra timeout wrapper ─
        # httpx connection timeout (8s) handles dead-server failure.
        t_b = time.perf_counter()
        mcp_task = asyncio.ensure_future(search_quran_mcp_page1(q))

        # Run both concurrently
        pipeline_a_result, pipeline_b_result = await asyncio.gather(
            hadith_task, mcp_task, return_exceptions=True
        )

        t_end = time.perf_counter()

        # ── Unpack Pipeline A ─────────────────────────────────────────────────
        if isinstance(pipeline_a_result, Exception):
            log.exception("Pipeline A failed: %s", pipeline_a_result)
            results       = []
            quran_local   = []
            hadith_ms     = round((t_end - t_a) * 1000, 1)
        else:
            results     = pipeline_a_result.get("results", [])
            quran_local = pipeline_a_result.get("quran_results", [])
            hadith_ms   = round((t_end - t_a) * 1000, 1)

        # ── Unpack Pipeline B ─────────────────────────────────────────────────
        mcp_ms = round((t_end - t_b) * 1000, 1)
        if isinstance(pipeline_b_result, Exception):
            reason = str(pipeline_b_result)
            log.warning("Pipeline B (MCP) failed: %s", reason)
            quran_mcp_data   = {
                "query":           q,
                "status":          "error",
                "error":           reason,
                "total_found":     0,
                "results":         [],
                "pagination":      None,
                "warnings":        [],
                "raw_mcp_payload": {},
            }
            mcp_status = "error"
        else:
            quran_mcp_data = pipeline_b_result
            mcp_status     = pipeline_b_result.get("status", "error")
            if mcp_status != "ok":
                log.warning("Pipeline B returned error: %s", pipeline_b_result.get("error"))

        total_ms = round((t_end - t_total) * 1000, 1)

        log.info(
            "Search %r — hadith_ms=%.0f  mcp_ms=%.0f  total_ms=%.0f  "
            "hadith=%d  mcp=%d  mcp_status=%s",
            q,
            hadith_ms,
            mcp_ms,
            total_ms,
            len(results),
            len(quran_mcp_data.get("results", [])),
            mcp_status,
        )

        # ── Aggregate ─────────────────────────────────────────────────────────
        aggregated = aggregate_results(results, quran_mcp_data)

        return {
            "query":              q,
            "total":              len(results),
            "results":            results,
            "quran_results":      quran_local,       # local ChromaDB Quran results
            "quran_mcp_results":  quran_mcp_data,    # remote quran.ai MCP results
            "aggregated_results": aggregated,
            "_debug": {
                "hadith_ms":        hadith_ms,
                "quran_local_ms":   hadith_ms,        # local Quran runs inside Pipeline A
                "quran_mcp_ms":     mcp_ms,
                "total_ms":         total_ms,
                "quran_mcp_status": mcp_status,
            },
        }

    except Exception as exc:
        log.exception("Search error for query %r", q)
        return JSONResponse({"error": "Search failed, please try again"}, status_code=500)


# ── MCP background continuation endpoint ─────────────────────────────────────

@app.get("/api/mcp-more")
async def api_mcp_more(
    q:            str = Query(description="Original search query"),
    continuation: str = Query(description="Continuation token from page-1 response"),
):
    """
    Fetch remaining MCP pages after page 1.
    Called by the frontend immediately after /api/search returns, in background.
    Returns all extra results so the frontend can reveal them on scroll.
    """
    q = q.strip()
    if not q or not continuation:
        return JSONResponse({"error": "q and continuation are required"}, status_code=400)

    try:
        from quran_mcp_client import search_quran_mcp_remaining
        result = await search_quran_mcp_remaining(q, continuation)
        return result
    except Exception as exc:
        log.exception("mcp-more error for query %r", q)
        return JSONResponse({"status": "error", "error": str(exc), "results": []}, status_code=500)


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



# ── Static files (mounted last — API routes above take priority) ─────────────
app.mount(
    "/",
    StaticFiles(directory=str(STATIC_DIR), html=True),
    name="static",
)
