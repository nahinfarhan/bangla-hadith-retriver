"""
embed.py — EmbeddingModel
=========================
Loads the fine-tuned sentence-transformers model for embedding queries and texts.

Strategy:
  - Python 3.11 (Docker / hadith_qa conda env): loads model IN-PROCESS directly.
    This is the production path and removes subprocess IPC overhead.
  - Python 3.13 (macOS dev): free-threading causes PyTorch segfaults on
    BERT-based models. Falls back to the persistent subprocess protocol
    (embed_server.py via Python 3.11 from the hadith_qa conda env).
    This matches the original behaviour and is only used during local dev.

The subprocess is a singleton — started once per process, reused for all calls.
"""

import os
import sys
import json
import subprocess
import threading
import atexit
from pathlib import Path
from typing import List

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

_PROJECT_ROOT   = Path(__file__).parent.parent
_FINETUNED_PATH = _PROJECT_ROOT / "models" / "hadith-retriever-bn-v2"
_FALLBACK_MODEL = "intfloat/multilingual-e5-base"
_SERVER_SCRIPT  = str(Path(__file__).parent / "embed_server.py")

# Public constant (kept for API compat)
DEFAULT_MODEL = str(_FINETUNED_PATH) if _FINETUNED_PATH.exists() else _FALLBACK_MODEL

# ── Determine whether to use in-process or subprocess ────────────────────────
# In Python 3.11+ (non-free-threaded), we can load safely in-process.
# In Python 3.13 (free-threaded build on macOS), use subprocess.
_IS_FREE_THREADED = getattr(sys, "_is_gil_enabled", lambda: True)() is False or \
                   sys.version_info >= (3, 13)


def _find_py311() -> str:
    """Return path to a Python 3.11 interpreter, or sys.executable as fallback."""
    candidates = [
        "/opt/anaconda3/envs/hadith_qa/bin/python3.11",
        "/opt/homebrew/anaconda3/envs/hadith_qa/bin/python3.11",
        os.path.expanduser("~/anaconda3/envs/hadith_qa/bin/python3.11"),
        os.path.expanduser("~/miniconda3/envs/hadith_qa/bin/python3.11"),
        os.path.expanduser("~/opt/anaconda3/envs/hadith_qa/bin/python3.11"),
    ]
    for p in candidates:
        if os.path.exists(p):
            return p
    # In Docker the base image IS Python 3.11 — use the current interpreter
    print(f"[embed] Python 3.11 conda env not found — using {sys.executable}", flush=True)
    return sys.executable


# ── Subprocess singleton (used on Python 3.13 only) ──────────────────────────

class _EmbedProcess:
    def __init__(self):
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def _start(self):
        py = _find_py311()
        self._proc = subprocess.Popen(
            [py, _SERVER_SCRIPT],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=sys.stderr,
            text=True,
            bufsize=1,
        )
        atexit.register(self._stop)
        print(f"[embed] Subprocess started: {py}", flush=True)

    def _stop(self):
        if self._proc and self._proc.poll() is None:
            try:
                self._proc.stdin.close()
                self._proc.wait(timeout=5)
            except Exception:
                self._proc.kill()
            self._proc = None

    def call(self, texts: List[str]) -> List[List[float]]:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                self._start()
            request = json.dumps({"texts": texts}) + "\n"
            self._proc.stdin.write(request)
            self._proc.stdin.flush()
            line = self._proc.stdout.readline()
            if not line:
                raise RuntimeError("embed_server subprocess died unexpectedly.")
            data = json.loads(line)
            if "error" in data:
                raise RuntimeError(f"embed_server error: {data['error']}")
            return data["embeddings"]


_embed_process = _EmbedProcess()


# ── EmbeddingModel ────────────────────────────────────────────────────────────

class EmbeddingModel:
    """
    Multilingual embedding model (fine-tuned XLM-RoBERTa, 768-dim).
    Uses in-process SentenceTransformer on Python 3.11 (Docker/conda).
    Falls back to subprocess on Python 3.13 (macOS dev, free-threading segfault).
    """

    def __init__(self, model_name: str = ""):
        override = os.environ.get("EMBED_MODEL_OVERRIDE", "").strip()
        if override:
            p = Path(override)
            if not p.is_absolute():
                p = _PROJECT_ROOT / p
            self.model_name = str(p) if p.exists() else override
        elif model_name:
            self.model_name = model_name
        elif _FINETUNED_PATH.exists():
            self.model_name = str(_FINETUNED_PATH)
        else:
            self.model_name = _FALLBACK_MODEL

        self._in_process = False
        self._st_model = None

        if not _IS_FREE_THREADED:
            # Safe to load in-process (Python 3.11 in Docker)
            try:
                from sentence_transformers import SentenceTransformer
                print(f"[EmbeddingModel] Loading in-process: {self.model_name}", flush=True)
                self._st_model = SentenceTransformer(self.model_name)
                self._in_process = True
                print("[EmbeddingModel] In-process model ready.", flush=True)
            except Exception as exc:
                print(f"[EmbeddingModel] In-process load failed ({exc}), using subprocess", flush=True)
        else:
            print(f"[EmbeddingModel] Python 3.13 detected — using subprocess for embedding", flush=True)

        if not self._in_process:
            # Trigger subprocess start (pre-warm it now so first query is fast)
            try:
                _embed_process.call(["warmup"])
                print("[EmbeddingModel] Subprocess embed ready.", flush=True)
            except Exception as exc:
                print(f"[EmbeddingModel] Subprocess warm-up failed: {exc}", flush=True)

    def embed_texts(self, texts: List[str]) -> List[List[float]]:
        """Embed a batch of texts. Returns list of 768-dim float vectors."""
        if self._in_process and self._st_model:
            return self._st_model.encode(
                texts, batch_size=32,
                normalize_embeddings=True,
                show_progress_bar=False,
            ).tolist()
        # Subprocess path
        BATCH = 32
        all_emb: List[List[float]] = []
        for start in range(0, len(texts), BATCH):
            all_emb.extend(_embed_process.call(texts[start:start+BATCH]))
        return all_emb

    def embed_query(self, query: str) -> List[float]:
        """Embed a single query with the correct e5 'query:' prefix."""
        prefixed = f"query: {query}" if not query.startswith("query:") else query
        if self._in_process and self._st_model:
            return self._st_model.encode(
                [prefixed],
                normalize_embeddings=True,
                show_progress_bar=False,
            ).tolist()[0]
        return _embed_process.call([prefixed])[0]
