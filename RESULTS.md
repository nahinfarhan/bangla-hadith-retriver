# Rebuild Results Log

## Step 0 — Baseline

**Date:** Phase 2 start

**Commands:**
```bash
python3 -c "shelve.open → golden_results.json"
python3 -c "chromadb count + bm25 count"
```

**Outputs:**
- `baseline/golden_results.json` written (3 cached search queries, 20 results each)
- Chroma count: 35,803 ✓
- BM25 doc count: 35,803 ✓
- JSON total: 35,809 (6 Sahih Muslim records absent from Chroma — pre-existing, documented)

**Verdict: ACCEPT**

---

## Step 1 — Scaffold FastAPI, static serving, /healthz

*In progress…*
