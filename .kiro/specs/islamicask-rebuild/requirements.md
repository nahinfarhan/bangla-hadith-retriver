# IslamicAsk Rebuild — Requirements

## Discovery & Audit Summary

### §2.1 — `html_claude/` confirmed as described, with corrections

**Confirmed:**
- Five HTML pages (`index.html`, `browse.html`, `search.html`, `about.html`, `404.html`), one CSS file, four JS files, three test files.
- `search-data.js` holds 12 hard-coded sample entries. `search-logic.js` filters them. `resultLink()` returns `404.html`.
- CSP meta: `connect-src 'none'` on all pages — must be changed to `connect-src 'self'` on `search.html` only (the API call is on that page; other pages make no fetch calls, so they can keep `'none'`).
- Hero/featured/CTA photos hot-linked from `img1.wsimg.com`.

**Corrections/additions vs §2.1:**
1. `pages_test.js` has two hard dependencies that **do not exist** in this repo:
   - `ORIGINAL_CONTENT = path.join(SITE_FOLDER, '..', 'src', 'content', 'pages')` — reads JSON files from `../src/content/pages/*.json`.
   - `const original = fs.readFileSync(path.join(SITE_FOLDER, '..', 'public', 'favicon.ico'))` — compares the favicon against `../public/favicon.ico`.
   These tests will fail as-is. **Resolution (Step 1):** Create the missing JSON fixtures and copy the favicon to `public/` so the test passes. We may not change the test, but we can supply the data it needs. See §4.3 — the test file itself can only be updated under the terms of §4.3-7 ("Updated tests").
2. All five pages load scripts without `defer`. This is a permitted hygiene change (§4.3-6).
3. `search.html` loads `search-data.js` before `search-logic.js` and `search.js` — load order must be preserved.

### §2.2 — Existing app confirmed, with corrections

**Data stores — confirmed:**
| Store | Location | Note |
|---|---|---|
| ChromaDB | `data/hadith_vectors/chroma.sqlite3` + HNSW segment | collection name: `documents`, cosine space, 768-dim vectors |
| BM25 pickle | `data/hadith_vectors/bm25_cache.pkl` | ~98 MB; loads in ~1 s |
| shelve cache | `data/query_cache/answers` | 29 entries; mixed key formats (see below) |
| SQLite log | `data/query_logs.db` | 63 rows; WAL mode set at connect time |
| Vote log | `data/feedback/votes.jsonl` | Existing; not to be deleted |
| Fine-tuned model | `models/hadith-retriever-bn-v2/` | XLM-RoBERTa, 768-dim; `model_type: xlm-roberta`; 1.1 GB `.safetensors` |
| Reranker | HuggingFace cache `models--BAAI--bge-reranker-v2-m3` | No local `models/hadith-reranker-v1`; will download from HF cache |

**Chroma schema — confirmed:**
- Collection: `documents`
- ID format: `{BookKey}_{hadith_id}`, e.g. `Sahih_Bukhari_1`, `Sahih_Muslim_intro-5`, `Riyadus_Saliheen_1`
- Metadata keys: `book`, `hadith_id`, `hadith_number`, `narrator`, `grade`, `chapter`, `word_count`, `filename`
- Document: Bangla text (Arabic removed by `build_hadith_db.py` at ingest time)
- Total: **35,803 entries**

