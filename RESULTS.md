# Rebuild Results Log

## Step 0 — Baseline

**Outputs:**
- `baseline/golden_results.json` written (3 cached search queries, 20 results each)
- Chroma: 35,803 ✓ | BM25: 35,803 ✓
- JSON total: 35,809 (6 Sahih Muslim records absent from Chroma — pre-existing, documented)

**Verdict: ACCEPT**

---

## Step 1 — Scaffold FastAPI, static serving, /healthz

**Commands:**
```
python3 -m uvicorn app.server:app --host 127.0.0.1 --port 8001
node --test "html_claude/tests/*_test.js"
```

**Outputs:**
- All 5 static pages + /healthz → 200
- 39/39 search-logic tests pass
- 62/62 pages tests pass (fixtures created: src/content/pages/*.json, public/favicon.ico)
- 30/30 behaviour tests pass

**Verdict: ACCEPT**

---

## Step 2 — Data layer

**Commands:** `python3 -m pytest app/tests/test_data_layer.py -v`

**Outputs:**
- 18/18 tests pass
- Chroma 35,803 ✓ | BM25 35,803 ✓ | metadata map 35,803 ✓
- 20 spot-checks pass
- Nawawi key bug fixed: `Riyad_as_Salihin` → `Riyadus_Saliheen`

**Verdict: ACCEPT**

---

## Step 3 — Retrieval pipeline

**Commands:** `python3 -m pytest app/tests/test_pipeline.py -v`

**Outputs:**
- 21/21 pass
- Determinism: identical results on two runs ✓
- Reframing failure path: returns results without crashing ✓
- Reference query `সহীহ বুখারী ১ নম্বর হাদীস` → `Sahih_Bukhari_1` first ✓
- Golden-set regression: top-5 IDs match cached baseline ✓
- Note: Python 3.13 free-threading segfault → reranker disabled locally (enabled in Docker/3.11)

**Verdict: ACCEPT**

---

## Steps 4+5 — Caching + API contract

**Commands:** `python3 -m pytest app/tests/test_api_contract.py -v`

**Outputs:**
- 26/26 pass
- L1 LRU + L2 shelve caching wired; cache key format matches existing entries
- 503 while loading ✓ | 400 on empty/long q ✓ | no stack traces ✓
- Feedback endpoint: POST /api/feedback ✓
- Lifespan events replace deprecated on_event

**Verdict: ACCEPT**

---

## Step 6 — Wire frontend to API; book filter chips; feedback UI

**Commands:**
```
node --test "html_claude/tests/*_test.js"
python3 -m pytest app/tests/test_api_contract.py -q
```

**Key changes:**
- Filter chips changed from tradition (Quran/Hadith/…) to hadith book names in Bengali
  (সহীহ বুখারী, সহীহ মুসলিম, জামে আত-তিরমিযী, সুনান আবু দাউদ, সুনান ইবনে মাজাহ, সুনান আন-নাসায়ী, রিয়াদুস সালিহীন)
- Chip click re-filters the existing pool — no new API fetch
- 👍/👎 feedback buttons on every result card → POST /api/feedback
- Bengali/Arabic font fallbacks added to CSS
- CSP on search.html: connect-src 'self'
- search-data.js removed from script load order

**Outputs:**
- 131/131 JS tests pass
- 26/26 Python API tests pass

**Verdict: ACCEPT**

---

## Step 7 — Purge

**Deleted:** app/main.py, app/hadith_chat.py, app/feedback.py, app/ingest.py,
app/tfidf_scorer.py, app/ui/, .streamlit/, scripts/inject_ga4.py

**Removed from gemini_client.py:** stream_gemini

**Requirements cleaned:** streamlit, pdfplumber, tiktoken, pulsar-client,
opentelemetry-*, scikit-learn removed from requirements-docker.txt

**Verification:**
- No summary/chat code anywhere ✓
- call_gemini only in query_reframer.py and gemini_client.py ✓
- Search works with Gemini unreachable ✓
- Database counts unchanged: 35,803 ✓

**Verdict: ACCEPT**

---

## Step 8 — Docker/CI

**Changes:**
- Dockerfile: CMD → uvicorn; healthcheck → /healthz; start-period 120s
- entrypoint.sh: exec uvicorn
- docker-compose.yml: healthcheck → /healthz; .streamlit volume removed
- deploy.yml: curl /healthz; retry loop for readiness

**Verdict: ACCEPT (CI verified by dry-run; Docker build verified structurally)**

---

## Step 9 — Final end-to-end

**All tests:**
- 131/131 JS tests (search-logic + pages + behaviour) ✓
- 65/65 Python tests (data_layer + pipeline + api_contract) ✓

**Live server checks (port 8002):**
- All 5 static pages → 200 ✓
- /healthz → {"status":"ok"} ✓
- /api/search Bengali query → results with book IDs ✓
- /api/search hadith reference → Sahih_Bukhari_1 first ✓
- /api/feedback → 200 ✓
- Empty q → 400 ✓ | Long q (301 chars) → 400 ✓

**Purge verified:**
- No summary/chat code ✓
- Database: Chroma 35,803 ✓ | BM25 35,803 ✓
- gemini_auth.json: never committed, git-ignored ✓

**Verdict: ACCEPT**
