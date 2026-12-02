"""
search_service.py — SearchService
===================================
Wraps the full hybrid retrieval pipeline.  All heavy objects (embedding model,
Chroma client, BM25 index, cross-encoder) are loaded ONCE at construction time
so every subsequent search() call runs against in-memory state.

Step 1 stub: __init__ succeeds immediately (no model loading).
Step 3 will replace this with the full pipeline.
"""

import logging
import sys
from pathlib import Path

_APP_DIR = Path(__file__).parent.absolute()
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

log = logging.getLogger("search_service")


class SearchService:
    """Stub — will be replaced in Step 3."""

    def __init__(self):
        log.info("[SearchService] Stub initialised (Step 1)")

    def search(self, query: str, limit: int = 40) -> list:
        """Return empty results until Step 3 wires the real pipeline."""
        return []

    def log_feedback(self, hadith_id: str, book: str, query: str, vote: str) -> None:
        """No-op until Step 3."""
        pass

    def close(self) -> None:
        pass
