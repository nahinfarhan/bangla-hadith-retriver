"""
quran_search_service.py — QuranSearchService
=============================================
Hybrid dense + BM25 + RRF search over the Quran ayah collection.

Reuses the same EmbeddingModel, VectorStore, BM25HadithIndex, and
reciprocal_rank_fusion infrastructure as SearchService — zero duplication.

Fail-gracefully: if the quran_vectors index is missing this service logs a
warning on startup and returns [] for every query without breaking hadith
search.

Reference shortcut: a query matching "chapter:verse" (e.g. "2:255")
directly fetches that ayah and its immediate neighbours — same approach as
SearchService._hadith_reference_context.

Thread-safe: all state is read-only after __init__.
"""

import concurrent.futures
import logging
import os
import re
import sys
from pathlib import Path
from typing import Optional

_APP_DIR = Path(__file__).parent.absolute()
_ROOT    = _APP_DIR.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

log = logging.getLogger("quran_search")

# ── Config ────────────────────────────────────────────────────────────────────
_QURAN_VECTOR_PATH = str(_ROOT / "data" / "quran_vectors")
_QURAN_COLLECTION  = "quran_ayahs"
_BM25_CACHE_FILE   = "bm25_quran_cache.pkl"
_DENSE_K           = 100
_BM25_K            = 100
_DEFAULT_LIMIT     = 200  # top Quran results returned per search


# ── Ayah reference parser ─────────────────────────────────────────────────────
# Matches "2:255", "2 : 255", "2-255", "২:২৫৫" (Bangla digits)
_BN_TO_LATIN = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_VERSE_REF_RE = re.compile(
    r"""
    (?:^|\s|surah\s*|সূরা\s*)
    (\d{1,3})          # chapter
    \s*[::\-]\s*
    (\d{1,3})          # verse
    """,
    re.IGNORECASE | re.VERBOSE,
)


def parse_verse_reference(query: str) -> Optional[tuple[int, int]]:
    """
    Return (chapter, verse) if the query looks like a direct ayah reference,
    e.g. "2:255", "2-255", "২:২৫৫". Returns None otherwise.
    """
    normalised = query.translate(_BN_TO_LATIN).strip()
    m = _VERSE_REF_RE.search(normalised)
    if not m:
        return None
    ch, vs = int(m.group(1)), int(m.group(2))
    if 1 <= ch <= 114 and 1 <= vs <= 300:
        return (ch, vs)
    return None


# ── Result serialiser ─────────────────────────────────────────────────────────

def _ayah_to_result(meta: dict) -> dict:
    """Convert ChromaDB metadata dict to the lean API card format."""
    verse_key  = meta.get("verse_key",    "?:?")
    chapter    = meta.get("chapter",      0)
    verse      = meta.get("verse",        0)
    surah_name = (
        meta.get("surah_name_bn") or
        meta.get("surah_name_en") or
        f"Surah {chapter}"
    )
    return {
        "verse_key":   verse_key,
        "chapter":     chapter,
        "verse":       verse,
        "surah_name":  surah_name,
        "surah_name_ar": meta.get("surah_name_ar", ""),
        "surah_name_en": meta.get("surah_name_en", ""),
        "surah_name_bn": meta.get("surah_name_bn", ""),
        "arabic":      meta.get("arabic",  ""),
        "bangla":      meta.get("bangla",  ""),
        "english":     meta.get("english", ""),
        "attribution": f"অনুবাদ: {meta.get('translator_bn', 'ড. আবূ বকর মুহাম্মাদ যাকারিয়া')}",
        "source":      f"আল-কুরআন · সূরা {surah_name} ({verse_key})",
        "category":    "quran",
    }


