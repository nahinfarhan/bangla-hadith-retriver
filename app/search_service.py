"""
search_service.py — SearchService
===================================
Owns all heavy state (models, indexes, caches) and exposes search() and
log_feedback().  Constructed once at process startup; all subsequent
calls are served from memory.

Pipeline (identical behaviour to main.py's _run_search):
  1. normalise_query()
  2. L1 LRU cache (in-memory, 256 entries)
  3. L2 shelve QueryCache (TTL 7 days, shared across restarts)
  4. hadith-reference shortcut (book + number → fast lookup)
  5. reframe_query() via Gemini (3 variants; fallback = [query])
  6. embed all variants in ONE batch (in-process model)
  7. dense_search + BM25 concurrently (ThreadPoolExecutor)
  8. RRF fusion (k=60)
  9. cross-encoder rerank (top-120 candidates → top-N)
 10. _select_relevant (similarity >= 40, fallback raw[:10], cap 20)
 11. serialise to lean result dicts
 12. store in L1 + L2

Query logging: bounded queue + background thread writer (never blocks).
Feedback logging: writes to data/feedback/result_votes.jsonl.
"""

import json
import logging
import os
import queue
import sys
import threading
import time
import concurrent.futures
from functools import lru_cache
from pathlib import Path
from typing import Optional

_APP_DIR = Path(__file__).parent.absolute()
_ROOT    = _APP_DIR.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

log = logging.getLogger("search_service")

# Persistent thread pool for Gemini reframing calls — shared across all
# searches so we don't pay thread-creation overhead per request.
_REFRAME_EXECUTOR = concurrent.futures.ThreadPoolExecutor(
    max_workers=2, thread_name_prefix="reframe"
)

# ── Constants ─────────────────────────────────────────────────────────────────
_DB_PATH       = str(_ROOT / "data" / "hadith_vectors")
_DENSE_K       = 100  # candidates per query variant (dense)
_BM25_K        = 100  # candidates per query variant (BM25)
_RERANK_POOL   = 200  # candidates passed through after RRF fusion (was 5 — the main bottleneck)
_SEARCH_POOL   = 200  # max results returned after relevance filter
_SIM_THRESHOLD = 0    # disabled — return everything the retriever finds, let the UI sort
_DEFAULT_LIMIT = 200

# ── DB build sentinel mtime — changes when DB is rebuilt ──────────────────────
def _db_version() -> str:
    try:
        sentinel = Path(_DB_PATH) / ".build_complete"
        return str(int(sentinel.stat().st_mtime))
    except Exception:
        return "0"


# ── Result serialisation ──────────────────────────────────────────────────────
# Import here to keep the name in module scope for caching
from utils import BOOK_DISPLAY, normalise_query, parse_hadith_reference

def _book_display(book_key: str) -> str:
    return BOOK_DISPLAY.get(book_key, book_key.replace("_", " "))

def _hadith_to_result(h: dict) -> dict:
    """Convert a retrieval result dict to the lean API card format."""
    book     = str(h.get("book", ""))
    hid      = str(h.get("hadith_id", "?"))
    display  = _book_display(book)
    chapter  = str(h.get("chapter", "")).strip()
    narrator = str(h.get("narrator", "")).strip()

    title = f"{display} {hid}"
    if chapter and chapter not in ("0", ""):
        title += f" — {chapter}"

    return {
        "id":       f"{book}_{hid}",
        "title":    title,
        "source":   f"Hadith · {display} {hid}",
        "category": "hadith",
        "author":   narrator if narrator else display,
        "era":      "",
        "excerpt":  h.get("text", ""),
        "url":      "404.html",
    }


# ── Relevance filter (identical to main.py's _select_relevant) ────────────────
def _select_relevant(raw: list) -> list:
    relevant = [h for h in raw if h.get("similarity", 0) >= _SIM_THRESHOLD]
    if not relevant:
        relevant = raw[:10]
    return relevant[:_SEARCH_POOL]


