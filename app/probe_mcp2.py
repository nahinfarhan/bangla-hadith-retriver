"""
probe_mcp2.py — Gate 1 sample calls
=====================================
Calls search_quran with grounding nonce for "patience" and "ধৈর্য",
and prints the full raw JSON payload.

Run:
    python3 app/probe_mcp2.py
"""

import asyncio
import json
import sys

MCP_URL = "https://mcp.quran.ai"


async def main():
    from mcp.client.streamable_http import streamable_http_client
    from mcp import ClientSession

    async with streamable_http_client(MCP_URL) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            # Step 1: get grounding nonce (required before search/fetch)
            print("Fetching grounding rules (nonce)...")
            grounding = await session.call_tool("fetch_grounding_rules", {})
            grounding_nonce = None
            for item in grounding.content:
                if hasattr(item, "text"):
                    text = item.text
                    # nonce is embedded in the markdown text as a hex string after "grounding_nonce"
                    import re
                    m = re.search(r'grounding.nonce[`"\s:]*([a-fA-F0-9\-]{20,})', text)
                    if m:
                        grounding_nonce = m.group(1)
                        break
                    # Also try JSON parse
                    try:
                        parsed = json.loads(text)
                        grounding_nonce = (
                            parsed.get("grounding_nonce") or
                            parsed.get("nonce") or
                            (parsed.get("data", {}) or {}).get("grounding_nonce")
                        )
                        if grounding_nonce:
                            break
                    except Exception:
                        pass
                    print("Grounding raw (first 800):", text[:800])
            print(f"Grounding nonce: {grounding_nonce!r}\n")

            # Step 2: search_quran for "patience"
            for query in ["patience", "ধৈর্য", "prayer"]:
                print(f"\n{'='*60}")
                print(f"search_quran query={query!r}")
                print(f"{'='*60}")

                args = {
                    "query": query,
                    "translations": "auto",
                }
                if grounding_nonce:
                    args["grounding_nonce"] = grounding_nonce

                try:
                    result = await session.call_tool("search_quran", args)
                    print(f"content items: {len(result.content)}")
                    for i, item in enumerate(result.content):
                        print(f"\n--- content[{i}] type={item.type} ---")
                        if hasattr(item, "text"):
                            try:
                                parsed = json.loads(item.text)
                                print(json.dumps(parsed, ensure_ascii=False, indent=2))
                            except Exception:
                                print(item.text)
                except Exception as exc:
                    print(f"search_quran failed: {exc}")
                    # Try without nonce
                    try:
                        result = await session.call_tool("search_quran", {"query": query, "translations": "auto", "limit": 5})
                        for i, item in enumerate(result.content):
                            print(f"\n--- content[{i}] ---")
                            if hasattr(item, "text"):
                                try:
                                    parsed = json.loads(item.text)
                                    print(json.dumps(parsed, ensure_ascii=False, indent=2))
                                except Exception:
                                    print(item.text[:2000])
                    except Exception as exc2:
                        print(f"Also failed without nonce: {exc2}")


if __name__ == "__main__":
    asyncio.run(main())
