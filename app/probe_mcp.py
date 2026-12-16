"""
probe_mcp.py — Gate 1 script
=============================
Connects to https://mcp.quran.ai, lists all tools with their input schemas,
then runs two sample searches ("patience" and "ধৈর্য") and prints the full
raw response so we know exactly what fields to map.

Run:
    python3 app/probe_mcp.py
"""

import asyncio
import json
import sys

MCP_URL = "https://mcp.quran.ai"


async def main():
    from mcp.client.streamable_http import streamable_http_client
    from mcp import ClientSession

    print(f"\n{'='*60}")
    print(f"Probing MCP server: {MCP_URL}")
    print(f"{'='*60}\n")

    async with streamable_http_client(MCP_URL) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            # ── 1. List tools ──────────────────────────────────────────────
            tools_result = await session.list_tools()
            tools = tools_result.tools
            print(f"Found {len(tools)} tool(s):\n")
            for t in tools:
                print(f"  Tool: {t.name!r}")
                print(f"    Description: {t.description}")
                schema = t.inputSchema if hasattr(t, "inputSchema") else {}
                print(f"    Input schema: {json.dumps(schema, ensure_ascii=False, indent=4)}")
                print()

            # ── 2. Sample calls ─────────────────────────────────────────────
            # Pick the first tool that looks like a search tool
            search_tool = None
            fetch_tool = None
            for t in tools:
                name_lower = t.name.lower()
                if "search" in name_lower and search_tool is None:
                    search_tool = t.name
                if "fetch" in name_lower and fetch_tool is None:
                    fetch_tool = t.name

            print(f"Search tool chosen: {search_tool!r}")
            print(f"Fetch  tool chosen: {fetch_tool!r}\n")

            for query in ["patience", "ধৈর্য"]:
                print(f"\n{'─'*50}")
                print(f"Sample call — query={query!r}")
                print(f"{'─'*50}")
                if search_tool:
                    # Try common argument names; adjust if schema reveals different names
                    for arg_set in [
                        {"query": query},
                        {"q": query},
                        {"text": query},
                        {"word": query},
                    ]:
                        try:
                            result = await session.call_tool(search_tool, arg_set)
                            print(f"  Args used: {arg_set}")
                            print(f"  Result type: {type(result)}")
                            print(f"  Result content count: {len(result.content)}")
                            for i, item in enumerate(result.content[:3]):
                                print(f"\n  content[{i}]:")
                                print(f"    type: {item.type}")
                                if hasattr(item, "text"):
                                    # Try parse as JSON for pretty printing
                                    try:
                                        parsed = json.loads(item.text)
                                        print(f"    text (parsed JSON):")
                                        print(json.dumps(parsed, ensure_ascii=False, indent=6)[:2000])
                                    except Exception:
                                        print(f"    text: {item.text[:500]}")
                            break  # stop trying arg_sets once one succeeds
                        except Exception as exc:
                            print(f"  Args {arg_set} failed: {exc}")
                else:
                    print("  No search tool found!")

    print(f"\n{'='*60}")
    print("Probe complete.")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    asyncio.run(main())
