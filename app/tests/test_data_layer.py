"""
test_data_layer.py — Step 2 gate tests
Tests:
  - Chroma count == 35803
  - BM25 count == 35803
  - Metadata map count == 35803
  - 20 spot-checks (Chroma metadata matches)
  - No writes to Chroma during this test
  - parse_hadith_reference correctness including Nawawi fix
"""

import json
import pickle
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent.parent
APP  = ROOT / "app"
DATA = ROOT / "data"
sys.path.insert(0, str(APP))

from utils import parse_hadith_reference, normalise_query, BOOK_DISPLAY


# ── Chroma fixture ────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def chroma_col():
    import chromadb
    client = chromadb.PersistentClient(path=str(DATA / "hadith_vectors"))
    col = client.get_collection("documents")
    return col


@pytest.fixture(scope="module")
def bm25_cache():
    with open(DATA / "hadith_vectors" / "bm25_cache.pkl", "rb") as f:
        return pickle.load(f)


@pytest.fixture(scope="module")
def metadata_map(chroma_col):
    """Build the in-memory metadata map (same as SearchService does at startup)."""
    BATCH = 5000
    offset = 0
    total  = chroma_col.count()
    result = {}
    while offset < total:
        batch = chroma_col.get(
            limit=BATCH, offset=offset,
            include=["metadatas"]
        )
        for cid, meta in zip(batch["ids"], batch["metadatas"]):
            result[cid] = meta
        offset += BATCH
    return result


# ── Count assertions ──────────────────────────────────────────────────────────

def test_chroma_count(chroma_col):
    assert chroma_col.count() == 35803


def test_bm25_count(bm25_cache):
    assert len(bm25_cache["docs"])  == 35803
    assert len(bm25_cache["metas"]) == 35803
    assert len(bm25_cache["ids"])   == 35803


def test_metadata_map_count(metadata_map):
    assert len(metadata_map) == 35803


# ── Spot checks: 20 random Chroma entries ────────────────────────────────────

def test_spot_checks(chroma_col, metadata_map):
    """For 20 random IDs, verify metadata_map matches Chroma directly."""
    all_ids = list(metadata_map.keys())
    rng = random.Random(42)
    sample_ids = rng.sample(all_ids, min(20, len(all_ids)))

    for cid in sample_ids:
        result = chroma_col.get(ids=[cid], include=["metadatas"])
        assert result["ids"], f"ID {cid} not found in Chroma"
        chroma_meta = result["metadatas"][0]
        map_meta    = metadata_map[cid]
        # Every key in the Chroma record must match the map
        for k, v in chroma_meta.items():
            assert map_meta.get(k) == v, (
                f"Mismatch for {cid}/{k}: Chroma={v!r}, map={map_meta.get(k)!r}"
            )


# ── No writes to Chroma ───────────────────────────────────────────────────────

def test_no_chroma_writes(chroma_col):
    """Collection count must be unchanged after all tests."""
    assert chroma_col.count() == 35803


# ── parse_hadith_reference ────────────────────────────────────────────────────

@pytest.mark.parametrize("query,expected", [
    # Bangla digits
    ("সহীহ বুখারী ১ নম্বর হাদীস",    ("Sahih_Bukhari", 1)),
    ("বুখারী ৫২ নং হাদিস",            ("Sahih_Bukhari", 52)),
    # ASCII digits
    ("Bukhari 52",                      ("Sahih_Bukhari", 52)),
    # Other books
    ("সহীহ মুসলিম 100",               ("Sahih_Muslim", 100)),
    ("Sunan Abu Dawud 4904",            ("Sunan_Abu_Dawud", 4904)),
    # Nawawi — key was broken in main.py; fixed here
    ("রিয়াদুস সালিহীন 1",             ("Riyadus_Saliheen", 1)),
    # Non-reference queries
    ("নামাজের বিধান কি",               None),
    ("",                                None),
    ("রোজার ফজিলত",                   None),
])
def test_parse_hadith_reference(query, expected):
    assert parse_hadith_reference(query) == expected


# ── normalise_query ───────────────────────────────────────────────────────────

def test_normalise_bangla_digits():
    assert normalise_query("১২৩") == "123"


def test_normalise_whitespace():
    assert normalise_query("  foo   bar  ") == "foo bar"


def test_normalise_nfc():
    # NFC normalisation should not corrupt ASCII
    assert normalise_query("hello") == "hello"


# ── BOOK_DISPLAY ──────────────────────────────────────────────────────────────

def test_book_display_covers_all_chroma_books(metadata_map):
    """Every book key found in Chroma must have a display name."""
    books = {m["book"] for m in metadata_map.values()}
    for b in books:
        assert b in BOOK_DISPLAY, f"No display name for book key: {b}"
