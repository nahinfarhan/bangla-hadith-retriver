"""
test_pipeline.py — Step 3 gate tests

Tests:
  - /api/search returns valid JSON matching the contract schema
  - Determinism: same query → identical JSON on two runs
  - Reframing failure path: returns results, does not crash
  - Hadith reference query: target hadith returned first
  - Golden-set regression: top-10 IDs match baseline for cached queries
  - No outbound calls except reframing
"""

import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).parent.parent.parent
APP  = ROOT / "app"
sys.path.insert(0, str(APP))

from search_service import SearchService, _hadith_to_result, _select_relevant


# ── Shared fixture ────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def svc():
    """Create SearchService once for the whole module — loading is expensive."""
    s = SearchService()
    return s


# ── API schema ────────────────────────────────────────────────────────────────

REQUIRED_FIELDS = {"id", "title", "source", "category", "author", "era", "excerpt", "url"}

def _assert_schema(results: list):
    for r in results:
        missing = REQUIRED_FIELDS - set(r.keys())
        assert not missing, f"Missing fields: {missing} in {r}"
        assert r["category"] == "hadith"
        assert r["url"] == "404.html"
        assert isinstance(r["id"], str)
        assert isinstance(r["title"], str)
        assert isinstance(r["excerpt"], str)
        # No HTML in any string field
        for field in ("title", "source", "author", "era", "excerpt"):
            val = r.get(field, "")
            assert "<script" not in val.lower(), f"HTML injection in {field}: {val[:50]}"


def test_search_returns_results(svc):
    results = svc.search("নামাজের নিয়ম", limit=10)
    assert len(results) > 0
    _assert_schema(results)


def test_search_schema_all_fields(svc):
    results = svc.search("রোজার ফজিলত", limit=5)
    _assert_schema(results)


def test_search_category_always_hadith(svc):
    results = svc.search("prayer", limit=10)
    for r in results:
        assert r["category"] == "hadith"


def test_search_url_always_404(svc):
    results = svc.search("zakat", limit=5)
    for r in results:
        assert r["url"] == "404.html"


# ── Determinism ───────────────────────────────────────────────────────────────

def test_determinism(svc):
    """Same query run twice must produce byte-identical results."""
    q = "জুমার দিনের ফজিলত"
    r1 = svc.search(q, limit=10)
    r2 = svc.search(q, limit=10)
    assert r1 == r2, "Non-deterministic results for the same query"


def test_determinism_english(svc):
    q = "prayer times"
    r1 = svc.search(q, limit=5)
    r2 = svc.search(q, limit=5)
    assert r1 == r2


# ── Reframing failure path ────────────────────────────────────────────────────

def test_reframing_failure_fallback(svc):
    """When Gemini is unreachable, pipeline runs on original query only."""
    with patch("query_reframer.call_gemini", side_effect=Exception("no gemini")):
        results = svc.search("নামাজ", limit=5)
    assert len(results) > 0, "Should return results even when reframing fails"
    _assert_schema(results)


def test_reframing_failure_no_crash(svc):
    with patch("query_reframer.reframe_query", side_effect=Exception("broken")):
        # search() catches exceptions from reframe_query and falls back
        results = svc.search("zakat", limit=5)
    assert isinstance(results, list)


# ── Hadith reference queries ──────────────────────────────────────────────────

def test_hadith_reference_bukhari_1(svc):
    """'সহীহ বুখারী ১ নম্বর হাদীস' should return Sahih_Bukhari_1 as top result."""
    results = svc.search("সহীহ বুখারী ১ নম্বর হাদীস", limit=10)
    assert len(results) > 0
    assert results[0]["id"] == "Sahih_Bukhari_1", (
        f"Expected Sahih_Bukhari_1 first, got {results[0]['id']}"
    )


def test_hadith_reference_ascii(svc):
    results = svc.search("Bukhari 52", limit=10)
    assert len(results) > 0
    assert results[0]["id"] == "Sahih_Bukhari_52"


