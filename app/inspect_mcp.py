"""
inspect_mcp.py — manually inspect the raw quran.ai MCP payload
===============================================================
Hits mcp.quran.ai directly (no FastAPI, no local pipeline) and prints
the full JSON the server returns.

Usage:
    python3 app/inspect_mcp.py patience
    python3 app/inspect_mcp.py ধৈর্য
    python3 app/inspect_mcp.py "2:255"
    python3 app/inspect_mcp.py prayer --raw       # print raw_mcp_payload only
    python3 app/inspect_mcp.py patience --all      # print every field verbosely
"""

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

QUERY   = sys.argv[1] if len(sys.argv) > 1 else "patience"
MODE    = sys.argv[2] if len(sys.argv) > 2 else "--pretty"


async def main():
    from quran_mcp_client import search_quran_mcp

    print(f"\nQuerying mcp.quran.ai  →  search_quran({QUERY!r})\n{'─'*55}")
    result = await search_quran_mcp(QUERY, timeout=10.0)

    if MODE == "--raw":
        # Raw MCP payload exactly as received
        print(json.dumps(result["raw_mcp_payload"], indent=2, ensure_ascii=False))
        return

    if MODE == "--all":
        # Everything, including raw_mcp_payload
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return

    # ── Default: clean, readable view ────────────────────────────────────────
    print(f"status      : {result['status']}")
    if result["error"]:
        print(f"error       : {result['error']}")
        return

    print(f"total_found : {result['total_found']}  (MCP found this many; returned {len(result['results'])})")
    if result["warnings"]:
        print(f"warnings    : {result['warnings']}")
    if result["pagination"]:
        print(f"pagination  : {result['pagination']}")

    print(f"\n{'─'*55}")
    print(f"{'Rank':<5} {'Ayah':<8} {'Score':<8}  Arabic / Translation")
    print(f"{'─'*55}")

    for r in result["results"]:
        print(f"\n[{r['rank']:>2}]  {r['ayah_key']:<8}  score={r['relevance_score']:.4f}")
        print(f"      passage_id  : {r['passage_id']}")
        print(f"      source_space: {r['source_space']}")
        print(f"      arabic      : {r['arabic_text']}")
        for t in r["translations"]:
            print(f"      [{t['lang']}] {t['text']}")
            print(f"           edition : {t['edition_name']} — {t['author']}")
            print(f"           url     : {t['citation_url']}")

    print(f"\n{'─'*55}")
    print(f"To see raw JSON:  python3 app/inspect_mcp.py {QUERY!r} --raw")
    print(f"To see all fields: python3 app/inspect_mcp.py {QUERY!r} --all")


if __name__ == "__main__":
    asyncio.run(main())