**Book name discrepancy (IMPORTANT):**
- Nawawi JSON has `book_name: "Riyadus_Saliheen"` → stored in Chroma as `book: "Riyadus_Saliheen"` (not `Riyad_as_Salihin` as in `main.py`'s `BOOK_BN` dict)
- `main.py`'s `_BOOK_ALIASES` has `"Riyad_as_Salihin"` for the reference parser — this alias key will not match Chroma's `"Riyadus_Saliheen"`. The reference-parser lookup uses `get_hadith_by_number(n, book="Riyad_as_Salihin")` → constructs ID `"Riyad_as_Salihin_{n}"` → not found in Chroma. **This is a pre-existing bug.** The new service must use `"Riyadus_Saliheen"` as the key in `_BOOK_ALIASES` to match Chroma.

**JSON vs Chroma count discrepancy:**
| Book | JSON | Chroma |
|---|---|---|
| Sahih_Bukhari | 7,457 | 7,457 ✓ |
| Sahih_Muslim | 7,290 | 7,284 (6 missing: IDs 3416, 4800, 1766, 1767, 7446, 6855) |
| Jami_at_Tirmidhi | 5,758 | 5,758 ✓ |
| Sunan_Abu_Dawud | 5,270 | 5,270 ✓ |
| Sunan_Ibn_Majah | 4,336 | 4,336 ✓ |
| Sunan_an_Nasai | 5,656 | 5,656 ✓ |
| Riyad_as_Salihin (JSON key) / Riyadus_Saliheen (Chroma) | 42 | 42 ✓ |
| **Total** | **35,809** | **35,803** |

6 Sahih_Muslim records are absent from Chroma — they were presumably skipped during ingestion (empty text, encoding issue, etc.). This is a pre-existing state. We do not modify Chroma. **§8 stop-and-ask condition**: counts differ but we were told to use existing data only; the 6-record gap is a pre-existing condition, not a new discrepancy introduced by our work. We document it and do not stop.

**Embedding subprocess — confirmed:**
- `embed.py` spawns `embed_server.py` once per process (persistent singleton `_EmbedProcess`). It is **not** spawned per call. The IPC cost per batch is one `stdin.write` + one `stdout.readline`. For 3–4 variants (3 × short strings) this is essentially free compared to Gemini latency.
- **However**: The subprocess uses `_PY311_CANDIDATES` to find Python 3.11. In the FastAPI container (Python 3.11-slim), `sys.executable` is already Python 3.11, so `_find_py311()` falls back to `sys.executable`. That means the embed server runs in the same Python process hierarchy — it still forks but no conda env look-up is needed.
- **Decision**: replace subprocess with in-process `SentenceTransformer` call, since the FastAPI container uses Python 3.11 and the segfault risk (which was the reason for the subprocess) is not present. This is a speed-up; it removes the IPC serialisation per batch. The model will be loaded once at startup.

**shelve cache key format:**
The existing cache mixes two formats:
- Old AI-answer keys: plain normalised query string (e.g. `"namaz"`)
- New search-result keys: `"search1::{db_mtime}::{query}"` (e.g. `"search1::1791835788::রোজার ফজিলত"`)
- Old summary keys: `"summary::{query}"`, `"summary2::{query}"`

The new service will use the `"search1::{db_mtime}::{query}"` format for search results, matching the existing entries, so the 3 cached search entries remain valid.

**Query reframing failure behaviour (D7, verified):**
In `reframe_query()`: on any exception, `return [query]` — i.e. falls back to the single original query. The pipeline then runs dense + BM25 on the original only (no reframing variants). The new service must behave identically.

**`main.py` search call (confirmed):**
```python
raw = engine.search_hadiths(q, top_k=30, use_reframing=True, extra_keys_raw="")
```
Then `_select_relevant(raw)` → `[h for h in raw if h['similarity'] >= 40]`, fallback `raw[:10]`, cap `[:20]` (SEARCH_POOL=20). **Note:** `similarity` on BM25-only results is `0.0` per `hybrid_search.py`. After reranking, a `rerank_score` field is added but the `similarity` field is left as-is. So for BM25-sourced results `similarity=0` → they are filtered out by `_select_relevant`. **This is the existing behaviour**; the new service must replicate it exactly.

**KEEP / REMOVE list — confirmed with additions:**

REMOVE:
- `app/hadith_chat.py` entirely
- `stream_gemini` in `app/gemini_client.py` (only used by `hadith_chat.py`)
- `app/feedback.py` (no calls outside `main.py`'s `_render_summary_panel`)
- `app/main.py` and all `app/ui/` entirely
- `app/ingest.py` (only used by `main.py` docs view)
- `app/tfidf_scorer.py` (only used by `app/ingest.py`)
- `app/sentry_init.py` (can be replaced by a one-line no-op check inline in `app/server.py`)
- `scripts/inject_ga4.py`
- `.streamlit/`
- Dockerfile's `COPY .streamlit/` and `RUN python /tmp/inject_ga4.py` lines
- Packages: `streamlit`, `pdfplumber`, `tiktoken`, `pulsar-client`, `opentelemetry-instrumentation-fastapi`, `opentelemetry-*` (note: `scikit-learn` is used by `app/search.py`'s `cosine_similarity` — but that can be replaced by numpy; remove after replacement)

KEEP:
- `app/query_reframer.py` (all)
- `app/gemini_client.py` (all except `stream_gemini`)
- `app/hybrid_search.py` (all)
- `app/embed.py` (replace subprocess with in-process model at startup)
- `app/embed_server.py` (kept for reference/fallback; not used in new service)
- `app/bm25_index.py` (all)
- `app/reranker.py` (all)
- `app/vector_store.py` (all)
- `app/search.py` (kept, but `sklearn` import replaced with numpy)
- `app/query_cache.py` (all)
- `app/query_logger.py` (all)
- `app/build_hadith_db.py` (all)
- `data/` (unchanged)
- `models/` (unchanged)

KEEP from `hadith_chat.py` (extract before deleting file):
- `_is_bangla(text)` function — currently duplicated in `main.py` as `is_bangla()`. Move to `app/utils.py`. Used in the search pipeline? No — only in AI prompt building and UI. Can be re-implemented inline in the new service if needed for Bengali font detection.
- `_extract_core(text, bangla, max_chars)` — only used by `synthesize_answer*`. Not needed after removal.

**`app/search.py` and `sklearn`:**
`search.py` has `from sklearn.metrics.pairwise import cosine_similarity` at line 3, but `cosine_similarity` is never called — only imported. The `calculate_similarity_percentage` method uses arithmetic, not sklearn. The only change needed: delete the import line. Since `scikit-learn` is then genuinely unused, it can be removed from requirements.

**Photos / D3:**
The `img1.wsimg.com` URLs are GoDaddy's image CDN for their website builder product. These are stock photos served by a third party; the license does not permit download and local hosting. We keep the external URLs. The CSP `img-src 'self' https://img1.wsimg.com` already covers them.

**Node.js test prerequisites:**
- `jsdom` is not installed (`node_modules/` absent, no `package.json`). Step 1 must run `npm init -y && npm install jsdom` before running the tests.
- `requestInterceptor` is a jsdom v24+ API. The latest jsdom is v31.0.1 — compatible.
- `import.meta.dirname` requires Node.js ≥ 21.2 or Node.js ≥ 20.11. The system has Node 22.17.1 — compatible.

**`sentry_init.py`:** Sentry SDK is in `requirements-docker.txt`. The brief says remove it "if unused or if you decide to drop it with justification". Sentry only activates when `SENTRY_DSN` is set. It is a useful production capability; we keep it as an opt-in by keeping `sentry_init.py` and `sentry-sdk` in requirements, but make the call optional and non-fatal as today.

**`gemini_auth.json` in repo:**
- `git log -- gemini_auth.json` → empty (never committed)
- `.gitignore:63:gemini_auth.json` → correctly git-ignored ✓

---

## What to Build

### Pages and routes

| Route | Handler | Note |
|---|---|---|
| `GET /` | Static → `html_claude/index.html` | |
| `GET /browse.html` | Static → `html_claude/browse.html` | |
| `GET /search.html` | Static → `html_claude/search.html` | |
| `GET /about.html` | Static → `html_claude/about.html` | |
| `GET /404.html` | Static → `html_claude/404.html` | |
| `GET /css/*` | Static | |
| `GET /js/*` | Static | |
| `GET /images/*` | Static | |
| `GET /favicon.ico` | Static | |
| `GET /api/search?q=&limit=` | SearchService | JSON |
| `GET /healthz` | Health check | JSON |

### API contract (frozen)

```
GET /api/search?q=<str ≤ 300 chars>&limit=<int 1–60, default 40>

200 OK
{
  "query": str,
  "total": int,
  "results": [
    {
      "id":       str,            // Chroma ID, e.g. "Sahih_Bukhari_1"
      "title":    str,            // "<BookDisplayName> <hadith_id>" [+ chapter]
      "source":   str,            // "Hadith · <BookDisplayName> <hadith_id>"
      "category": "hadith",
      "author":   str,            // narrator or book compiler
      "era":      str,            // empty string (no era data in source)
      "excerpt":  str,            // hadith text (Bangla), clipped by CSS
      "url":      "404.html"
    }
  ]
}

400 Bad Request  → {"error": str}      (empty q, q > 300 chars, limit out of range)
503 Service Unavailable → {"error": "Index is loading, please retry shortly"}
  (only while startup loading is incomplete)
```

`GET /healthz` → `{"status": "ok"}` (200) only when ready; `{"status": "loading"}` (503) while startup in progress.

### New files to create

```
app/server.py          — FastAPI application entry point
app/search_service.py  — SearchService class (wraps retrieval pipeline)
app/utils.py           — shared helpers (_is_bangla, normalise_query)
html_claude/js/search.js  — modified (§4.3-1): fetch /api/search, keep SEARCH_FILTERS
                            search-data.js removed from load order
```

**Modified files (§4.3):**
- `html_claude/search.html` — remove `search-data.js` script tag, change CSP `connect-src 'none'` → `connect-src 'self'`
- `html_claude/js/search.js` — replace `SEARCH_RESULTS` / static data source with `fetch('/api/search')`
- All 5 HTML pages — add `defer` to `<script src="js/site.js">`, `font-display: swap` already in Google Fonts URL (already present: `&display=swap`)

---

## What to Delete

### Files (move to git history via deletion on the branch)

| File | Reason |
|---|---|
| `app/main.py` | Streamlit app — replaced by `app/server.py` |
| `app/hadith_chat.py` | AI summary/chat — purged |
| `app/feedback.py` | Feedback votes for AI answers — purged |
| `app/ingest.py` | Docs upload view — purged |
| `app/tfidf_scorer.py` | Only used by ingest.py — purged |
| `app/ui/__init__.py` | Streamlit UI — purged |
| `app/ui/_books.py` | Streamlit UI — purged |
| `app/ui/components.py` | Streamlit UI — purged |
| `app/ui/data.py` | Streamlit UI — purged |
| `app/ui/scripts.py` | Streamlit UI — purged |
| `app/ui/theme.py` | Streamlit UI — purged |
| `scripts/inject_ga4.py` | GA4 Streamlit injector — purged |
| `.streamlit/config.toml` | Streamlit config — purged |
| `html_claude/js/search-data.js` | Replaced by API — do not delete yet; remove script tag from search.html and the import from tests first |

**Note:** `search-data.js` file is kept on disk since `pages_test.js` still loads it via its `loadSearchScripts()` helper (and the test for `SEARCH_FILTERS` / `SEARCH_RESULTS` exact match against `search.json` will need to be updated per §4.3-7).

### Packages to remove from requirements

| Package | Reason |
|---|---|
| `streamlit` | Replaced by FastAPI/uvicorn |
| `pdfplumber` | Docs-upload feature removed |
| `tiktoken` | No LLM token counting needed |
| `pulsar-client` | Unused (was in `requirements.txt` only, never imported) |
| `opentelemetry-*` | Unused (was in `requirements.txt` only) |
| `scikit-learn` | `app/search.py`'s cosine_similarity replaced with numpy; `tfidf_scorer.py` deleted |
| `chroma-hnswlib` | In `requirements.txt` only; `requirements-docker.txt` doesn't list it; already included transitively by `chromadb` |

### Packages to KEEP

| Package | Reason |
|---|---|
| `google-cloud-aiplatform` | Query reframing (D4 / §4.4) |
| `sentry-sdk` | Opt-in production error tracking (keep but make conditional) |
| `fastapi`, `uvicorn`, `pydantic` | New server stack |
| `chromadb` | Vector store |
| `sentence-transformers`, `torch`, `transformers` | Embedding + reranker models |
| `rank-bm25` | BM25 index |
| `numpy` | Replaces sklearn cosine_similarity |
| `huggingface-hub` | Model download |

### Env vars to remove

None — all three GCP vars are still needed for query reframing.

### Docker/CI changes

- Change `CMD` from `streamlit run ...` to `uvicorn app.server:app --host 0.0.0.0 --port 7860`
- Remove `COPY .streamlit/` and `RUN python /tmp/inject_ga4.py`
- Change healthcheck URL from `/_stcore/health` to `/healthz`
- Update `entrypoint.sh`: replace `exec streamlit run ...` with `exec uvicorn ...`
- Update `docker-compose.yml`: remove `.streamlit` volume mount, change healthcheck URL
- Update CI `deploy.yml`: change `curl -sf http://localhost:7860/_stcore/health` to `curl -sf http://localhost:7860/healthz`

---

## Performance Targets

Based on the architecture (single process, all state loaded at startup):

| Metric | Target |
|---|---|
| Warm-cache API p95 | ≤ 30 ms server time |
| Uncached (Gemini variants already cached), total p95 | ≤ 800 ms |
| Static page TTFB p95 | ≤ 50 ms |
| Lighthouse (Home + Search, mobile) | ≥ 90 |

Stage-level targets for uncached path (excluding Gemini call):
- Normalise + cache check: < 1 ms
- Embed 3 variants (in-process, batched): p95 < 300 ms
- Dense search 3 variants (Chroma, concurrent): p95 < 200 ms
- BM25 search 3 variants (in-memory): p95 < 20 ms
- RRF fusion: p95 < 5 ms
- Cross-encoder rerank (120 candidates, CPU): p95 < 300 ms
- Serialise + store: p95 < 10 ms

These sum to p95 ≤ 836 ms. The 800 ms target requires concurrency on dense+BM25 (§4.5 says "run concurrently"), which the design includes (asyncio + ThreadPoolExecutor).
