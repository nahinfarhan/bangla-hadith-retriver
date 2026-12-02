#!/bin/sh
# entrypoint.sh
# Builds the hadith vector database on the very first container start,
# then launches the FastAPI server via uvicorn.
# On subsequent starts the sentinel file exists, so the build is skipped.

set -e

echo "=== IslamicAsk API ==="

# Build DB only if not already done
if [ ! -f "data/hadith_vectors/.build_complete" ]; then
    echo "⏳ First run: building hadith vector database from JSON …"
    python3 app/build_hadith_db.py
else
    echo "✅ Hadith database already built — skipping rebuild."
fi

echo "🚀 Starting uvicorn …"
exec uvicorn app.server:app \
    --host 0.0.0.0 \
    --port 7860 \
    --workers 1 \
    --timeout-keep-alive 75
