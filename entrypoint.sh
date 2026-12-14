#!/bin/sh
# entrypoint.sh
# Builds the hadith vector database and Quran vector database on the very first
# container start, then launches the FastAPI server via uvicorn.
# On subsequent starts the sentinel files exist, so the builds are skipped.

set -e

echo "=== IslamicAsk API ==="

# Build hadith DB only if not already done
if [ ! -f "data/hadith_vectors/.build_complete" ]; then
    echo "⏳ First run: building hadith vector database from JSON …"
    python3 app/build_hadith_db.py
else
    echo "✅ Hadith database already built — skipping rebuild."
fi

# Build Quran DB only if not already done
if [ ! -f "data/quran_vectors/.build_complete" ]; then
    echo "⏳ Building Quran vector database …"
    if [ -f "data/quran.json" ]; then
        python3 app/build_quran_db.py
    else
        echo "⚠️  data/quran.json not found — downloading Quran data first …"
        python3 app/download_quran.py && python3 app/build_quran_db.py
    fi
else
    echo "✅ Quran database already built — skipping rebuild."
fi

echo "🚀 Starting uvicorn …"
exec uvicorn app.server:app \
    --host 0.0.0.0 \
    --port 7860 \
    --workers 1 \
    --timeout-keep-alive 75
