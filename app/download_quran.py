#!/usr/bin/env python3
"""
download_quran.py — Fetch & merge Quran editions from fawazahmed0/quran-api
============================================================================
Downloads three parallel editions (Arabic, Bangla, English) plus surah
metadata from the jsDelivr CDN with automatic fallback to GitHub raw, then
merges all 6,236 ayahs into a single data/quran.json file.

The script is **idempotent**: if data/quran.json already exists and contains
exactly 6,236 valid records it exits without downloading anything.

Sources (Unlicense / public domain):
  https://github.com/fawazahmed0/quran-api

Usage:
    python3 app/download_quran.py              # merge to data/quran.json
    python3 app/download_quran.py --force      # re-download even if exists
    python3 app/download_quran.py --verify     # check existing file only
"""

import argparse
import json
import os
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path
from typing import Dict, List, Optional

# ── Paths ─────────────────────────────────────────────────────────────────────
_SCRIPT_DIR = Path(__file__).parent.absolute()
_ROOT       = _SCRIPT_DIR.parent
DATA_DIR    = _ROOT / "data"
OUTPUT_FILE = DATA_DIR / "quran.json"

EXPECTED_AYAH_COUNT = 6236

# ── Edition slugs ─────────────────────────────────────────────────────────────
EDITIONS = {
    "arabic":  "ara-quranacademy",
    "bangla":  "ben-abubakrzakaria",
    "english": "eng-abdelhaleem",
}

TRANSLATOR_BN = "ড. আবূ বকর মুহাম্মাদ যাকারিয়া"
TRANSLATOR_EN = "Abdel Haleem"

# ── URL templates ─────────────────────────────────────────────────────────────
_CDN_EDITION  = "https://cdn.jsdelivr.net/gh/fawazahmed0/quran-api@1/editions/{slug}.json"
_RAW_EDITION  = "https://raw.githubusercontent.com/fawazahmed0/quran-api/1/editions/{slug}.json"
_CDN_INFO     = "https://cdn.jsdelivr.net/gh/fawazahmed0/quran-api@1/info.json"
_RAW_INFO     = "https://raw.githubusercontent.com/fawazahmed0/quran-api/1/info.json"

TIMEOUT = 30  # seconds per request


def _fetch_url(url: str, retries: int = 2) -> bytes:
    """Fetch a URL with simple retry logic. Returns raw bytes."""
    last_exc: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "islamicask-quran-downloader/1.0"},
            )
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return resp.read()
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                wait = 2 ** attempt
                print(f"  Retry {attempt + 1}/{retries} after {wait}s (error: {exc})", flush=True)
                time.sleep(wait)
    raise RuntimeError(f"Failed after {retries + 1} attempts: {last_exc}") from last_exc


def _fetch_json(cdn_url: str, fallback_url: str) -> dict:
    """Fetch JSON from CDN, fall back to GitHub raw on any error."""
    for label, url in [("CDN", cdn_url), ("GitHub raw", fallback_url)]:
        try:
            print(f"  Fetching from {label}: {url}", flush=True)
            data = _fetch_url(url)
            return json.loads(data.decode("utf-8"))
        except Exception as exc:
            print(f"  {label} failed: {exc}", flush=True)
    raise RuntimeError(f"Both CDN and fallback failed for: {cdn_url}")


def download_edition(slug: str) -> dict:
    """Download one edition and return its quran array."""
    cdn_url = _CDN_EDITION.format(slug=slug)
    raw_url = _RAW_EDITION.format(slug=slug)
    payload = _fetch_json(cdn_url, raw_url)

    # The API wraps the array in {"quran": [...]} (each element has "chapter", "verse", "text")
    if "quran" not in payload:
        raise ValueError(f"Edition {slug}: unexpected response structure — 'quran' key missing")

    ayahs = payload["quran"]
    if len(ayahs) != EXPECTED_AYAH_COUNT:
        raise ValueError(
            f"Edition {slug}: got {len(ayahs)} ayahs, expected {EXPECTED_AYAH_COUNT}"
        )
    return {f"{a['chapter']}:{a['verse']}": a["text"] for a in ayahs}


def download_info() -> dict:
    """
    Download surah metadata (name in English and Arabic).
    Returns a dict keyed by chapter number (int).
    info.json structure: {"chapters": [{"chapter": 1, "name": "Al-Faatiha",
      "englishname": "The Opening", "arabicname": "سُوْرَةُ الْفَاتِحَةِ", ...}], ...}
    """
    payload = _fetch_json(_CDN_INFO, _RAW_INFO)
    chapters_list = payload.get("chapters", [])
    # Build a lookup by chapter number
    result: dict = {}
    for c in chapters_list:
        num = c.get("chapter") or c.get("surah")
        if num:
            result[int(num)] = {
                "name":       c.get("englishname") or c.get("name", f"Surah {num}"),
                "arabicName": c.get("arabicname", ""),
            }
    return result


def _surah_name_en(info: dict, chapter: int) -> str:
    chapter_data = info.get(chapter, {})
    return chapter_data.get("name", f"Surah {chapter}")