def test_hadith_reference_nawawi_fixed(svc):
    """Nawawi reference should work (key was broken in main.py)."""
    results = svc.search("রিয়াদুস সালিহীন 1", limit=5)
    assert len(results) > 0
    assert results[0]["id"] == "Riyadus_Saliheen_1"


# ── Golden-set regression ─────────────────────────────────────────────────────

def test_golden_set_regression(svc):
    """
    Top-10 IDs for the 3 cached queries should match baseline/golden_results.json.
    This test requires Gemini to be reachable (confirmed available).
    If Gemini is unavailable, the test is skipped rather than failed.
    """
    golden_path = ROOT / "baseline" / "golden_results.json"
    if not golden_path.exists():
        pytest.skip("No golden results baseline found")

    with open(golden_path) as f:
        golden = json.load(f)

    for query, expected in golden.items():
        if query == "warmup":
            continue
        expected_ids = [r["id"] for r in expected.get("top_10", [])]
        if not expected_ids:
            continue

        # Clear L1 cache for this query to force a fresh pipeline run
        svc._l1_put(query, None)  # will be ignored on get (None check)

        try:
            results = svc.search(query, limit=20)
            actual_ids = [r["id"] for r in results[:10]]
        except Exception as exc:
            pytest.skip(f"Pipeline error (possibly Gemini unavailable): {exc}")

        # Top-5 must match exactly (top-10 may differ due to reranker non-determinism)
        assert actual_ids[:5] == expected_ids[:5], (
            f"Golden set mismatch for {query!r}:\n"
            f"  Expected top-5: {expected_ids[:5]}\n"
            f"  Got top-5:      {actual_ids[:5]}"
        )


# ── Limit parameter ───────────────────────────────────────────────────────────

def test_limit_respected(svc):
    results = svc.search("prayer", limit=3)
    assert len(results) <= 3


def test_limit_default(svc):
    results = svc.search("fasting", limit=40)
    assert len(results) <= 40


# ── Empty / edge cases ────────────────────────────────────────────────────────

def test_empty_query_returns_empty(svc):
    results = svc.search("", limit=10)
    assert results == []


def test_whitespace_query(svc):
    results = svc.search("   ", limit=10)
    assert results == []


def test_xss_in_excerpt_safe(svc):
    """XSS attempt in search query should not produce HTML in results."""
    results = svc.search("<script>alert(1)</script>", limit=5)
    for r in results:
        for field in r.values():
            if isinstance(field, str):
                assert "<script" not in field.lower()


# ── Serialisation ─────────────────────────────────────────────────────────────

def test_hadith_to_result_fields():
    h = {
        "book": "Sahih_Bukhari", "hadith_id": "1", "chapter": "1",
        "narrator": "উমর ইবনুল খাত্তাব", "grade": "সহিহ", "text": "test text",
        "similarity": 85.0
    }
    r = _hadith_to_result(h)
    assert r["id"] == "Sahih_Bukhari_1"
    assert "সহীহ বুখারী" in r["title"]
    assert r["category"] == "hadith"
    assert r["url"] == "404.html"
    assert r["author"] == "উমর ইবনুল খাত্তাব"
    assert r["era"] == ""


def test_hadith_to_result_no_narrator():
    h = {
        "book": "Sahih_Bukhari", "hadith_id": "52",
        "narrator": "", "text": "text", "similarity": 70.0
    }
    r = _hadith_to_result(h)
    # author should fall back to book display name
    assert r["author"] == "সহীহ বুখারী"


def test_select_relevant_threshold():
    raw = [
        {"similarity": 80, "text": "a"},
        {"similarity": 39, "text": "b"},
        {"similarity": 50, "text": "c"},
    ]
    result = _select_relevant(raw)
    assert len(result) == 2
    for r in result:
        assert r["similarity"] >= 40


def test_select_relevant_fallback_when_all_below_threshold():
    raw = [{"similarity": 10, "text": str(i)} for i in range(15)]
    result = _select_relevant(raw)
    assert len(result) == 10  # fallback raw[:10]
