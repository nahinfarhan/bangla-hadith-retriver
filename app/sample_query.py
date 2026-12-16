"""
sample_query.py — Step 4: full API response inspection
========================================================
Uses FastAPI TestClient to run sample queries and print full JSON output.

Run:
    python3 app/sample_query.py
"""

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
APP  = ROOT / "app"
sys.path.insert(0, str(APP))

from fastapi.testclient import TestClient

# Boot the full service
import server
from search_service import SearchService

print("Loading SearchService (may take ~30s)…")
t0 = time.perf_counter()
svc = SearchService()
server._search_service = svc
server._ready = True
print(f"Ready in {(time.perf_counter()-t0)*1000:.0f}ms\n")

client = TestClient(server.app, raise_server_exceptions=True)

QUERIES = ["patience", "ধৈর্য", "prayer"]

for q in QUERIES:
    print(f"\n{'='*70}")
    print(f"GET /api/search?q={q}")
    print(f"{'='*70}")

    t_start = time.perf_counter()
    resp = client.get(f"/api/search?q={q}&limit=5")
    wall_ms = (time.perf_counter() - t_start) * 1000

    print(f"HTTP status  : {resp.status_code}")
    print(f"Wall time    : {wall_ms:.0f}ms")

    if resp.status_code != 200:
        print("ERROR:", resp.text)
        continue

    data = resp.json()

    # ── Debug timing ────────────────────────────────────────────────────────
    dbg = data.get("_debug", {})
    print(f"\n--- _debug ---")
    print(f"  hadith_ms        : {dbg.get('hadith_ms')}ms")
    print(f"  quran_mcp_ms     : {dbg.get('quran_mcp_ms')}ms")
    print(f"  total_ms         : {dbg.get('total_ms')}ms")
    print(f"  quran_mcp_status : {dbg.get('quran_mcp_status')}")

    # ── Counts ───────────────────────────────────────────────────────────────
    print(f"\n--- counts ---")
    print(f"  hadith results       : {len(data.get('results', []))}")
    print(f"  local quran results  : {len(data.get('quran_results', []))}")
    mcp = data.get("quran_mcp_results", {})
    print(f"  mcp results          : {len(mcp.get('results', []))}")
    print(f"  mcp total_found      : {mcp.get('total_found')}")
    print(f"  aggregated           : {len(data.get('aggregated_results', []))}")

    # ── Top MCP results ───────────────────────────────────────────────────────
    print(f"\n--- quran_mcp_results (top 3) ---")
    for r in mcp.get("results", [])[:3]:
        print(f"  [{r['rank']}] {r['ayah_key']}  score={r['relevance_score']:.4f}")
        print(f"       Arabic  : {r['arabic_text'][:60]}")
        for t in r.get("translations", []):
            print(f"       [{t['lang']}] {t['text'][:90]}")
            print(f"             by {t['author']} (edition: {t['edition_id']})")
            print(f"             url: {t['citation_url']}")

    # ── Full JSON for first query only ────────────────────────────────────────
    if q == "patience":
        # Print the complete quran_mcp_results section
        print(f"\n--- FULL quran_mcp_results JSON for {q!r} ---")
        print(json.dumps(data["quran_mcp_results"], ensure_ascii=False, indent=2))

        # Print first 2 aggregated_results
        print(f"\n--- aggregated_results (first 4 items) for {q!r} ---")
        for item in data.get("aggregated_results", [])[:4]:
            source = item.get("source", "?")
            if source == "quran_mcp":
                print(f"  [quran_mcp] {item.get('ayah_key')}  rank={item.get('pipeline_rank')}  score={item.get('relevance_score', 0):.4f}")
            else:
                print(f"  [hadith]    {item.get('id')}  rank={item.get('pipeline_rank')}")

print("\n\nAll queries done.")
print("\nTo test via curl:")
print('  curl "http://localhost:7860/api/search?q=patience" | python3 -m json.tool | head -100')
print("\nSwagger UI:")
print("  http://localhost:7860/docs")