def _surah_name_ar(info: dict, chapter: int) -> str:
    chapter_data = info.get(chapter, {})
    return chapter_data.get("arabicName", "")


# Map of chapter → Bangla surah name (commonly used transliterations).
# Full 114-chapter mapping derived from standard Bangla Quran usage.
_SURAH_BN: Dict[int, str] = {
    1:  "আল-ফাতিহা",         2:  "আল-বাকারা",         3:  "আলে ইমরান",
    4:  "আন-নিসা",           5:  "আল-মায়েদা",         6:  "আল-আনআম",
    7:  "আল-আরাফ",           8:  "আল-আনফাল",           9:  "আত-তাওবা",
    10: "ইউনুস",             11: "হূদ",                12: "ইউসুফ",
    13: "আর-রাদ",            14: "ইবরাহীম",            15: "আল-হিজর",
    16: "আন-নাহল",           17: "বনী-ইসরাইল",         18: "আল-কাহফ",
    19: "মারইয়াম",           20: "ত্বহা",              21: "আল-আম্বিয়া",
    22: "আল-হাজ্জ",          23: "আল-মুমিনূন",        24: "আন-নূর",
    25: "আল-ফুরকান",         26: "আশ-শুআরা",          27: "আন-নামল",
    28: "আল-কাসাস",          29: "আল-আনকাবূত",        30: "আর-রূম",
    31: "লুকমান",            32: "আস-সাজদা",          33: "আল-আহযাব",
    34: "সাবা",              35: "ফাতির",              36: "ইয়া-সীন",
    37: "আস-সাফফাত",         38: "সোয়াদ",             39: "আয-যুমার",
    40: "আল-মুমিন",          41: "ফুসসিলাত",           42: "আশ-শূরা",
    43: "আয-যুখরুফ",         44: "আদ-দুখান",           45: "আল-জাছিয়া",
    46: "আল-আহকাফ",          47: "মুহাম্মাদ",           48: "আল-ফাতহ",
    49: "আল-হুজুরাত",        50: "কাফ",               51: "আয-যারিয়াত",
    52: "আত-তূর",            53: "আন-নাজম",            54: "আল-কামার",
    55: "আর-রহমান",          56: "আল-ওয়াকিয়া",        57: "আল-হাদীদ",
    58: "আল-মুজাদিলা",       59: "আল-হাশর",            60: "আল-মুমতাহিনা",
    61: "আস-সাফ",            62: "আল-জুমুআ",           63: "আল-মুনাফিকূন",
    64: "আত-তাগাবুন",        65: "আত-তালাক",           66: "আত-তাহরীম",
    67: "আল-মুলক",           68: "আল-কালাম",           69: "আল-হাক্কা",
    70: "আল-মাআরিজ",         71: "নূহ",               72: "আল-জিন",
    73: "আল-মুযযাম্মিল",     74: "আল-মুদ্দাছছির",      75: "আল-কিয়ামা",
    76: "আল-ইনসান",          77: "আল-মুরসালাত",        78: "আন-নাবা",
    79: "আন-নাযিআত",         80: "আবাসা",             81: "আত-তাকওয়ীর",
    82: "আল-ইনফিতার",        83: "আল-মুতাফফিফীন",      84: "আল-ইনশিকাক",
    85: "আল-বুরূজ",          86: "আত-তারিক",           87: "আল-আলা",
    88: "আল-গাশিয়া",         89: "আল-ফাজর",            90: "আল-বালাদ",
    91: "আশ-শামস",           92: "আল-লাইল",            93: "আদ-দুহা",
    94: "আল-ইনশিরাহ",        95: "আত-তীন",             96: "আল-আলাক",
    97: "আল-কদর",            98: "আল-বাইয়্যিনা",       99: "আয-যিলযাল",
    100: "আল-আদিয়াত",       101: "আল-কারিআ",          102: "আত-তাকাছুর",
    103: "আল-আসর",           104: "আল-হুমাযা",          105: "আল-ফীল",
    106: "কুরাইশ",           107: "আল-মাউন",           108: "আল-কাওছার",
    109: "আল-কাফিরূন",       110: "আন-নাসর",           111: "আল-লাহাব",
    112: "আল-ইখলাস",         113: "আল-ফালাক",           114: "আন-নাস",
}


def merge_editions(
    arabic_map: dict,
    bangla_map: dict,
    english_map: dict,
    info: dict,
) -> List[dict]:
    """
    Merge three edition maps + surah info into a list of 6,236 ayah records.
    Keys in each map are "chapter:verse" strings.
    """
    all_keys = sorted(arabic_map.keys(), key=lambda k: tuple(int(x) for x in k.split(":")))
    records: List[dict] = []

    for key in all_keys:
        chapter_str, verse_str = key.split(":")
        chapter = int(chapter_str)
        verse   = int(verse_str)

        arabic  = (arabic_map.get(key)  or "").strip()
        bangla  = (bangla_map.get(key)  or "").strip()
        english = (english_map.get(key) or "").strip()

        if not arabic or not bangla or not english:
            raise ValueError(
                f"Empty field for ayah {key}: arabic={bool(arabic)}, "
                f"bangla={bool(bangla)}, english={bool(english)}"
            )

        records.append({
            "id":            key,
            "chapter":       chapter,
            "verse":         verse,
            "surah_name_ar": _surah_name_ar(info, chapter),
            "surah_name_en": _surah_name_en(info, chapter),
            "surah_name_bn": _SURAH_BN.get(chapter, f"সূরা {chapter}"),
            "arabic":        arabic,
            "bangla":        bangla,
            "english":       english,
            "translator_bn": TRANSLATOR_BN,
            "translator_en": TRANSLATOR_EN,
        })

    return records


