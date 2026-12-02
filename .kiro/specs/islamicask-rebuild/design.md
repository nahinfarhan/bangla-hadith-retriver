# IslamicAsk Rebuild — Design

## Architecture

```
Browser ──HTTP──► uvicorn (Python 3.11, single process, all state resident)
                    │
                    ├─ GET /                   ─┐
                    ├─ GET /*.html               │  StaticFiles mount
                    ├─ GET /css/*               │  → html_claude/
                    ├─ GET /js/*                │  gzip, immutable headers
                    ├─ GET /images/*           ─┘
                    │
                    ├─ GET /api/search?q=&limit= → SearchService.search()
                    │
                    └─ GET /healthz             → readiness probe

SearchService (singleton, fully loaded before first request)
  ┌─ startup ──────────────────────────────────────────────────────────────┐
  │  1. Load SentenceTransformer(models/hadith-retriever-bn-v2) in-process │
  │  2. chromadb.PersistentClient(data/hadith_vectors) singleton           │
  │  3. BM25HadithIndex(vector_store, cache_dir) — load pickle (~1 s)      │
  │  4. CrossEncoderReranker() — load BAAI/bge-reranker-v2-m3 from HF cache│
  │  5. Build metadata map: {ChromaID → {book, hadith_id, narrator, ...}}  │
  │     (in-memory dict, no per-result DB round trips)                     │
  │  6. QueryCache + init query logger DB + warm up (3 queries)            │
  └────────────────────────────────────────────────────────────────────────┘

  search(query, limit=40):
    1. normalise_query() — NFC, trim, collapse spaces, map Bangla digits
    2. L1 LRU cache (functools.lru_cache, 256 entries) ──hit──► return
    3. L2 QueryCache (shelve, TTL=7d) ──hit──► fill L1, return
    4. hadith_reference_parser() ──match──► fast path (get_hadith_by_number)
    5. reframe_query() [Gemini, timeout=15s] ──fallback: [query]──
    6. embed_texts([query] + variants, batch=all) [in-process, 1 call]
    7. concurrent:
       ├─ dense_search per variant (Chroma, top-30 each)
       └─ bm25_search_multi(variants, top-30)
    8. RRF fusion (k=60)
    9. cross_encoder_rerank(query, candidates[:120], top_k=limit)
   10. _select_relevant(results) — similarity >= 40 || top-10 fallback
   11. serialise lean JSON (only fields the card needs)
   12. store in L1 + L2 (async, non-blocking)
    ↓
   QueryLogger (async background writer, bounded queue=1000)
    └─ sqlite WAL mode, never blocks the response path
```

## Directory Layout (after rebuild)

