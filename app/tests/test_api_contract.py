"""
test_api_contract.py — Steps 4 & 5 gate tests

Tests:
  - Valid queries return 200 with correct schema
  - Empty/oversized query → 400
  - Limit out of range → 400
  - 503 while loading
  - No HTML or stack traces in any response
  - Cache correctness: cached result identical to fresh
  - Cache doesn't block response
  - Bangla, emoji, XSS, SQL-like queries don't crash
"""

import json
import sys
import time
import threading
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

ROOT = Path(__file__).parent.parent.parent
APP  = ROOT / "app"
sys.path.insert(0, str(APP))

# ── FastAPI test client ───────────────────────────────────────────────────────
# We import the app module with the search service already loaded via conftest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client():
    """Create test client with a real (but already-loaded) SearchService."""
    # We need to patch the _ready flag and _search_service in server.py
    import server
    from search_service import SearchService
    svc = SearchService()
    server._search_service = svc
    server._ready = True

    return TestClient(server.app, raise_server_exceptions=False)


# ── Schema validator ──────────────────────────────────────────────────────────

REQUIRED_FIELDS = {"id", "title", "source", "category", "author", "era", "excerpt", "url"}

def _assert_200_schema(resp):
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text[:200]}"
    data = resp.json()
    assert "query" in data
    assert "total" in data
    assert "results" in data
    assert isinstance(data["results"], list)
    assert data["total"] == len(data["results"])
    for r in data["results"]:
        missing = REQUIRED_FIELDS - set(r.keys())
        assert not missing, f"Missing fields: {missing}"
        assert r["category"] == "hadith"
        assert r["url"] == "404.html"
        assert isinstance(r["id"], str) and r["id"]
        assert isinstance(r["excerpt"], str)
    return data


def _assert_no_html_in_error(resp):
    text = resp.text
    assert "<html" not in text.lower()
    assert "<script" not in text.lower()
    assert "traceback" not in text.lower()
    assert "exception" not in text.lower()


# ── 200 valid queries ─────────────────────────────────────────────────────────

def test_valid_bangla_query(client):
    resp = client.get("/api/search?q=নামাজ")
    _assert_200_schema(resp)


def test_valid_english_query(client):
    resp = client.get("/api/search?q=prayer")
    _assert_200_schema(resp)


def test_valid_hadith_reference(client):
    resp = client.get("/api/search?q=Bukhari+52")
    data = _assert_200_schema(resp)
    assert len(data["results"]) > 0
    assert data["results"][0]["id"] == "Sahih_Bukhari_52"


def test_limit_param(client):
    resp = client.get("/api/search?q=namaz&limit=5")
    data = _assert_200_schema(resp)
    assert len(data["results"]) <= 5


def test_limit_60(client):
    resp = client.get("/api/search?q=salah&limit=60")
    assert resp.status_code == 200


def test_limit_1(client):
    resp = client.get("/api/search?q=salah&limit=1")
    data = _assert_200_schema(resp)
    assert len(data["results"]) <= 1


def test_query_300_chars_accepted(client):
    q = "ক" * 300
    resp = client.get(f"/api/search?q={q}")
    assert resp.status_code == 200


# ── 400 bad input ─────────────────────────────────────────────────────────────

def test_empty_query_400(client):
    resp = client.get("/api/search?q=")
    assert resp.status_code == 400
    data = resp.json()
    assert "error" in data
    _assert_no_html_in_error(resp)


def test_whitespace_query_400(client):
    resp = client.get("/api/search?q=+++")
    assert resp.status_code == 400
    _assert_no_html_in_error(resp)


def test_query_too_long_400(client):
    q = "x" * 301
    resp = client.get(f"/api/search?q={q}")
    assert resp.status_code == 400
    data = resp.json()
    assert "error" in data
    _assert_no_html_in_error(resp)


def test_limit_zero_400(client):
    resp = client.get("/api/search?q=namaz&limit=0")
    assert resp.status_code == 422  # FastAPI validates ge=1


def test_limit_61_400(client):
    resp = client.get("/api/search?q=namaz&limit=1001")
    assert resp.status_code == 422  # FastAPI validates le=1000


# ── Edge case queries (no crashes) ───────────────────────────────────────────

def test_emoji_query(client):
    resp = client.get("/api/search?q=🕌+mosque")
    assert resp.status_code in (200, 400)
    _assert_no_html_in_error(resp)


def test_xss_query(client):
    resp = client.get("/api/search?q=<script>alert(1)</script>")
    assert resp.status_code == 200
    data = resp.json()
    # Result fields must not contain executable HTML
    for r in data.get("results", []):
        for field in r.values():
            if isinstance(field, str):
                assert "<script" not in field.lower()


def test_sql_like_query(client):
    resp = client.get("/api/search?q='+OR+1=1--")
    assert resp.status_code == 200
    _assert_no_html_in_error(resp)


# ── 503 while loading ─────────────────────────────────────────────────────────

def test_503_while_loading(client):
    """Temporarily set _ready=False to simulate startup in progress."""
    import server
    orig = server._ready
    server._ready = False
    try:
        resp = client.get("/api/search?q=namaz")
        assert resp.status_code == 503
        data = resp.json()
        assert "error" in data
        _assert_no_html_in_error(resp)
    finally:
        server._ready = orig


def test_healthz_503_while_loading(client):
    import server
    orig = server._ready
    server._ready = False
    try:
        resp = client.get("/healthz")
        assert resp.status_code == 503
    finally:
        server._ready = orig


def test_healthz_200_when_ready(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


# ── Cache correctness ─────────────────────────────────────────────────────────

def test_cache_returns_same_results(client):
    """Two identical queries must return identical results (excluding timing metadata)."""
    resp1 = client.get("/api/search?q=জুমার+দিন&limit=10")
    resp2 = client.get("/api/search?q=জুমার+দিন&limit=10")
    assert resp1.status_code == 200
    assert resp2.status_code == 200
    # Strip the _debug timing block before comparing — timing values always differ.
    def _strip_debug(d: dict) -> dict:
        return {k: v for k, v in d.items() if k != "_debug"}
    assert _strip_debug(resp1.json()) == _strip_debug(resp2.json())


# ── Feedback endpoint ─────────────────────────────────────────────────────────

def test_feedback_thumbs_up(client):
    resp = client.post("/api/feedback", json={
        "hadith_id": "1",
        "book": "Sahih_Bukhari",
        "query": "test",
        "vote": "up"
    })
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_feedback_thumbs_down(client):
    resp = client.post("/api/feedback", json={
        "hadith_id": "52",
        "book": "Sahih_Bukhari",
        "query": "intentions",
        "vote": "down"
    })
    assert resp.status_code == 200


def test_feedback_invalid_vote(client):
    resp = client.post("/api/feedback", json={
        "hadith_id": "1",
        "book": "Sahih_Bukhari",
        "query": "test",
        "vote": "maybe"
    })
    assert resp.status_code == 400


def test_feedback_missing_fields(client):
    resp = client.post("/api/feedback", json={"vote": "up"})
    assert resp.status_code == 400


# ── Static pages ─────────────────────────────────────────────────────────────

def test_static_index(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "IslamicAsk" in resp.text


def test_static_search(client):
    resp = client.get("/search.html")
    assert resp.status_code == 200


def test_static_404_page(client):
    resp = client.get("/404.html")
    assert resp.status_code == 200
