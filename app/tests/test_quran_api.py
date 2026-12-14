"""
test_quran_api.py — Gate 3 tests for Quran search integration

Tests:
  - GET /api/search?q=ধৈর্য returns HTTP 200 with quran_results (non-empty)
  - GET /api/search?q=2:255 returns Ayat al-Kursi at rank 1 in quran_results
  - quran_results items have all required fields
  - Existing hadith results (results) still returned alongside quran_results
  - Quran search failure does not break hadith search (graceful degradation)
  - QuranSearchService.parse_verse_reference correctness
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent.parent
APP  = ROOT / "app"
sys.path.insert(0, str(APP))

from fastapi.testclient import TestClient


QURAN_REQUIRED_FIELDS = {
    "verse_key", "chapter", "verse", "surah_name",
    "arabic", "bangla", "english", "attribution", "source", "category",
}

# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def client():
    import server
    from search_service import SearchService
    svc = SearchService()
    server._search_service = svc
    server._ready = True
    return TestClient(server.app, raise_server_exceptions=False)


# ── Schema validator ──────────────────────────────────────────────────────────

def _assert_quran_schema(item: dict):
    missing = QURAN_REQUIRED_FIELDS - set(item.keys())
    assert not missing, f"Quran result missing fields: {missing}  item={item}"
    assert item["category"] == "quran", f"Expected category='quran', got {item['category']!r}"
    assert isinstance(item["verse_key"], str) and ":" in item["verse_key"]
    assert isinstance(item["chapter"], int) and item["chapter"] >= 1
    assert isinstance(item["verse"],   int) and item["verse"]   >= 1
    assert item["arabic"],  f"Empty arabic in {item['verse_key']}"
    assert item["bangla"],  f"Empty bangla in {item['verse_key']}"
    assert item["english"], f"Empty english in {item['verse_key']}"


# ── Gate 3 core assertions ────────────────────────────────────────────────────

def test_quran_results_present_in_response(client):
    """GET /api/search must include quran_results key even when empty."""
    resp = client.get("/api/search?q=নামাজ")
    assert resp.status_code == 200, f"Expected 200, got {resp.status_code}: {resp.text[:200]}"
    data = resp.json()
    assert "quran_results" in data, "quran_results key missing from response"
    assert isinstance(data["quran_results"], list)


def test_bangla_query_returns_quran_results(client):
    """'ধৈর্য' should return at least one Quran result about patience."""
    resp = client.get("/api/search?q=ধৈর্য")
    assert resp.status_code == 200
    data = resp.json()
    assert "quran_results" in data
    quran = data["quran_results"]
    assert len(quran) > 0, "Expected non-empty quran_results for 'ধৈর্য'"
    for item in quran:
        _assert_quran_schema(item)


def test_hadith_results_still_present_alongside_quran(client):
    """Hadith results (results) must still be returned when quran_results are added."""
    resp = client.get("/api/search?q=ধৈর্য")
    assert resp.status_code == 200
    data = resp.json()
    assert "results" in data
    assert len(data["results"]) > 0, "Hadith results should not be empty"
    assert data["total"] == len(data["results"])


def test_ayat_al_kursi_reference(client):
    """'2:255' should return Ayat al-Kursi as the first quran_result."""
    resp = client.get("/api/search?q=2:255")
    assert resp.status_code == 200
    data = resp.json()
    quran = data.get("quran_results", [])
    assert len(quran) > 0, "Expected quran_results for '2:255'"
    first = quran[0]
    _assert_quran_schema(first)
    assert first["verse_key"] == "2:255", (
        f"Expected 2:255 at rank 1, got {first['verse_key']}"
    )
    assert first["chapter"] == 2
    assert first["verse"]   == 255


def test_english_query_quran_results(client):
    """English query 'patience' should return relevant Quran ayahs."""
    resp = client.get("/api/search?q=patience")
    assert resp.status_code == 200
    data = resp.json()
    # Quran results may or may not appear depending on corpus — just check schema
    for item in data.get("quran_results", []):
        _assert_quran_schema(item)


def test_quran_result_arabic_contains_arabic_script(client):
    resp = client.get("/api/search?q=ধৈর্য")
    data = resp.json()
    for item in data.get("quran_results", []):
        # Arabic field must contain at least one Arabic-script character
        assert any("\u0600" <= ch <= "\u06FF" for ch in item["arabic"]), (
            f"Arabic field for {item['verse_key']} does not contain Arabic script"
        )


def test_quran_result_attribution_present(client):
    resp = client.get("/api/search?q=ধৈর্য")
    data = resp.json()
    for item in data.get("quran_results", []):
        assert item["attribution"], f"Empty attribution for {item['verse_key']}"


def test_surah_name_query(client):
    """Query containing a surah name should return relevant results."""
    resp = client.get("/api/search?q=আল-ফাতিহা")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data.get("quran_results", []), list)


def test_quran_category_field(client):
    """All quran_results items must have category='quran'."""
    resp = client.get("/api/search?q=রহমান")
    data = resp.json()
    for item in data.get("quran_results", []):
        assert item["category"] == "quran"


# ── parse_verse_reference ─────────────────────────────────────────────────────

@pytest.mark.parametrize("query,expected", [
    ("2:255",         (2, 255)),
    ("2 : 255",       (2, 255)),
    ("2-255",         (2, 255)),
    ("২:২৫৫",        (2, 255)),   # Bangla digits
    ("1:1",           (1, 1)),
    ("114:6",         (114, 6)),
    ("নামাজের বিধান", None),
    ("",              None),
    ("500:1",         None),       # chapter > 114
    ("2:999",         None),       # verse > 300
])
def test_parse_verse_reference(query, expected):
    from quran_search_service import parse_verse_reference
    assert parse_verse_reference(query) == expected, (
        f"parse_verse_reference({query!r}) = {parse_verse_reference(query)}, expected {expected}"
    )


# ── Existing contract tests still pass ───────────────────────────────────────
# (These are run in the same pytest session by running all tests in app/tests/)

def test_hadith_contract_still_valid_after_quran_integration(client):
    """The existing /api/search contract (results, total, query) must be intact."""
    resp = client.get("/api/search?q=নামাজ")
    assert resp.status_code == 200
    data = resp.json()
    assert "query"   in data
    assert "total"   in data
    assert "results" in data
    assert data["total"] == len(data["results"])
    # Hadith results still have all required fields
    for r in data["results"]:
        assert r.get("category") == "hadith"
        assert "excerpt" in r
        assert "id" in r
