"""
utils.py — shared helpers
=========================
normalise_query(), book display names, book aliases for reference-lookup,
_is_bangla().  No heavy dependencies.
"""

import re
import unicodedata
from typing import Optional

# ── Bangla digit normalisation ────────────────────────────────────────────────
_BN_TO_LATIN = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

# ── Book display names (English-readable label shown in result cards) ─────────
# Keys match the `book` field stored in Chroma metadata exactly.
BOOK_DISPLAY: dict[str, str] = {
    "Sahih_Bukhari":    "সহীহ বুখারী",
    "Sahih_Muslim":     "সহীহ মুসলিম",
    "Jami_at_Tirmidhi": "জামে আত-তিরমিযী",
    "Sunan_Abu_Dawud":  "সুনান আবু দাউদ",
    "Sunan_Ibn_Majah":  "সুনান ইবনে মাজাহ",
    "Sunan_an_Nasai":   "সুনান আন-নাসায়ী",
    "Riyadus_Saliheen": "রিয়াদুস সালিহীন",   # matches Chroma's actual key
}

def book_display_name(book_key: str) -> str:
    return BOOK_DISPLAY.get(book_key, book_key.replace("_", " "))

# ── Book aliases for the hadith-reference parser ──────────────────────────────
# Maps Chroma book key → list of user-visible spelling variants (longest first
# so the matcher picks the most specific alias when two prefixes match).
# IMPORTANT: use the Chroma key ("Riyadus_Saliheen"), not main.py's key ("Riyad_as_Salihin").
BOOK_ALIASES: dict[str, list[str]] = {
    "Sahih_Bukhari":    ["সহীহ বুখারী", "সহিহ বুখারী", "সহীহ বুখারি", "বুখারী", "বুখারি", "bukhari"],
    "Sahih_Muslim":     ["সহীহ মুসলিম", "সহিহ মুসলিম", "মুসলিম", "muslim"],
    "Jami_at_Tirmidhi": ["জামে আত-তিরমিযী", "জামে তিরমিযী", "তিরমিযী", "তিরমিজি", "তিরমিযি", "tirmidhi"],
    "Sunan_Abu_Dawud":  ["সুনান আবু দাউদ", "সুনান আবূ দাঊদ", "আবু দাউদ", "আবূ দাঊদ", "আবু দাঊদ", "abu dawud"],
    "Sunan_Ibn_Majah":  ["সুনান ইবনে মাজাহ", "সুনান ইবনু মাজাহ", "ইবনে মাজাহ", "ইবনু মাজাহ", "ইবনে মাজা", "ibn majah"],
    "Sunan_an_Nasai":   ["সুনান আন-নাসায়ী", "সুনান নাসায়ী", "নাসায়ী", "নাসাঈ", "নাসাই", "nasai"],
    "Riyadus_Saliheen": ["রিয়াদুস সালিহীন", "রিয়াদুস সালেহীন", "riyad"],
}

# ── Bangla text detection ─────────────────────────────────────────────────────
_BANGLA_RE = re.compile(r"[\u0980-\u09FF]")

def is_bangla(text: str) -> bool:
    return bool(_BANGLA_RE.search(text))

# ── Query normalisation ───────────────────────────────────────────────────────
_SPACE_RE = re.compile(r"\s+")

def normalise_query(query: str) -> str:
    """
    NFC-normalise, translate Bangla digits to ASCII, trim and collapse whitespace.
    Returns the canonical form used as cache keys and log entries.
    """
    q = unicodedata.normalize("NFC", query)
    q = q.translate(_BN_TO_LATIN)
    q = _SPACE_RE.sub(" ", q).strip()
    return q

# ── Hadith reference parser ───────────────────────────────────────────────────
# Accepts patterns like "সহীহ বুখারী ১ নম্বর হাদীস", "Bukhari 52", "বুখারী ১ নং হাদিস"

def parse_hadith_reference(query: str) -> Optional[tuple[str, int]]:
    """
    Return (book_key, number) if the query names a book and a hadith number,
    or None if it doesn't look like a reference query.

    Bangla digits (০-৯) are accepted and converted to ASCII before matching.
    """
    text = normalise_query(query)   # Bangla digits → ASCII, NFC, collapsed
    low  = text.lower()

    # Find the best-matching alias: earliest position, longest match (most specific)
    best = None  # (position, -len(alias), book_key)
    for key, aliases in BOOK_ALIASES.items():
        for alias in aliases:
            pos = low.find(alias.lower())
            if pos >= 0:
                cand = (pos, -len(alias), key)
                if best is None or cand < best:
                    best = cand

    if best is None:
        return None

    pos, neg_len, key = best
    after = text[pos - neg_len:]
    m = re.match(
        r"\s*(?:এর|-এর|,)?\s*(?:হাদীস|হাদিস|hadith|#|no\.?)?\s*(\d{1,5})\b",
        after,
        re.IGNORECASE,
    )
    if not m:
        return None

    n = int(m.group(1))
    return (key, n) if n > 0 else None
