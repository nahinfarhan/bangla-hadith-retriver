"""
quran_mcp_client.py — Pipeline B: quran.ai MCP search
=======================================================
Async client for the https://mcp.quran.ai Streamable HTTP MCP server.

Two public functions:

  search_quran_mcp_page1(query)
      Fetches page 1 only (up to 18 results).  Called during the main search
      request so the user gets MCP results as fast as possible.
      Returns the full result dict PLUS a continuation token if more pages exist.

  search_quran_mcp_all_pages(query, continuation, start_page)
      Fetches remaining pages starting from start_page, using the continuation
      token returned by page 1.  Called by the /api/mcp-more background endpoint
      immediately after the main search returns — results are ready when the user
      scrolls down.

Both functions never raise; errors are returned as status="error".
"""

import asyncio
import json
import logging
import re
import sys
import time
from pathlib import Path
from typing import Optional

_APP_DIR = Path(__file__).parent.absolute()
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

log = logging.getLogger("quran_mcp_client")

# ── Config ────────────────────────────────────────────────────────────────────
MCP_URL    = "https://mcp.quran.ai"
_CACHE_MAX = 256
_CACHE_TTL = 600   # 10 minutes in seconds
_PAGE_SIZE = 18    # quran.ai's fixed page size

# ── Normalisation ──────────────────────────────────────────────────────────────
_WHITESPACE_RE = re.compile(r"\s+")

def _normalise(query: str) -> str:
    return _WHITESPACE_RE.sub(" ", query.strip().lower())


# ── In-memory TTL cache ───────────────────────────────────────────────────────

class _TTLCache:
    __slots__ = ("_max", "_ttl", "_store", "_lock")

    def __init__(self, maxsize: int = _CACHE_MAX, ttl: float = _CACHE_TTL):
        self._max   = maxsize
        self._ttl   = ttl
        self._store: dict = {}
        self._lock  = None  # created lazily per event loop

    def _get_lock(self):
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def get(self, key: str) -> Optional[dict]:
        async with self._get_lock():
            entry = self._store.get(key)
            if entry is None:
                return None
            value, ts = entry
            if time.monotonic() - ts > self._ttl:
                del self._store[key]
                return None
            return value

    async def set(self, key: str, value: dict) -> None:
        async with self._get_lock():
            if key not in self._store and len(self._store) >= self._max:
                del self._store[next(iter(self._store))]
            self._store[key] = (value, time.monotonic())


_cache_p1   = _TTLCache()   # page-1 results
_cache_full = _TTLCache()   # all-pages results (populated by background fetch)


# ── Result mapper ─────────────────────────────────────────────────────────────

def _map_result(raw_result: dict) -> dict:
    translations = []
    for t in raw_result.get("translations") or []:
        edition = t.get("edition") or {}
        translations.append({
            "text":         t.get("text", ""),
            "edition_id":   edition.get("id", ""),
            "edition_name": edition.get("name", ""),
            "author":       edition.get("author", ""),
            "lang":         edition.get("lang", ""),
            "citation_url": t.get("citation_url"),
        })
    return {
        "rank":            raw_result.get("rank", 0),
        "passage_id":      raw_result.get("passage_id", ""),
        "ayah_key":        raw_result.get("ayah_key", ""),
        "surah_number":    raw_result.get("surah", 0),
        "ayah_number":     raw_result.get("ayah", 0),
        "arabic_text":     raw_result.get("text", ""),
        "translations":    translations,
        "citation_url":    raw_result.get("citation_url"),
        "relevance_score": raw_result.get("relevance_score", 0.0),
        "source_space":    raw_result.get("source_space", ""),
        "source":          "quran_mcp",
    }


def _error_response(query: str, reason: str, continuation: str | None = None) -> dict:
    return {
        "query":           query,
        "status":          "error",
        "error":           reason,
        "total_found":     0,
        "results":         [],
        "has_more":        False,
        "continuation":    continuation,
        "pagination":      None,
        "warnings":        [],
        "raw_mcp_payload": {},
    }


# ── MCP session helper ────────────────────────────────────────────────────────

def _make_http_client():
    """Create an httpx2 client with sane timeouts."""
    import httpx2
    return httpx2.AsyncClient(
        timeout=httpx2.Timeout(connect=8.0, read=20.0, write=8.0, pool=8.0)
    )


async def _fetch_one_page(session, query: str, continuation: str | None) -> dict:
    """Call search_quran for one page; return the raw parsed JSON dict."""
    args: dict = {"query": query, "translations": "auto"}
    if continuation:
        args["continuation"] = continuation

    tool_result = await session.call_tool("search_quran", args)

    for item in tool_result.content:
        if hasattr(item, "text"):
            try:
                parsed = json.loads(item.text)
                if isinstance(parsed, dict) and "results" in parsed:
                    return parsed
            except (json.JSONDecodeError, ValueError):
                pass
    return {}


# ── Page-1 fetch ──────────────────────────────────────────────────────────────