class QuranSearchService:
    """
    Hybrid Quran search service. Constructed once at startup alongside
    SearchService; thread-safe for concurrent reads.

    If the Quran index does not exist, `self.available` is False and all
    search calls return [] — hadith search is completely unaffected.
    """

    def __init__(self, embed_model=None):
        """
        Args:
            embed_model: Optional pre-constructed EmbeddingModel instance to
                         share with the hadith SearchService (avoids loading
                         the model twice).
        """
        self.available = False

        # Check index exists before spending time loading anything
        sentinel = Path(_QURAN_VECTOR_PATH) / ".build_complete"
        if not sentinel.exists():
            log.warning(
                "[QuranSearch] Index not found (%s). "
                "Run:  python3 app/build_quran_db.py  to build it. "
                "Quran results will be empty until then.",
                sentinel,
            )
            return

        try:
            from vector_store import VectorStore
            from bm25_index   import BM25HadithIndex
            from embed        import EmbeddingModel
            from hybrid_search import reciprocal_rank_fusion

            self._rrf = reciprocal_rank_fusion

            # Reuse the shared embed model if provided; otherwise create one
            self._embed = embed_model if embed_model is not None else EmbeddingModel()

            self._vs = VectorStore(
                persist_directory=_QURAN_VECTOR_PATH,
                collection_name=_QURAN_COLLECTION,
            )
            count = self._vs.get_collection_count()
            log.info("[QuranSearch] ChromaDB quran_ayahs: %d docs", count)

            self._bm25 = BM25HadithIndex(
                self._vs,
                cache_dir=_QURAN_VECTOR_PATH,
                cache_file=_BM25_CACHE_FILE,
            )
            self._bm25._ensure_built()
            log.info("[QuranSearch] BM25 quran index: %d docs", len(self._bm25._docs))

            self.available = True
            log.info("[QuranSearch] ✅ Ready.")
        except Exception as exc:
            log.warning(
                "[QuranSearch] Failed to load (%s). Quran search disabled.", exc
            )

    # ── Public interface ──────────────────────────────────────────────────────

    def search(self, query: str, limit: int = _DEFAULT_LIMIT) -> list:
        """
        Hybrid Quran search. Returns list of ayah dicts (empty list on error).

        Args:
            query: Raw search string (Bangla, English, or chapter:verse ref)
            limit: Maximum number of results

        Returns:
            List of dicts with verse_key, chapter, verse, surah_name, arabic,
            bangla, english, attribution, source, category.
        """
        if not self.available:
            return []

        try:
            return self._search_impl(query, limit)
        except Exception as exc:
            log.warning("[QuranSearch] Search error (%s), returning []", exc)
            return []

    # ── Implementation ────────────────────────────────────────────────────────

    def _search_impl(self, query: str, limit: int) -> list:
        # 1. Direct verse reference shortcut
        ref = parse_verse_reference(query)
        if ref:
            results = self._verse_reference_lookup(ref)
            return results[:limit]

        # 2. Embed query
        try:
            emb = self._embed.embed_texts([f"query: {query}"])
        except Exception as exc:
            log.warning("[QuranSearch] Embedding failed: %s", exc)
            emb = []

        # 3. Dense + BM25 concurrently
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            dense_fut = ex.submit(self._dense_search, query, emb, _DENSE_K)
            bm25_fut  = ex.submit(self._bm25_search,  query, _BM25_K)
            dense_res = dense_fut.result()
            bm25_res  = bm25_fut.result()

        # 4. RRF fusion
        fused = self._rrf([dense_res, bm25_res], k=60)

        # 5. Serialise
        return [_ayah_to_result(r["_meta"]) for r in fused[:limit]]

    def _dense_search(self, query: str, embeddings: list, top_k: int) -> list:
        seen: dict = {}
        col = self._vs.collection
        for emb in embeddings:
            try:
                res = col.query(query_embeddings=[emb], n_results=top_k)
                if not res["documents"] or not res["documents"][0]:
                    continue
                for i in range(len(res["documents"][0])):
                    dist = res["distances"][0][i]
                    sim  = max(0.0, (1.0 - dist) * 100.0)
                    meta = res["metadatas"][0][i]
                    cid  = res["ids"][0][i]
                    if cid not in seen or sim > seen[cid].get("similarity", 0):
                        seen[cid] = {
                            "_doc_key":  cid,
                            "_meta":     meta,
                            "similarity": round(sim, 2),
                            "_source":   "dense",
                        }
            except Exception as exc:
                log.warning("[QuranSearch] Dense search error: %s", exc)
        return sorted(seen.values(), key=lambda x: x["similarity"], reverse=True)

    def _bm25_search(self, query: str, top_k: int) -> list:
        try:
            raw = self._bm25.search(query, top_k=top_k)
        except Exception as exc:
            log.warning("[QuranSearch] BM25 error: %s", exc)
            return []
        out = []
        for r in raw:
            cid = r.get("_chroma_id", "")
            if not cid:
                continue
            # Fetch metadata for this doc from ChromaDB
            try:
                res = self._vs.collection.get(ids=[cid], include=["metadatas"])
                if not res["ids"]:
                    continue
                meta = res["metadatas"][0]
            except Exception:
                continue
            out.append({
                "_doc_key":  cid,
                "_meta":     meta,
                "similarity": 0.0,
                "bm25_score": r["bm25_score"],
                "_source":   "bm25",
            })
        return out

    def _verse_reference_lookup(self, ref: tuple[int, int]) -> list:
        """Direct lookup by chapter:verse. Returns that ayah + 2 neighbours."""
        chapter, verse = ref
        NEIGHBOURS = 2

        def _get(ch: int, vs: int) -> Optional[dict]:
            vid = f"{ch}:{vs}"
            try:
                res = self._vs.collection.get(ids=[vid], include=["metadatas"])
                if res and res["ids"]:
                    meta = res["metadatas"][0]
                    return {
                        "_doc_key":  vid,
                        "_meta":     meta,
                        "similarity": 100 if (ch == chapter and vs == verse) else 90,
                        "_source":   "ref",
                    }
            except Exception:
                pass
            return None

        target = _get(chapter, verse)
        if target is None:
            return []

        out = [target]
        for d in range(1, NEIGHBOURS + 1):
            for vs_offset in (verse - d, verse + d):
                if 1 <= vs_offset <= 300:
                    h = _get(chapter, vs_offset)
                    if h:
                        out.append(h)

        return [_ayah_to_result(r["_meta"]) for r in out]