def verify_records(records: List[dict]) -> None:
    """Gate 1 checks. Raises AssertionError on failure."""
    assert len(records) == EXPECTED_AYAH_COUNT, (
        f"Expected {EXPECTED_AYAH_COUNT} ayahs, got {len(records)}"
    )

    for r in records:
        assert r["arabic"].strip(),  f"Empty arabic for {r['id']}"
        assert r["bangla"].strip(),  f"Empty bangla for {r['id']}"
        assert r["english"].strip(), f"Empty english for {r['id']}"

    # Spot check 1:1 (Bismillah) — check the base Arabic letter ب (U+0628)
    # and the word اللّه in some form; don't check specific diacritic combinations
    # since editions vary in Unicode representation.
    fatiha = next(r for r in records if r["id"] == "1:1")
    assert "\u0628" in fatiha["arabic"], (
        "1:1 Arabic does not contain the letter ب — unexpected content"
    )
    # Verify Arabic contains actual Arabic-script text (not romanization)
    assert any("\u0600" <= ch <= "\u06FF" for ch in fatiha["arabic"]), (
        "1:1 Arabic does not contain Arabic-script characters"
    )
    assert fatiha["bangla"],  "1:1 bangla is empty"
    assert fatiha["english"], "1:1 english is empty"

    # Spot check 2:255 (Ayat al-Kursi)
    kursi = next(r for r in records if r["id"] == "2:255")
    assert kursi["arabic"],  "2:255 arabic is empty"
    assert kursi["bangla"],  "2:255 bangla is empty"
    assert kursi["english"], "2:255 english is empty"

    print("✅  Gate 1: all 6,236 ayahs valid; spot-checks for 1:1 and 2:255 passed.", flush=True)


def download_and_merge(force: bool = False) -> List[dict]:
    """Download editions and merge them. Returns the records list."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if not force and OUTPUT_FILE.exists():
        print(f"📂  Loading existing {OUTPUT_FILE} …", flush=True)
        try:
            with open(OUTPUT_FILE, encoding="utf-8") as f:
                records = json.load(f)
            if len(records) == EXPECTED_AYAH_COUNT:
                print(f"✅  {OUTPUT_FILE} already has {EXPECTED_AYAH_COUNT} ayahs — skipping download.", flush=True)
                return records
            else:
                print(f"⚠️  {OUTPUT_FILE} has {len(records)} ayahs (expected {EXPECTED_AYAH_COUNT}) — re-downloading.", flush=True)
        except Exception as exc:
            print(f"⚠️  Could not read existing file ({exc}) — re-downloading.", flush=True)

    print("📥  Downloading Arabic edition …", flush=True)
    arabic_map = download_edition(EDITIONS["arabic"])
    print(f"    ✔  {len(arabic_map)} ayahs", flush=True)

    print("📥  Downloading Bangla edition …", flush=True)
    bangla_map = download_edition(EDITIONS["bangla"])
    print(f"    ✔  {len(bangla_map)} ayahs", flush=True)

    print("📥  Downloading English edition …", flush=True)
    english_map = download_edition(EDITIONS["english"])
    print(f"    ✔  {len(english_map)} ayahs", flush=True)

    print("📥  Downloading surah info …", flush=True)
    info = download_info()
    print(f"    ✔  {len(info)} surahs", flush=True)

    print("🔀  Merging editions …", flush=True)
    records = merge_editions(arabic_map, bangla_map, english_map, info)
    print(f"    ✔  {len(records)} merged records", flush=True)

    # Write atomically via temp file
    tmp = OUTPUT_FILE.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)
    tmp.replace(OUTPUT_FILE)
    print(f"💾  Written → {OUTPUT_FILE}", flush=True)

    return records


def main():
    parser = argparse.ArgumentParser(description="Download and merge Quran editions")
    parser.add_argument("--force",  action="store_true", help="Re-download even if file exists")
    parser.add_argument("--verify", action="store_true", help="Verify existing file only (no download)")
    args = parser.parse_args()

    if args.verify:
        if not OUTPUT_FILE.exists():
            print(f"❌  {OUTPUT_FILE} not found — run without --verify to build it.", flush=True)
            sys.exit(1)
        with open(OUTPUT_FILE, encoding="utf-8") as f:
            records = json.load(f)
        verify_records(records)
        return

    records = download_and_merge(force=args.force)
    verify_records(records)
    print(f"\n✅  Done. {len(records)} ayahs in {OUTPUT_FILE}", flush=True)


if __name__ == "__main__":
    main()