```
vectorqa-app/                  ← git root (working branch: rebuild/fastapi)
├── app/
│   ├── server.py              NEW  FastAPI app + static serving + /api/search + /healthz
│   ├── search_service.py      NEW  SearchService class
│   ├── utils.py               NEW  normalise_query(), _is_bangla(), book display names
│   ├── hybrid_search.py       KEEP (unchanged)
│   ├── embed.py               MODIFY (replace subprocess with in-process ST model)
│   ├── embed_server.py        KEEP  (unused at runtime; keep for reference/CI)
│   ├── bm25_index.py          KEEP (unchanged)
│   ├── reranker.py            KEEP (unchanged)
│   ├── vector_store.py        MODIFY (replace sklearn cosine_similarity with numpy)
│   ├── search.py              MODIFY (replace sklearn cosine_similarity with numpy)
│   ├── query_cache.py         KEEP (unchanged)
│   ├── query_logger.py        KEEP (unchanged)
│   ├── query_reframer.py      KEEP (unchanged)
│   ├── gemini_client.py       MODIFY (remove stream_gemini)
│   ├── build_hadith_db.py     KEEP (unchanged)
│   ├── sentry_init.py         KEEP (unchanged, optional)
│   ├── ingest.py              DELETE
│   ├── tfidf_scorer.py        DELETE
│   ├── feedback.py            DELETE
│   ├── hadith_chat.py         DELETE
│   ├── main.py                DELETE
│   └── ui/                    DELETE (entire directory)
├── html_claude/               SERVE as static root
│   ├── index.html             MODIFY (add defer to site.js)
│   ├── browse.html            MODIFY (add defer to site.js)
│   ├── search.html            MODIFY (CSP connect-src, remove search-data.js tag, add defer)
│   ├── about.html             MODIFY (add defer to site.js)
│   ├── 404.html               MODIFY (add defer to site.js)
│   ├── css/styles.css         MODIFY (add Bengali/Arabic font fallbacks §4.2)
│   ├── js/
│   │   ├── site.js            KEEP (unchanged)
│   │   ├── search-data.js     KEEP on disk (test fixture, no longer loaded by search.html)
│   │   ├── search-logic.js    KEEP (unchanged)
│   │   └── search.js          MODIFY (fetch /api/search instead of SEARCH_RESULTS)
│   ├── images/                KEEP (unchanged)
│   ├── favicon.ico            KEEP (unchanged)
│   └── tests/
│       ├── search-logic_test.js  KEEP (unchanged — still tests search-logic.js helpers)
│       ├── pages_test.js         MODIFY (supply missing fixtures, update search.js test)
│       └── behaviour_test.js     MODIFY (mock /api/search, update search data assertions)
├── data/                      KEEP (never touched)
├── models/                    KEEP (never touched)
├── Dockerfile                 MODIFY (CMD, healthcheck, remove streamlit lines)
├── entrypoint.sh              MODIFY (CMD to uvicorn)
├── docker-compose.yml         MODIFY (volumes, healthcheck)
├── .github/workflows/deploy.yml  MODIFY (healthcheck URL)
├── requirements-docker.txt    MODIFY (remove streamlit+pdfplumber+tiktoken, add fastapi+uvicorn+pydantic)
├── requirements.txt           MODIFY (cleanup, align with docker version)
├── .streamlit/                DELETE
├── scripts/inject_ga4.py      DELETE
├── baseline/                  NEW  Phase 0 benchmark data
│   └── golden_results.json
└── RESULTS.md                 NEW  per-step evidence log
```

## Request Lifecycle — API Search

```
Client:        GET /api/search?q=রোজার+ফজিলত&limit=40
                                 │
server.py:     validate (len, limit range)
                                 │
search_service.SearchService.search(q="রোজার ফজিলত", limit=40)
                                 │
utils.normalise_query()          q_norm = "রোজার ফজিলত"
                                 │
L1 LRU hit? ─────────────────── YES ──► serialise ──► {"query":…, "total":…, "results":[…]}
                │ NO
L2 shelve hit?  key="search1::{mtime}::রোজার ফজিলত"
                │ YES ──► fill L1 ──► return
                │ NO
hadith_ref_parse("রোজার ফজিলত") ─── no match
                │
reframe_query("রোজার ফজিলত")   → ["pattern1", "pattern2", "pattern3"]
                │                  (or fallback to ["রোজার ফজিলত"])
                │
embed_texts(["রোজার ফজিলত", "pattern1", "pattern2", "pattern3"])
                │                  one SentenceTransformer.encode() call, batch=4
                │
concurrent:
  dense_search([v1, v2, v3, v4], top_k=30 each)
  bm25.search_multi([v1, v2, v3, v4], top_k=30)
                │
reciprocal_rank_fusion([dense_results, bm25_results], k=60)
                │  → fused (sorted by RRF score)
                │
reranker.rerank(q, fused[:120], top_k=40)
                │
_select_relevant(results)
                │
serialise_results(results) → list of lean dicts
                │
store_cache(L1 + L2 async)
                │
query_log_queue.put_nowait({...})   (non-blocking)
                │
return 200 {"query":…, "total":…, "results":[…]}
```

## Data-Access Strategy

### 1. Metadata map (startup)
Load all 35,803 Chroma records' metadatas into a dict at startup:
```python
metadata_map: dict[str, dict] = {
    "Sahih_Bukhari_1": {"book": "Sahih_Bukhari", "hadith_id": "1", "narrator": "...", ...},
    ...
}
```
Size: ~35k × ~200 bytes ≈ 7 MB. Eliminates all per-result Chroma round trips.

### 2. In-process embedding model
Replace `embed.py`'s subprocess protocol with direct `SentenceTransformer.encode()`.
The fine-tuned model (`models/hadith-retriever-bn-v2`) is loaded once at startup.
All variants are embedded in a single `encode(texts, batch_size=32)` call.

### 3. BM25 pickle
Already loads from `bm25_cache.pkl` in ~1 s. No change needed.