class SearchService:
    """
    Fully loaded search service. Create once at startup; thread-safe for
    concurrent read calls (all state is read-only after __init__).
    """

    def __init__(self):
        self._db_version = _db_version()
        log.info("[SearchService] Loading components…")

        # ── Embedding model ────────────────────────────────────────────────
        from embed import EmbeddingModel
        self._embed = EmbeddingModel()

        # ── Chroma ────────────────────────────────────────────────────────
        import chromadb
        from vector_store import VectorStore
        self._vector_store = VectorStore(persist_directory=_DB_PATH)
        log.info(f"[SearchService] Chroma: {self._vector_store.get_collection_count()} docs")

        # ── BM25 (loads from pickle in ~1 s) ──────────────────────────────
        from bm25_index import BM25HadithIndex
        self._bm25 = BM25HadithIndex(self._vector_store, cache_dir=_DB_PATH)
        self._bm25._ensure_built()
        log.info(f"[SearchService] BM25: {len(self._bm25._docs)} docs")

        # ── Cross-encoder reranker ─────────────────────────────────────────
        # The reranker (CrossEncoder) uses PyTorch models that segfault in
        # Python 3.13's free-threaded build. Skip it on Python 3.13;
        # Docker uses Python 3.11 where it loads fine.
        from embed import _IS_FREE_THREADED
        from reranker import CrossEncoderReranker
        if not _IS_FREE_THREADED:
            try:
                self._reranker = CrossEncoderReranker()
                self._reranker._ensure_loaded()
            except Exception as exc:
                log.warning(f"[SearchService] Reranker failed to load ({exc}), running without")
                self._reranker = None
        else:
            log.info("[SearchService] Python 3.13 detected — skipping reranker (loads in Docker/3.11)")
            self._reranker = None

        # Serialize reranker calls — it runs on CPU and concurrent scoring
        # causes all requests to slow down proportionally. Sequential is faster.
        self._reranker_lock = threading.Lock()

        # ── SearchEngine (wraps Chroma + embed for dense search) ───────────
        from search import SearchEngine
        self._engine = SearchEngine(self._vector_store, self._embed)

        # ── Metadata map (preloaded for zero per-result DB round trips) ────
        self._meta_map = self._build_metadata_map()
        log.info(f"[SearchService] Metadata map: {len(self._meta_map)} entries")

        # ── Query cache (L2 shelve) ────────────────────────────────────────
        from query_cache import QueryCache
        self._qcache = QueryCache()

        # ── Query log (async background writer) ────────────────────────────
        from query_logger import init_log_db, prune_old_logs
        init_log_db()
        prune_old_logs(days=90)
        self._log_queue: queue.Queue = queue.Queue(maxsize=1000)
        self._log_thread = threading.Thread(
            target=self._log_writer, daemon=True, name="query-log"
        )
        self._log_thread.start()

        # ── Feedback log ───────────────────────────────────────────────────
        self._feedback_path = _ROOT / "data" / "feedback" / "result_votes.jsonl"
        self._feedback_path.parent.mkdir(parents=True, exist_ok=True)
        self._feedback_lock = threading.Lock()

        # ── Warm up with cached queries ────────────────────────────────────
        self._warm_up()

        # ── Quran search service (optional — graceful fail if index missing) ─
        from quran_search_service import QuranSearchService
        self._quran = QuranSearchService(embed_model=self._embed)
        if self._quran.available:
            log.info("[SearchService] Quran search ready.")
        else:
            log.warning("[SearchService] Quran search unavailable (index not built).")

        log.info("[SearchService] ✅ Ready.")

    # ── Metadata map ─────────────────────────────────────────────────────────

    def _build_metadata_map(self) -> dict:
        BATCH = 5000
        offset = 0
        total  = self._vector_store.get_collection_count()
        result = {}
        while offset < total:
            batch = self._vector_store.collection.get(
                limit=BATCH, offset=offset, include=["metadatas"]
            )
            for cid, meta in zip(batch["ids"], batch["metadatas"]):
                result[cid] = meta
            offset += BATCH
        return result

    # ── Warm-up ───────────────────────────────────────────────────────────────

    def _warm_up(self):
        """Run a few searches to warm the LRU and JIT."""
        warm_queries = ["namaz", "roza", "জুমার দিন"]
        for q in warm_queries:
            try:
                self._warm_search(q)
                log.info(f"[SearchService] Warmed: {q!r}")
            except Exception as exc:
                log.warning(f"[SearchService] Warm-up failed for {q!r}: {exc}")

    def _warm_search(self, query: str) -> None:
        """Warm-up search that skips Gemini reframing to avoid blocking threads."""
        q_norm = normalise_query(query)
        if not q_norm:
            return
        try:
            emb = self._embed.embed_query(query)
            self._dense_search([query], [emb], top_k=5)
            self._bm25_search([query], top_k=5)
        except Exception:
            pass

    # ── Core search ───────────────────────────────────────────────────────────

    def search(self, query: str, limit: int = _DEFAULT_LIMIT) -> list:
        """
        Full hybrid search pipeline. Returns list of lean result dicts.
        Thread-safe; uses an internal LRU for in-process caching.
        """
        q_norm = normalise_query(query)
        if not q_norm:
            return []

        # L1: LRU (functools.lru_cache on a helper method, keyed by q_norm)
        cached_l1 = self._l1_get(q_norm)
        if cached_l1 is not None:
            return cached_l1[:limit]

        # L2: shelve cache
        cache_key = f"search1::{self._db_version}::{q_norm}"
        try:
            hit = self._qcache.get(cache_key)
            if hit:
                raw_sources = hit[1]  # (answer, sources) tuple — sources are our results
                # Sources may be raw hadith dicts (from old app) or already-serialised
                # card dicts (from new app). Detect by checking for 'category' field.
                if raw_sources and "category" in raw_sources[0]:
                    results = raw_sources  # already in card format
                else:
                    results = [_hadith_to_result(h) for h in raw_sources]
                self._l1_put(q_norm, results)
                return results[:limit]
        except Exception:
            pass

        # Full pipeline
        results = self._run_pipeline(q_norm, query)
        serialised = [_hadith_to_result(h) for h in results]

        # Store in L2 (async)
        def _store():
            try:
                self._qcache.set(cache_key, "results", serialised)
            except Exception as exc:
                log.debug(f"Cache write failed: {exc}")
        threading.Thread(target=_store, daemon=True).start()

        # Store in L1
        self._l1_put(q_norm, serialised)

        # Log query async
        ids = [r["id"] for r in serialised]
        self._log_queue.put_nowait({
            "query": q_norm,
            "hadith_ids": ids,
            "latency_ms": 0,  # filled by server.py if needed
        })

        return serialised[:limit]

    def _run_pipeline(self, q_norm: str, original_query: str) -> list:
        """Execute the full retrieval pipeline and return raw result dicts."""
        t0 = time.perf_counter()

        # Step 4: hadith reference shortcut
        ref = parse_hadith_reference(q_norm)
        if ref:
            raw = self._hadith_reference_context(ref)
            if raw:
                log.debug(f"Reference shortcut: {ref} → {len(raw)} results ({(time.perf_counter()-t0)*1000:.0f}ms)")
                return _select_relevant(raw)

        # Step 5: query reframing (runs concurrently with embedding below)
        from query_reframer import reframe_query
        _reframe_fut = _REFRAME_EXECUTOR.submit(reframe_query, original_query)

        # Step 6: embed original query immediately (don't wait for Gemini)
        t_embed = time.perf_counter()
        try:
            base_embedding = self._embed.embed_texts([f"query: {original_query}"])
        except Exception as exc:
            log.warning(f"Embedding failed: {exc}")
            base_embedding = []
        log.info(f"  embed: {(time.perf_counter()-t_embed)*1000:.0f}ms")

        # Collect reframing result — wait up to 5s AFTER embedding finishes.
        # This gives Gemini the best chance to respond while still bounding
        # total wait time (embed ~200ms + 5s = ~5.2s max for reframing).
        t_reframe_wait = time.perf_counter()
        try:
            variants = _reframe_fut.result(timeout=0)
            if not variants:
                variants = [original_query]
            log.info(f"  reframe OK in {(time.perf_counter()-t_reframe_wait)*1000:.0f}ms waited: {variants}")
        except Exception:
            log.info(f"  reframe timeout after {(time.perf_counter()-t_reframe_wait)*1000:.0f}ms waited")
            variants = [original_query]

        # Build final query list; embed any additional variants
        extra = [v for v in variants if v and v != original_query]
        all_queries = [original_query] + extra

        if extra and base_embedding:
            try:
                extra_embeddings = self._embed.embed_texts([f"query: {v}" for v in extra])
                embeddings = base_embedding + extra_embeddings
            except Exception:
                embeddings = base_embedding
                all_queries = [original_query]
        else:
            embeddings = base_embedding
            if not embeddings:
                log.warning("No embeddings available, skipping dense search")

        log.debug(f"Variants: {all_queries}")

        # Step 7: dense + BM25 concurrently
        t_retrieval = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            dense_fut = ex.submit(self._dense_search, all_queries, embeddings, _DENSE_K)
            bm25_fut  = ex.submit(self._bm25_search,  all_queries,              _BM25_K)
            dense_results = dense_fut.result()
            bm25_results  = bm25_fut.result()
        log.info(f"  retrieval: {(time.perf_counter()-t_retrieval)*1000:.0f}ms")

        # Step 8: RRF fusion
        from hybrid_search import reciprocal_rank_fusion
        fused = reciprocal_rank_fusion([dense_results, bm25_results], k=60)
        candidates = fused[:_RERANK_POOL]

        # Step 9: cross-encoder rerank
        # Reranker temporarily disabled — CPU inference is too slow for this
        # deployment. The reranker code is intact; re-enable by removing the
        # `if False` guard below.
        t_rerank = time.perf_counter()
        if False and self._reranker and candidates:
            try:
                with self._reranker_lock:
                    candidates = self._reranker.rerank(original_query, candidates, top_k=_DEFAULT_LIMIT)
            except Exception as exc:
                log.warning(f"Reranker failed: {exc}")
        log.info(f"  rerank: {(time.perf_counter()-t_rerank)*1000:.0f}ms ({len(candidates)} cands)")

        # Step 10: relevance filter
        result = _select_relevant(candidates)
        log.info(f"Pipeline done in {(time.perf_counter()-t0)*1000:.0f}ms — {len(result)} results for {original_query!r}")
        return result

    # ── Dense search (using pre-computed embeddings) ──────────────────────────

    def _dense_search(self, queries: list, embeddings: list, top_k: int) -> list:
        """Dense vector search with pre-computed embeddings."""
        seen: dict = {}
        col = self._vector_store.collection
        for q, emb in zip(queries, embeddings):
            try:
                res = col.query(query_embeddings=[emb], n_results=top_k)
                if not res["documents"] or not res["documents"][0]:
                    continue
                for i, doc in enumerate(res["documents"][0]):
                    dist = res["distances"][0][i]
                    sim  = max(0.0, (1.0 - dist) * 100.0)
                    meta = res["metadatas"][0][i]
                    cid  = res["ids"][0][i]
                    doc_key = f"{meta.get('book','')}_{meta.get('hadith_id','')}"
                    item = {
                        "_doc_key":  doc_key,
                        "hadith_id": meta.get("hadith_id", "?"),
                        "book":      meta.get("book", "Unknown"),
                        "narrator":  meta.get("narrator", ""),
                        "grade":     meta.get("grade", ""),
                        "chapter":   meta.get("chapter", ""),
                        "text":      doc,
                        "similarity": round(sim, 2),
                        "_source":   "dense",
                    }
                    if doc_key not in seen or sim > seen[doc_key]["similarity"]:
                        seen[doc_key] = item
            except Exception as exc:
                log.warning(f"Dense search failed for variant: {exc}")
        return sorted(seen.values(), key=lambda x: x["similarity"], reverse=True)

    # ── BM25 search ───────────────────────────────────────────────────────────

    def _bm25_search(self, queries: list, top_k: int) -> list:
        results = self._bm25.search_multi(queries, top_k=top_k)
        out = []
        for r in results:
            doc_key = f"{r['book']}_{r['hadith_id']}"
            out.append({
                "_doc_key":  doc_key,
                "hadith_id": r["hadith_id"],
                "book":      r["book"],
                "narrator":  r.get("narrator", ""),
                "grade":     r.get("grade", ""),
                "chapter":   r.get("chapter", ""),
                "text":      r["text"],
                "similarity": 0.0,
                "bm25_score": r["bm25_score"],
                "_source":   "bm25",
            })
        return out

    # ── Hadith reference lookup ───────────────────────────────────────────────

    def _hadith_reference_context(self, ref: tuple) -> list:
        """Direct lookup by book + number; returns target + 2 neighbours each side."""
        book, n = ref
        NEIGHBOURS = 2

        def _get(num: int) -> Optional[dict]:
            vec_id = f"{book}_{num}"
            try:
                res = self._vector_store.collection.get(ids=[vec_id])
                if res and res["documents"]:
                    meta = res["metadatas"][0]
                    return {
                        "hadith_id": str(num),
                        "book":      book,
                        "narrator":  meta.get("narrator", ""),
                        "grade":     meta.get("grade", ""),
                        "chapter":   meta.get("chapter", ""),
                        "text":      res["documents"][0],
                        "similarity": 100 if num == n else 90 - abs(num - n),
                    }
            except Exception:
                pass
            return None

        target = _get(n)
        if target is None:
            return []
        out = [target]
        for d in range(1, NEIGHBOURS + 1):
            for num in (n - d, n + d):
                if num > 0:
                    h = _get(num)
                    if h:
                        out.append(h)
        return out

    # ── L1 LRU cache (simple thread-safe dict with capped size) ──────────────

    def __init_lru(self):
        self.__lru: dict = {}
        self.__lru_lock = threading.Lock()
        self.__lru_max = 256

    def _l1_get(self, key: str) -> Optional[list]:
        if not hasattr(self, "__lru"):
            self.__init_lru()
        with self.__lru_lock:
            return self.__lru.get(key)

    def _l1_put(self, key: str, value: list):
        if not hasattr(self, "__lru"):
            self.__init_lru()
        with self.__lru_lock:
            if key not in self.__lru and len(self.__lru) >= self.__lru_max:
                # Evict oldest entry (insertion-order dict in Python 3.7+)
                oldest = next(iter(self.__lru))
                del self.__lru[oldest]
            self.__lru[key] = value

    # ── Query log background writer ───────────────────────────────────────────

    def _log_writer(self):
        """Background thread: drain log queue and write to SQLite."""
        from query_logger import log_qa
        while True:
            try:
                entry = self._log_queue.get(timeout=5)
                log_qa(
                    entry["query"],
                    "",   # answer field (no AI answer in this service)
                    entry.get("hadith_ids", []),
                    entry.get("latency_ms", 0),
                )
            except queue.Empty:
                continue
            except Exception as exc:
                log.debug(f"Log writer error: {exc}")

    # ── Feedback logging ──────────────────────────────────────────────────────

    def log_feedback(self, hadith_id: str, book: str, query: str, vote: str) -> None:
        """
        Append a thumbs-up/down vote for a result card to result_votes.jsonl.
        Thread-safe; never raises.
        """
        entry = {
            "ts":        int(time.time()),
            "query":     query,
            "book":      book,
            "hadith_id": hadith_id,
            "vote":      vote,
        }
        try:
            with self._feedback_lock:
                with open(self._feedback_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as exc:
            log.debug(f"Feedback write failed: {exc}")

    # ── Shutdown ──────────────────────────────────────────────────────────────

    def search_quran(self, query: str, limit: int = 200) -> list:
        """
        Search Quran ayahs. Returns [] if Quran index is not built.
        Thread-safe; never raises.
        """
        try:
            return self._quran.search(query, limit=limit)
        except Exception as exc:
            log.warning("[SearchService] Quran search error: %s", exc)
            return []

    def search_with_quran(self, query: str, limit: int = _DEFAULT_LIMIT) -> dict:
        """
        Run hadith search + quran search concurrently.
        Returns {"results": [...], "quran_results": [...]}.
        """
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            hadith_fut = ex.submit(self.search, query, limit)
            quran_fut  = ex.submit(self.search_quran, query, 200)
            hadith_res = hadith_fut.result()
            quran_res  = quran_fut.result()
        return {"results": hadith_res, "quran_results": quran_res}

    def close(self):
        pass
