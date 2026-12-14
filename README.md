---
title: Hadith QA — Bangla Islamic Q&A
emoji: 🕌
colorFrom: purple
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
license: mit
---

# Bangla Hadith Retriever 🕌

A semantic search and conversational Q&A system over **35,803 hadiths** from 7 collections (Ṣaḥīḥ al-Bukhārī, Ṣaḥīḥ Muslim, Sunan Abī Dāwūd, Jāmiʿ at-Tirmidhī, Sunan an-Nasāʾī, Sunan Ibn Mājah, and Riyāḍ aṣ-Ṣāliḥīn) — supporting both Bangla and English queries.

**Live demo:** [nahinfarhan/bangla-hadith-retriver on HF Spaces](https://huggingface.co/spaces/nahinfarhan/bangla-hadith-retriver)

---

## What I Built

The goal was to build a retrieval system that can answer Islamic questions in **Bangla** — a language that is severely underrepresented in NLP. Most existing hadith search tools work only in Arabic or English. This system lets a Bengali-speaking user ask a question like *"নামাজ কীভাবে পড়তে হয়?"* and get semantically relevant hadiths back, ranked by actual meaning — not just keyword overlap.

### The Problem

Keyword search (BM25 alone) breaks down with Bangla because:
- Bangla is morphologically rich — the same root word appears in dozens of inflected forms
- Transliteration inconsistency across hadith collections
- No strong pre-trained Bangla retrieval model existed for this domain

### The Solution

A **multi-stage hybrid retrieval pipeline** combining:

1. **Query reframing** via Gemini — expands a single user query into 3 semantically varied variants to improve recall
2. **Dense retrieval** — a fine-tuned `multilingual-e5-base` model encodes both query and hadith passages into 768-dimensional vectors stored in ChromaDB
3. **BM25 retrieval** — sparse keyword matching over the same corpus using `rank_bm25`
4. **RRF fusion** — Reciprocal Rank Fusion (k=60) merges the dense and BM25 ranked lists
5. **Cross-encoder re-ranking** — `cross-encoder/ms-marco-MiniLM-L-6-v2` re-scores the fused candidates to produce the final ranked output
6. **Gemini-powered answer synthesis** — the top retrieved hadiths are passed to Gemini (`gemini-2.5-flash` via Vertex AI) as context to generate a grounded, cited answer

---

## Architecture

```
User Query (Bangla or English)
        │
        ▼
┌───────────────────┐
│  Query Reframer   │  Gemini → 3 query variants
└────────┬──────────┘
         │
    ┌────┴────┐
    ▼         ▼
┌────────┐ ┌────────┐
│ Dense  │ │  BM25  │  Per variant, top-N results each
│ Search │ │ Search │
│(ChromaDB│ │(rank_  │
│+ e5-bn)│ │ bm25)  │
└────┬───┘ └───┬────┘
     └────┬────┘
          ▼
┌──────────────────┐
│   RRF Fusion     │  score = Σ 1/(k + rank),  k=60
└────────┬─────────┘
         ▼
┌──────────────────┐
│ Cross-Encoder    │  ms-marco-MiniLM-L-6-v2
│  Re-ranking      │
└────────┬─────────┘
         ▼
┌──────────────────┐
│  Gemini Synthesis│  (optional — requires API key)
│  grounded answer │
└──────────────────┘
         ▼
    Final Results
```

---

## The Fine-tuned Model

**Model:** [`nahinfarhan/hadith-retriever-bn-v2`](https://huggingface.co/nahinfarhan/hadith-retriever-bn-v2)

- **Base:** `intfloat/multilingual-e5-base` (XLM-RoBERTa backbone)
- **Output:** 768-dimensional dense vectors, cosine similarity
- **Max tokens:** 256
- **Training loss:** `MultipleNegativesRankingLoss` (scale=20, cosine similarity)
- **Epochs:** 7
- **Training samples:** 21,389 Bangla hadith QA pairs

### Training Data Format

Each training sample is an `(anchor, positive)` pair:

| anchor | positive |
|--------|----------|
| `query: রমজান মাসে রোজা অবস্থায় সহবাস করলে কাফফারা কী?` | `passage: বর্ণিত। এক ব্যক্তি রমজান মাসে তার স্ত্রীর সাথে সহবাস করে...` |
| `query: জানাজার নামাজ পড়লে কতটুকু সওয়াব পাওয়া যায়?` | `passage: নবী (ﷺ) বললেন, তা উহুদ পাহাড় সমতুল্য...` |

The `query:` and `passage:` prefixes follow the `multilingual-e5` instruction format. At inference time, queries are prefixed with `query:` and hadith texts with `passage:`.

### Training Pairs Generation

Training pairs were generated from the raw hadith JSON files using a semi-automated pipeline:
- Extract the hadith text from each entry
- Generate a plausible question for the hadith using Gemini (`gemini-1.5-flash`)
- Store as `(question, hadith_text)` pairs in JSONL format
- Files: `data/bukhari_training_pairs.jsonl`, `data/bukhari_enhanced_pairs.jsonl`, `data/muslim_enhanced_pairs.jsonl`

---

## Data

### Hadith Corpus

**Dataset:** [`nahinfarhan/hadith-vectors-db`](https://huggingface.co/datasets/nahinfarhan/hadith-vectors-db)

The dataset contains:
- Pre-built **ChromaDB vector store** (`data/hadith_vectors/`) — 284 MB, contains the embedded vectors for all 35,803 hadiths, ready to use without re-embedding
- Raw hadith JSON files:
  - `hadiths.json` — Ṣaḥīḥ al-Bukhārī (7,457 entries)
  - `muslim_hadiths.json` — Ṣaḥīḥ Muslim (7,290 entries)
  - `abu_dawud_hadiths.json` — Sunan Abī Dāwūd (5,270 entries)
  - `tirmidhi_hadiths.json` — Jāmiʿ at-Tirmidhī (5,758 entries)
  - `nasai_hadiths.json` — Sunan an-Nasāʾī (5,656 entries)
  - `ibnmajah_hadiths.json` — Sunan Ibn Mājah (4,336 entries)
  - `nawawi_hadiths.json` — Riyāḍ aṣ-Ṣāliḥīn (42 entries)

The 35,809 JSON entries produce 35,803 indexed documents.

Each JSON entry has the structure:
```json
{
  "hadith_id": 1,
  "book": "Sahih_Bukhari",
  "text": "বর্ণনাকারীঃ আবূ হুরাইরা (রাঃ)...",
  "narrator": "আবূ হুরাইরা (রাঃ)",
  "grade": "সহিহ",
  "word_count": 87
}
```

### Downloading the Data from Hugging Face

```bash
pip install huggingface_hub

python - <<'EOF'
from huggingface_hub import snapshot_download

# Download the full vector DB + raw JSON files
snapshot_download(
    repo_id="nahinfarhan/hadith-vectors-db",
    repo_type="dataset",
    local_dir="./data"
)
EOF
```

Or with the `huggingface-cli`:
```bash
huggingface-cli download nahinfarhan/hadith-vectors-db \
    --repo-type dataset \
    --local-dir ./data
```

### Downloading the Fine-tuned Model

```bash
huggingface-cli download nahinfarhan/hadith-retriever-bn-v2 \
    --local-dir ./models/hadith-retriever-bn-v2
```

---

## UI

The app has a minimal, single-column Bangla Islamic Q&A interface built on Streamlit.

### Layout

- **No sidebar, no tabs bar.** One centred column (max-width 760 px).
- **One round theme button** (light ↔ dark) fixed at the right edge. First visit follows `prefers-color-scheme`; preference is saved in `localStorage`.
- **Two views**, switched via `st.session_state["view"]` (also reflected in `?view=`):
  1. **Chat** — Home (logo + greeting + glowing composer) → conversation with streamed Markdown answers, source hadith cards, and 👍/👎 feedback.
  2. **Hadith Books** — search bar (Enter to search), book select (7 books, Bangla names), number-jump field, infinite-scroll browse list (3 cards at a time).

### Features

| Feature | Description |
|---------|-------------|
| **Cache (⚡ দ্রুত উত্তর)** | Repeated questions are answered from a disk-backed cache (TTL 7 days). The cache is checked *before* retrieval — no Gemini call is made on a cache hit. |
| **Streaming** | Non-cached answers stream token-by-token via `st.write_stream`. Typing dots appear before the first token. |
| **Feedback** | 👍 / 👎 buttons appear under every AI answer. Votes are logged to `data/feedback/votes.jsonl`. |
| **Hadith Books** | Browse any of the 7 books in number order with infinite scroll. Search with Gemini query reframing. Jump to a specific hadith number with a 1.8 s accent-ring flash. |
| **Hadith Card** | Shows book name, hadith number, grade badge, narrator, Bangla body, English translation (if stored), and Arabic (only if actually present in the DB — it normally isn't). Footer has **কপি** (clipboard) and **AI-কে জিজ্ঞেস করুন** (opens Chat pre-filled). |

### Hidden route

Document Q&A (PDF/TXT upload) is preserved but not shown in the normal UI. Access it at `?view=docs`.

### Source files

| File | Purpose |
|------|---------|
| `app/main.py` | Orchestrator: session state, view routing, cache-first chat flow |
| `app/ui/theme.py` | CSS string builder (tokens, glow, widget overrides, both themes) |
| `app/ui/components.py` | Render helpers: logo, top bar, hadith card, source cards, feedback row |
| `app/ui/scripts.py` | Injected JS: theme toggle, copy handler, infinite-scroll sentinel, aria patches |
| `app/ui/data.py` | Browse index + page fetch (read-only, cached per book) |

---

## Running Locally

### Prerequisites

- Python 3.11+
- ~3 GB disk space (model + vector DB)
- A Google Cloud project with Vertex AI enabled and a service-account key, for Gemini query reframing and answers

### Step 1 — Clone the repo

```bash
git clone https://github.com/nahinfarhan/bangla-hadith-retriver.git
cd bangla-hadith-retriver
```

### Step 2 — Install dependencies

```bash
pip install -r requirements.txt
```

### Step 3 — Download data and model from Hugging Face

```bash
pip install huggingface_hub

# Download vector DB and raw hadith JSON
huggingface-cli download nahinfarhan/hadith-vectors-db \
    --repo-type dataset \
    --local-dir ./data

# Download fine-tuned embedding model
huggingface-cli download nahinfarhan/hadith-retriever-bn-v2 \
    --local-dir ./models/hadith-retriever-bn-v2
```

### Step 3b — Build the Quran index (one-time, ~10 minutes)

Download all 6,236 ayahs (Arabic + Bangla + English) from the public
[fawazahmed0/quran-api](https://github.com/fawazahmed0/quran-api) (Unlicense),
then embed and index them locally:

```bash
# 1. Download editions and merge into data/quran.json (~1 MB, no API key needed)
python3 app/download_quran.py

# 2. Embed and index into ChromaDB + BM25 (uses the same embedding model)
python3 app/build_quran_db.py
```

Both scripts are **idempotent** — re-running is safe and exits immediately if the
data/index already exists. Use `--force` to rebuild from scratch.

After this your directory should look like:
```
bangla-hadith-retriver/
├── app/
├── data/
│   ├── hadith_vectors/       ← ChromaDB (pre-built)
│   ├── quran_vectors/        ← Quran ChromaDB + BM25 (built by build_quran_db.py)
│   ├── quran.json            ← Merged 6,236-ayah dataset (built by download_quran.py)
│   ├── hadiths.json
│   ├── muslim_hadiths.json
│   ├── abu_dawud_hadiths.json
│   ├── tirmidhi_hadiths.json
│   ├── nasai_hadiths.json
│   ├── ibnmajah_hadiths.json
│   └── nawawi_hadiths.json
└── models/
    └── hadith-retriever-bn-v2/
```

### Step 4 — Set up environment variables

Gemini is called through Vertex AI using Application Default Credentials. Create a `.env` file:

```env
GOOGLE_APPLICATION_CREDENTIALS=/path/to/service-account-key.json
GCP_PROJECT_ID=your-project-id
GCP_REGION=us-central1
```

### Step 5 — Run the app

```bash
streamlit run app/main.py
```

The app will be available at `http://localhost:8501`.

> **Note:** On first run the app loads the ChromaDB and the embedding model into memory (~1-2 minutes). Subsequent loads use Streamlit's `@st.cache_resource` so it stays warm.

---

## Running with Docker

If you want an environment identical to the HF Spaces deployment:

```bash
docker compose up --build
```

The app will be at `http://localhost:7860`.

> **Important:** The image contains only the app source. `data/` and `models/hadith-retriever-bn-v2/` are mounted at runtime by `docker-compose.yml`, so download them first (Step 3 above). The service-account key is mounted at `/secrets/gcp-key.json`, and `GCP_PROJECT_ID` is read from your environment or `.env`.

---

## Rebuilding the Vector Database from Scratch

If you want to re-embed all hadiths yourself rather than using the pre-built ChromaDB:

```bash
python app/build_hadith_db.py
```

The Docker `entrypoint.sh` runs this automatically on first start if `data/hadith_vectors/.build_complete` is missing.

This will:
1. Load all hadiths from the seven JSON files
2. Encode each hadith with the fine-tuned `hadith-retriever-bn-v2` model
3. Store embeddings in `data/hadith_vectors/` (ChromaDB format)

Runtime: ~10 minutes on CPU, ~2 minutes with a GPU.

---

## Key Source Files

| File | Purpose |
|------|---------|
| `app/main.py` | Streamlit app — chat and hadith-book views |
| `app/hybrid_search.py` | Full hybrid pipeline: BM25 + Dense + RRF + re-ranking |
| `app/bm25_index.py` | BM25 index over the hadith corpus (`rank_bm25`) |
| `app/reranker.py` | Cross-encoder re-ranking (`ms-marco-MiniLM-L-6-v2`) |
| `app/query_reframer.py` | Query expansion via Gemini |
| `app/hadith_chat.py` | Grounded answer synthesis via Gemini |
| `app/gemini_client.py` | Gemini client via Vertex AI (Application Default Credentials) |
| `app/embed.py` | Wrapper around the fine-tuned sentence-transformers model |
| `app/vector_store.py` | ChromaDB wrapper for document ingestion and search |
| `app/ingest.py` | PDF/TXT document ingestor for the hidden document Q&A view |
| `app/build_hadith_db.py` | Script to build the ChromaDB vector store from the raw JSON files |

---

## Live Deployment

The app is deployed on **Hugging Face Spaces** as a Docker Space:

🔗 **[nahinfarhan/bangla-hadith-retriver](https://huggingface.co/spaces/nahinfarhan/bangla-hadith-retriver)**

The deployment syncs the hadith JSON files from Hugging Face and rebuilds the vector database on deploy.

To deploy your own copy to HF Spaces:
1. Create a new Space at huggingface.co/spaces — choose **Docker** as the SDK
2. Set `GCP_PROJECT_ID` and the service-account credentials as secrets in the Space settings
3. Push this repo to the Space's git remote:

```bash
git remote add space https://huggingface.co/spaces/YOUR_USERNAME/YOUR_SPACE
git push space main
```

---

## Tech Stack

| Component | Library / Service |
|-----------|------------------|
| UI | Streamlit |
| Vector store | ChromaDB 0.4.24 |
| Embedding model | sentence-transformers + fine-tuned multilingual-e5-base |
| Sparse retrieval | rank-bm25 |
| Re-ranking | cross-encoder/ms-marco-MiniLM-L-6-v2 |
| Answer generation | Google Gemini 2.5 Flash (Vertex AI) |
| Error tracking | Sentry |
| PDF parsing | pdfplumber |
| Deployment | Docker + Hugging Face Spaces |

---

## Limitations

- The cross-encoder (`ms-marco-MiniLM-L-6-v2`) was trained on English MS MARCO data. It works reasonably well as a re-ranker but a Bangla-native cross-encoder would improve results further.
- Gemini-generated answers are only as good as the retrieved hadiths. If retrieval misses the relevant hadith, the answer will be wrong or incomplete.
- The BM25 index is rebuilt in memory on startup from the JSON files. For a production deployment, persisting the index to disk would reduce startup time.
- The system does not cover all hadith collections — the six major collections plus Riyāḍ aṣ-Ṣāliḥīn. Musnad Ahmad, Muwatta Malik and others are not included.

---

## License

MIT