### 4. Cross-encoder reranker
`CrossEncoderReranker` loads `BAAI/bge-reranker-v2-m3` from HF cache (~2 s).
No change to `reranker.py`.

### 5. Chroma singleton
One `chromadb.PersistentClient` per process. Already handled by `VectorStore.__init__`.
The `SearchService` creates it at startup; `HybridHadithSearch._init_components()` is called eagerly (not lazily) during service startup.

### 6. Query/result caching
- L1: `functools.lru_cache(maxsize=256)` on the normalised query string (in-memory, instant).
- L2: existing `QueryCache` (shelve). Cache key format `"search1::{db_mtime}::{q_norm}"` exactly as the current app — existing entries remain valid.
- Cache writes are fire-and-forget (posted to an `asyncio.Queue` and drained by a background coroutine).

### 7. Query logging
- `asyncio.Queue(maxsize=1000)` as a bounded buffer.
- Background coroutine drains the queue and writes to SQLite using `query_logger.log_qa()`.
- If the queue is full (back-pressure under extreme load) `put_nowait` is caught silently — logging is best-effort.
- SQLite WAL mode (already set by `_connect()`).

## Frontend Changes

### `search.js` modification
The file replaces `SEARCH_RESULTS` from `search-data.js` with a fetch against `/api/search`.
The filter chips, paging, highlighting, and URL sync logic all stay in the browser unchanged.

**Key change**: `showNewSearch()` becomes async and fires a fetch on query change:
```javascript
async function showNewSearch() {
  if (currentQuery === lastFetched.query) {
    // re-filter from cached pool for category changes
    updateFromPool();
    return;
  }
  // show loading state
  resultsList.replaceChildren();
  resultCount.textContent = '';
  noResults.hidden = true;
  
  const data = await fetchResults(currentQuery, 40);
  resultPool = data.results;      // full pool of up to 40 results
  lastFetched = { query: currentQuery };
  
  updateFromPool();  // apply category filter, counts, paging etc.
}

function updateFromPool() {
  matches = filterResults(resultPool, currentQuery, currentCategory);
  pagesShown = 1;
  resultsList.replaceChildren();
  showMoreCards();
  updateFilterChips();
  updateFilterCounts();  // counts from resultPool, not SEARCH_RESULTS
  showCountLabel();
  ...
}
```

**Category chip counts** are computed from `resultPool` (the full 40-result pool) across all categories, using `countByTradition(resultPool, currentQuery)`. Since all results are `category: "hadith"`, non-hadith chips show `(0)`.

**`search-data.js`** is no longer loaded by `search.html`. The file stays on disk for `pages_test.js` fixture compatibility.

### Font fallbacks (§4.2)
In `css/styles.css`, append Bengali/Arabic fallbacks to font stacks only (after primary fonts, before generic):
```css
/* Before: */
font-family: 'Cormorant Garamond', Georgia, serif;
/* After: */
font-family: 'Cormorant Garamond', 'Noto Serif Bengali', Georgia, serif;

/* Before: */
font-family: 'Inter', system-ui, sans-serif;
/* After: */
font-family: 'Inter', 'Hind Siliguri', system-ui, sans-serif;
```
Add a Google Fonts preload link for the fallback fonts to `search.html` only (the page that shows Bangla text). These fonts are already loaded via the existing `site.js` once a Bangla character is encountered — but adding them explicitly ensures no FOUT.

### CSP change
`search.html` only: `connect-src 'none'` → `connect-src 'self'`.
All other pages keep `connect-src 'none'`.

## Book Display Names

```python
BOOK_DISPLAY = {
    "Sahih_Bukhari":    "সহীহ বুখারী",
    "Sahih_Muslim":     "সহীহ মুসলিম",
    "Jami_at_Tirmidhi": "জামে আত-তিরমিযী",
    "Sunan_Abu_Dawud":  "সুনান আবু দাউদ",
    "Sunan_Ibn_Majah":  "সুনান ইবনে মাজাহ",
    "Sunan_an_Nasai":   "সুনান আন-নাসায়ী",
    "Riyadus_Saliheen": "রিয়াদুস সালিহীন",   # matches Chroma's actual key
}
```

## Result Card Field Mapping