async def _do_page1(query: str) -> dict:
    from mcp.client.streamable_http import streamable_http_client
    from mcp import ClientSession

    async with streamable_http_client(MCP_URL, http_client=_make_http_client()) as (rs, ws):
        async with ClientSession(rs, ws) as session:
            await session.initialize()
            payload = await _fetch_one_page(session, query, None)

    if not payload:
        raise ValueError("search_quran returned no parseable JSON for page 1")

    pagination   = payload.get("pagination") or {}
    has_more     = bool(pagination.get("has_more"))
    continuation = pagination.get("continuation") if has_more else None
    mapped       = [_map_result(r) for r in payload.get("results") or []]

    return {
        "query":           query,
        "status":          "ok",
        "error":           None,
        "total_found":     payload.get("total_found", len(mapped)),
        "results":         mapped,
        "has_more":        has_more,
        "continuation":    continuation,
        "pagination":      pagination,
        "warnings":        payload.get("warnings") or [],
        "raw_mcp_payload": payload,
    }


# ── Remaining-pages fetch ─────────────────────────────────────────────────────

async def _do_remaining_pages(query: str, continuation: str, max_extra_pages: int = 10) -> dict:
    """
    Fetch remaining pages starting from the continuation token returned by page 1.
    max_extra_pages = 10 → up to 10 more pages = 180 more results.
    Stops early when has_more=False.
    """
    from mcp.client.streamable_http import streamable_http_client
    from mcp import ClientSession

    all_results: list = []
    token = continuation

    async with streamable_http_client(MCP_URL, http_client=_make_http_client()) as (rs, ws):
        async with ClientSession(rs, ws) as session:
            await session.initialize()

            for page in range(1, max_extra_pages + 1):
                if not token:
                    break
                payload = await _fetch_one_page(session, query, token)
                if not payload:
                    break

                all_results.extend([_map_result(r) for r in payload.get("results") or []])
                log.debug("[QuranMCP] extra page %d — %d results", page, len(all_results))

                pagination = payload.get("pagination") or {}
                if not pagination.get("has_more"):
                    break
                token = pagination.get("continuation")

    return {
        "query":   query,
        "status":  "ok",
        "results": all_results,
        "has_more": bool(token),
    }


# ── Public interface ──────────────────────────────────────────────────────────

async def search_quran_mcp_page1(query: str) -> dict:
    """
    Fetch page 1 from quran.ai MCP (up to 18 results).
    Returns immediately with page-1 results + continuation token for more pages.
    Never raises.
    """
    if not query or not query.strip():
        return _error_response(query, "Empty query")

    q_norm = _normalise(query)

    # Check page-1 cache first
    try:
        cached = await _cache_p1.get(q_norm)
        if cached is not None:
            log.debug("[QuranMCP] page1 cache hit for %r", q_norm)
            return cached
    except Exception:
        pass

    try:
        result = await _do_page1(query)
    except Exception as exc:
        log.warning("[QuranMCP] page1 error for %r: %s", q_norm, exc)
        return _error_response(query, str(exc))

    if result["status"] == "ok":
        try:
            await _cache_p1.set(q_norm, result)
        except Exception:
            pass

    return result


async def search_quran_mcp_remaining(query: str, continuation: str) -> dict:
    """
    Fetch all pages after page 1, using the continuation token from page 1.
    Called by the /api/mcp-more background endpoint.
    Never raises.
    """
    if not query or not continuation:
        return {"query": query, "status": "error", "results": [], "has_more": False}

    q_norm = _normalise(query)

    # Check full-results cache (populated once remaining pages finish)
    try:
        cached = await _cache_full.get(q_norm)
        if cached is not None:
            log.debug("[QuranMCP] full cache hit for %r", q_norm)
            return cached
    except Exception:
        pass

    try:
        result = await _do_remaining_pages(query, continuation)
    except Exception as exc:
        log.warning("[QuranMCP] remaining pages error for %r: %s", q_norm, exc)
        return {"query": query, "status": "error", "error": str(exc), "results": [], "has_more": False}

    if result["status"] == "ok":
        try:
            await _cache_full.set(q_norm, result)
        except Exception:
            pass

    return result


# ── Legacy alias (keeps existing tests working) ───────────────────────────────

async def search_quran_mcp(query: str, timeout: float = 20.0) -> dict:
    """Backward-compatible wrapper: fetches page 1 only."""
    return await search_quran_mcp_page1(query)


# ── CLI self-test ─────────────────────────────────────────────────────────────

async def _selftest():
    for query in ["patience", "ধৈর্য"]:
        print(f"\n{'='*55}\nsearch_quran_mcp_page1({query!r})\n{'='*55}")
        p1 = await search_quran_mcp_page1(query)
        print(f"status={p1['status']}  count={len(p1['results'])}  "
              f"total_found={p1['total_found']}  has_more={p1['has_more']}")
        for r in p1["results"][:2]:
            print(f"  [{r['rank']}] {r['ayah_key']}  score={r['relevance_score']:.4f}")
            for t in r["translations"]:
                print(f"    [{t['lang']}] {t['text'][:80]}")

        if p1.get("has_more") and p1.get("continuation"):
            print(f"\nFetching remaining pages…")
            rest = await search_quran_mcp_remaining(query, p1["continuation"])
            print(f"status={rest['status']}  extra_count={len(rest['results'])}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(_selftest())
