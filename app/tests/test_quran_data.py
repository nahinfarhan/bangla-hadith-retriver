"""
test_quran_data.py — Gate 1 & Gate 2 tests

Gate 1: data/quran.json
  - 6236 records
  - no empty arabic/bangla/english
  - spot-checks 1:1 and 2:255

Gate 2: ChromaDB + BM25 Quran index
  - quran_ayahs count == 6236
  - BM25 returns non-empty results for ধৈর্য / patience
  - Existing hadith collection count unchanged at 35803
"""

import json
import pickle
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent.parent
APP  = ROOT / "app"
DATA = ROOT / "data"
sys.path.insert(0, str(APP))

QURAN_JSON      = DATA / "quran.json"
QURAN_VECTORS   = DATA / "quran_vectors"
HADITH_VECTORS  = DATA / "hadith_vectors"
BM25_QURAN_PKL  = QURAN_VECTORS / "bm25_quran_cache.pkl"

EXPECTED_AYAH_COUNT   = 6236
EXPECTED_HADITH_COUNT = 35803


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def quran_records():
    if not QURAN_JSON.exists():
        pytest.skip(f"{QURAN_JSON} not found — run app/download_quran.py first")
    with open(QURAN_JSON, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def quran_col():
    if not QURAN_VECTORS.exists():
        pytest.skip(f"{QURAN_VECTORS} not found — run app/build_quran_db.py first")
    import chromadb
    client = chromadb.PersistentClient(path=str(QURAN_VECTORS))
    try:
        col = client.get_collection("quran_ayahs")
    except Exception as exc:
        pytest.skip(f"quran_ayahs collection not found: {exc}")
    return col


@pytest.fixture(scope="module")
def hadith_col():
    import chromadb
    client = chromadb.PersistentClient(path=str(HADITH_VECTORS))
    return client.get_collection("documents")


@pytest.fixture(scope="module")
def bm25_quran(quran_col):
    from vector_store import VectorStore
    from bm25_index   import BM25HadithIndex
    vs = VectorStore(persist_directory=str(QURAN_VECTORS), collection_name="quran_ayahs")
    idx = BM25HadithIndex(vs, cache_dir=str(QURAN_VECTORS), cache_file="bm25_quran_cache.pkl")
    idx._ensure_built()
    return idx


# ── Gate 1: quran.json ────────────────────────────────────────────────────────

def test_quran_json_total_count(quran_records):
    assert len(quran_records) == EXPECTED_AYAH_COUNT, (
        f"Expected {EXPECTED_AYAH_COUNT} ayahs, got {len(quran_records)}"
    )


def test_quran_json_no_empty_arabic(quran_records):
    empties = [r["id"] for r in quran_records if not r.get("arabic", "").strip()]
    assert not empties, f"Empty arabic in: {empties[:5]}"


def test_quran_json_no_empty_bangla(quran_records):
    empties = [r["id"] for r in quran_records if not r.get("bangla", "").strip()]
    assert not empties, f"Empty bangla in: {empties[:5]}"


def test_quran_json_no_empty_english(quran_records):
    empties = [r["id"] for r in quran_records if not r.get("english", "").strip()]
    assert not empties, f"Empty english in: {empties[:5]}"


def test_quran_spot_check_1_1(quran_records):
    """1:1 must have Arabic script, Bangla, and English text."""
    record = next((r for r in quran_records if r["id"] == "1:1"), None)
    assert record is not None, "1:1 not found in quran.json"
    assert any("\u0600" <= ch <= "\u06FF" for ch in record["arabic"]), "1:1 Arabic lacks Arabic script"
    assert record["bangla"].strip(),  "1:1 bangla is empty"
    assert record["english"].strip(), "1:1 english is empty"


def test_quran_spot_check_2_255(quran_records):
    """2:255 (Ayat al-Kursi) must have all three translations."""
    record = next((r for r in quran_records if r["id"] == "2:255"), None)
    assert record is not None, "2:255 not found in quran.json"
    assert any("\u0600" <= ch <= "\u06FF" for ch in record["arabic"]), "2:255 Arabic lacks Arabic script"
    assert record["bangla"].strip(),  "2:255 bangla is empty"
    assert record["english"].strip(), "2:255 english is empty"
    assert record["chapter"] == 2
    assert record["verse"]   == 255


def test_quran_json_has_surah_names(quran_records):
    """Every record must have at least one non-empty surah name."""
    for r in quran_records:
        has_name = (
            r.get("surah_name_en", "").strip() or
            r.get("surah_name_bn", "").strip() or
            r.get("surah_name_ar", "").strip()
        )
        assert has_name, f"No surah name for {r['id']}"


def test_quran_json_has_translators(quran_records):
    for r in quran_records:
        assert r.get("translator_bn"), f"Empty translator_bn for {r['id']}"
        assert r.get("translator_en"), f"Empty translator_en for {r['id']}"


# ── Gate 2: ChromaDB ──────────────────────────────────────────────────────────

def test_quran_chroma_count(quran_col):
    assert quran_col.count() == EXPECTED_AYAH_COUNT, (
        f"Expected {EXPECTED_AYAH_COUNT}, got {quran_col.count()}"
    )


def test_quran_chroma_has_verse_key_metadata(quran_col):
    sample = quran_col.get(limit=10, include=["metadatas"])
    for meta in sample["metadatas"]:
        assert "verse_key" in meta, f"verse_key missing from metadata: {meta}"
        assert "arabic"    in meta, f"arabic missing from metadata: {meta}"
        assert "bangla"    in meta, f"bangla missing from metadata: {meta}"


def test_quran_chroma_ayat_al_kursi(quran_col):
    res = quran_col.get(ids=["2:255"], include=["metadatas"])
    assert res["ids"], "2:255 not found in quran_ayahs collection"
    meta = res["metadatas"][0]
    assert meta["verse_key"] == "2:255"
    assert meta["chapter"]   == 2
    assert meta["verse"]     == 255
    assert any("\u0600" <= ch <= "\u06FF" for ch in meta["arabic"])


# ── Gate 2: BM25 ─────────────────────────────────────────────────────────────

def test_bm25_quran_loaded(bm25_quran):
    assert bm25_quran._built
    assert len(bm25_quran._docs) == EXPECTED_AYAH_COUNT


def test_bm25_quran_bangla_patience(bm25_quran):
    results = bm25_quran.search("ধৈর্য", top_k=5)
    assert len(results) > 0, "BM25 returned no results for 'ধৈর্য'"


def test_bm25_quran_english_patience(bm25_quran):
    results = bm25_quran.search("patience", top_k=5)
    assert len(results) > 0, "BM25 returned no results for 'patience'"


# ── Gate 2: Hadith collection unaffected ─────────────────────────────────────

def test_hadith_collection_count_unchanged(hadith_col):
    assert hadith_col.count() == EXPECTED_HADITH_COUNT, (
        f"Hadith collection count changed: expected {EXPECTED_HADITH_COUNT}, "
        f"got {hadith_col.count()}"
    )