```python
def hadith_to_card(h: dict) -> dict:
    book     = h["book"]                    # e.g. "Sahih_Bukhari"
    hid      = h["hadith_id"]              # e.g. "1" or "intro-5"
    display  = BOOK_DISPLAY.get(book, book.replace("_", " "))
    chapter  = h.get("chapter", "")
    narrator = h.get("narrator", "")

    title  = f"{display} {hid}"
    if chapter and chapter != "0":
        title += f" — {chapter}"          # only if chapter is meaningful

    return {
        "id":       f"{book}_{hid}",
        "title":    title,
        "source":   f"Hadith · {display} {hid}",
        "category": "hadith",
        "author":   narrator if narrator else display,
        "era":      "",                    # no era data in source
        "excerpt":  h.get("text", ""),
        "url":      "404.html",
    }
```

## Highlighting Extension (§4.2)

The `splitForHighlight` function in `search-logic.js` matches the full query string.
The brief additionally requires highlighting each whitespace-separated token of ≥ 2 chars.

Implementation in `search.js` (not `search-logic.js`, to keep the pure-logic module unchanged):
```javascript
function getHighlightTerms(query) {
  const terms = new Set();
  if (query.trim()) terms.add(query.trim());
  query.trim().split(/\s+/).forEach(t => { if (t.length >= 2) terms.add(t); });
  return Array.from(terms);
}
```
Then `showHighlighted` applies each term in turn (longest first to avoid double-marking).

## Optimisation List

| Optimisation | Expected gain | Metric |
|---|---|---|
| In-process embedding (remove subprocess) | Removes 2× IPC serialisation per batch | Embed stage: -50-100 ms |
| Load all models at startup (not lazily) | Removes cold-start lag from first request | Cold-start: +20 s but p1 request is not slow |
| Metadata map (preloaded dict) | Removes N Chroma point lookups per result | Serialise stage: -10-50 ms |
| L1 LRU cache | Instant repeat queries (same process) | Warm cache p95: < 1 ms |
| L2 shelve cache (existing) | Avoids reframing + retrieval | Uncached→cached: drops from 2-5 s to < 30 ms |
| Concurrent dense+BM25 | Hides BM25 latency behind dense | Total: saves ~20 ms |
| Batch embedding (all variants at once) | 1 model call vs 3-4 sequential calls | Embed: -50 ms |
| Async query logging (queue) | Never blocks response | Logging: 0 ms on response path |
| gzip static files | Reduces transfer size | TTFB: -10 ms on slow connections |
| `Cache-Control: immutable` for hashed assets | Eliminates repeat requests for CSS/JS | Subsequent page loads: 0 ms for assets |
| uvicorn `--workers 1` | Avoid OOM (models ~4 GB combined) | Stability: avoids crashes |
| torch thread pinning | Reduces CPU contention | Rerank: -20% under concurrent load |

## Deployment Changes

```dockerfile
# Dockerfile (key changes)
# REMOVE:
COPY .streamlit/ ./.streamlit/
RUN python /tmp/inject_ga4.py && rm /tmp/inject_ga4.py

# CHANGE CMD:
CMD ["uvicorn", "app.server:app", \
     "--host", "0.0.0.0", "--port", "7860", \
     "--workers", "1", "--timeout-keep-alive", "75"]

# CHANGE HEALTHCHECK:
HEALTHCHECK --interval=30s --timeout=10s --retries=5 --start-period=120s \
    CMD curl -f http://localhost:7860/healthz || exit 1
```

```sh
# entrypoint.sh (key change)
exec uvicorn app.server:app \
    --host 0.0.0.0 --port 7860 \
    --workers 1 --timeout-keep-alive 75
```

## Security Considerations

- All dynamic text from the API is returned as plain JSON strings — the browser renders it via `element.textContent` (never `innerHTML`), so XSS via API response is not possible.
- Input validated in `app/server.py`: `len(q) > 300` → 400; `q.strip() == ""` → 400.
- CSP on `search.html`: `connect-src 'self'` limits API calls to same origin only.
- No secrets in the Docker image: `gemini_auth.json` is git-ignored, mounted at runtime.
- Rate limiting: FastAPI has no built-in rate limit, but the query cache (L1+L2) absorbs repeat queries. For the initial deploy, the existing approach (no explicit rate limit) is preserved; a TODO comment will be added.
- Parameterised SQLite (already the case in `query_logger.py`).
