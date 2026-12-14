#!/usr/bin/env python3
"""
build_quran_db.py — Build Quran ChromaDB collection + BM25 index
=================================================================
Reads data/quran.json (produced by app/download_quran.py) and indexes all
6,236 ayahs into:
  • ChromaDB collection "quran_ayahs" in data/quran_vectors/
  • BM25 pickle             data/quran_vectors/bm25_quran_cache.pkl

Modeled after app/build_hadith_db.py and reuses the same EmbeddingModel,
VectorStore, and BM25HadithIndex infrastructure.

The script is **idempotent**: if data/quran_vectors/.build_complete exists and
the collection already has 6,236 items it exits immediately.

Usage:
    python3 app/build_quran_db.py              # build (skip if already built)
    python3 app/build_quran_db.py --force      # rebuild from scratch
    python3 app/build_quran_db.py --verify     # check counts only
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import List, Tuple

# ── Path setup ────────────────────────────────────────────────────────────────
_SCRIPT_DIR = Path(__file__).parent.absolute()
_ROOT       = _SCRIPT_DIR.parent
sys.path.insert(0, str(_SCRIPT_DIR))

from embed        import EmbeddingModel
from vector_store import VectorStore
from bm25_index   import BM25HadithIndex

# ── Config ────────────────────────────────────────────────────────────────────
QURAN_JSON_PATH   = str(_ROOT / "data" / "quran.json")
QURAN_VECTOR_PATH = str(_ROOT / "data" / "quran_vectors")
QURAN_COLLECTION  = "quran_ayahs"
BM25_CACHE_FILE   = "bm25_quran_cache.pkl"
SENTINEL_FILE     = os.path.join(QURAN_VECTOR_PATH, ".build_complete")
EXPECTED_COUNT    = 6236
BATCH             = 32   # match build_hadith_db.py for consistent memory use

# ── Embed text builder ────────────────────────────────────────────────────────

def build_embed_text(ayah: dict) -> str:
    """
    Construct the string that gets embedded.
    Combines surah name + Bangla + English so queries in either language match.
    Arabic is intentionally omitted from the embed text — Arabic-only
    keyword queries are handled by the BM25 index path.
    Arabic is stored in ChromaDB metadata but not embedded, to keep the
    semantic space in the two target languages (Bangla + English).
    """
    surah_bn = ayah.get("surah_name_bn", "")
    surah_en = ayah.get("surah_name_en", "")
    bangla   = ayah.get("bangla",  "")
    english  = ayah.get("english", "")
    return f"passage: সূরা {surah_bn} ({surah_en}) | {bangla} | {english}"


def build_bm25_text(ayah: dict) -> str:
    """
    Text indexed by BM25.  Includes Arabic so direct Arabic keyword queries
    can also match; Arabic tokenizer in bm25_index._tokenize strips Arabic
    by default — override here to keep it for Quran search.
    We use the full combined text for maximum keyword coverage.
    """
    return (
        f"সূরা {ayah.get('surah_name_bn', '')} "
        f"{ayah.get('bangla', '')} "
        f"{ayah.get('english', '')} "
        f"{ayah.get('arabic', '')}"
    )


# ── Main builder class ────────────────────────────────────────────────────────

class QuranDatabaseBuilder:
    def __init__(self, vector_db_path: str = QURAN_VECTOR_PATH):
        self.vector_db_path = vector_db_path
        self.sentinel_file  = os.path.join(vector_db_path, ".build_complete")
        self.vector_store: VectorStore | None = None
        self.embed_model:  EmbeddingModel | None = None

    def _init_components(self):
        print("📦  Loading embedding model …", flush=True)
        self.embed_model  = EmbeddingModel()
        self.vector_store = VectorStore(
            persist_directory=self.vector_db_path,
            collection_name=QURAN_COLLECTION,
        )

    def is_already_built(self) -> bool:
        if not os.path.exists(self.sentinel_file):
            return False
        try:
            vs = VectorStore(persist_directory=self.vector_db_path, collection_name=QURAN_COLLECTION)
            return vs.get_collection_count() == EXPECTED_COUNT
        except Exception:
            return False

    def build(self, force: bool = False):
        if not force and self.is_already_built():
            vs    = VectorStore(persist_directory=self.vector_db_path, collection_name=QURAN_COLLECTION)
            count = vs.get_collection_count()
            print(f"✅  Quran database already built ({count} ayahs). Use --force to rebuild.", flush=True)
            return

        if force and os.path.exists(self.vector_db_path):
            print("🗑️  Clearing old Quran database …", flush=True)
            import shutil
            for item in os.listdir(self.vector_db_path):
                item_path = os.path.join(self.vector_db_path, item)
                if os.path.isdir(item_path):
                    shutil.rmtree(item_path)
                else:
                    os.remove(item_path)

        os.makedirs(self.vector_db_path, exist_ok=True)
        self._init_components()

        # Load source data
        if not os.path.exists(QURAN_JSON_PATH):
            print(f"❌  {QURAN_JSON_PATH} not found.", flush=True)
            print("    Run:  python3 app/download_quran.py", flush=True)
            sys.exit(1)

        print(f"📖  Loading {QURAN_JSON_PATH} …", flush=True)
        with open(QURAN_JSON_PATH, encoding="utf-8") as f:
            ayahs = json.load(f)
        print(f"    {len(ayahs)} ayahs found", flush=True)

        total_indexed = 0

        for start in range(0, len(ayahs), BATCH):
            batch = ayahs[start:start + BATCH]

            ids        = [a["id"] for a in batch]
            embed_txts = [build_embed_text(a) for a in batch]
            bm25_txts  = [build_bm25_text(a)  for a in batch]

            # Metadata stored per document (returned to the UI)
            metadatas = [
                {
                    "verse_key":    a["id"],
                    "chapter":      a["chapter"],
                    "verse":        a["verse"],
                    "surah_name_ar": a.get("surah_name_ar", ""),
                    "surah_name_en": a.get("surah_name_en", ""),
                    "surah_name_bn": a.get("surah_name_bn", ""),
                    "arabic":       a["arabic"],
                    "bangla":       a["bangla"],
                    "english":      a["english"],
                    "translator_bn": a.get("translator_bn", ""),
                    "translator_en": a.get("translator_en", ""),
                }
                for a in batch
            ]

            embeddings = self.embed_model.embed_texts(embed_txts)

            # Store the BM25 text as the document body — BM25 indexes this.
            # The embed text was used to build the vector but we store bm25_txt
            # so keyword search over Bangla/Arabic/English all work.
            self.vector_store.add_chunks(
                chunks=bm25_txts,
                embeddings=embeddings,
                metadatas=metadatas,
                ids=ids,
            )
            total_indexed += len(batch)
            print(f"    ✔  {total_indexed}/{len(ayahs)} indexed …", end="\r", flush=True)

        print(flush=True)

        # Build BM25 index
        print("🔍  Building BM25 index …", flush=True)
        bm25_idx = BM25HadithIndex(
            self.vector_store,
            cache_dir=self.vector_db_path,
            cache_file=BM25_CACHE_FILE,
        )
        bm25_idx._ensure_built()

        # Write sentinel
        with open(self.sentinel_file, "w") as f:
            f.write(f"{total_indexed}\n")

        print(f"\n✅  Done. {total_indexed} ayahs indexed → {self.vector_db_path}", flush=True)

    def verify(self):
        try:
            vs    = VectorStore(persist_directory=self.vector_db_path, collection_name=QURAN_COLLECTION)
            count = vs.get_collection_count()
        except Exception as exc:
            print(f"❌  Could not open Quran vector store: {exc}", flush=True)
            return
        print(f"\n📊  Quran vectors in DB : {count}", flush=True)
        if count == 0:
            print("⚠️  Database is empty — run without --verify to build it first.", flush=True)
            return
        if count != EXPECTED_COUNT:
            print(f"⚠️  Expected {EXPECTED_COUNT}, got {count}.", flush=True)
        else:
            print(f"✅  Count correct ({count} == {EXPECTED_COUNT}).", flush=True)
        # Sample
        sample = vs.collection.get(limit=2)
        print("Sample records:", flush=True)
        for doc, meta in zip(sample["documents"], sample["metadatas"]):
            print(f"  [{meta['verse_key']}]  {doc[:80]} …", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Build Quran vector + BM25 index")
    parser.add_argument("--force",  action="store_true", help="Rebuild from scratch")
    parser.add_argument("--verify", action="store_true", help="Check counts only")
    args = parser.parse_args()

    builder = QuranDatabaseBuilder()

    if args.verify:
        builder.verify()
        return

    builder.build(force=args.force)
    builder.verify()


if __name__ == "__main__":
    main()
