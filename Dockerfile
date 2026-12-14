# ─────────────────────────────────────────────────────────────────────────────
# IslamicAsk — Docker image
#
# Data (hadith_vectors/, *.json) and models/ are NOT baked in —
# they are mounted at runtime via docker-compose volumes for fast builds.
# ─────────────────────────────────────────────────────────────────────────────
FROM python:3.11-slim

# ── System deps ───────────────────────────────────────────────────────────────
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        curl \
    && rm -rf /var/lib/apt/lists/*

# ── Non-root user ─────────────────────────────────────────────────────────────
RUN useradd -m -u 1000 appuser
WORKDIR /app

# ── Python dependencies ───────────────────────────────────────────────────────
COPY requirements-docker.txt .
RUN pip install --no-cache-dir --timeout 1000 -r requirements-docker.txt

# ── Application source only (data/models mounted at runtime) ──────────────────
COPY app/ ./app/
COPY html_claude/ ./html_claude/

# ── Runtime directories ───────────────────────────────────────────────────────
RUN mkdir -p data/hadith_vectors data/vectors data/query_cache \
             data/feedback data/quran_vectors /secrets \
    && chown -R appuser:appuser /app /secrets

USER appuser

ENV GOOGLE_APPLICATION_CREDENTIALS=/secrets/gcp-key.json \
    GCP_REGION=us-central1 \
    PYTHONUNBUFFERED=1

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=10s --retries=5 --start-period=120s \
    CMD curl -f http://localhost:7860/healthz || exit 1

CMD ["uvicorn", "app.server:app", \
     "--host", "0.0.0.0", "--port", "7860", \
     "--workers", "1", "--timeout-keep-alive", "75"]
