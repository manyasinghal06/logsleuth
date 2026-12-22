"""Print one trace as a readable waterfall, by calling the MCP tool the way the AI will.

    python mcp_server/show_trace.py <trace_id>
"""
import asyncio
import sys
from pathlib import Path

from fastmcp import Client

SERVER = Path(__file__).with_name("server.py")
BAR_WIDTH = 36


def render(data: dict) -> None:
    spans = data["spans"]
    span_end = max(s["start_ms"] + s["duration_ms"] for s in spans) or 1.0
    print(f"\ntrace {data['trace_id']}   total {data['total_ms']} ms   {data['span_count']} spans   "
          f"services: {', '.join(data['services'])}\n")
    print(f"{'service / operation':52}{'start':>8}{'dur':>8}{'self':>8}  {'outcome':8}  timeline")
    for s in spans:
        label = ("  " * s["depth"] + f"{s['service']}: {s['name']}")[:51]
        left = int(s["start_ms"] / span_end * BAR_WIDTH)
        width = max(1, round(s["duration_ms"] / span_end * BAR_WIDTH))
        bar = " " * left + ("#" if s["outcome"] != "failed" else "X") * min(width, BAR_WIDTH - left)
        outcome = {"failed": "FAILED", "ok": "ok"}.get(s["outcome"], "4xx")
        print(f"{label:52}{s['start_ms']:>8.0f}{s['duration_ms']:>8.0f}{s['self_ms']:>8.0f}  {outcome:8}  |{bar}")
        extra = [x for x in [s["status_message"], f"http {s['http_status']}" if s["http_status"] else None] if x]
        for note in s["notes"] + extra:
            print(f"{'':52}  -> {note}")
    print("\nLargest self time:")
    for h in data["highlights"]["largest_self_time"]:
        print(f"  {h['self_ms']:>8.0f} ms  {h['service']}: {h['name']}")
    print("Failing spans with no failing child:")
    for h in data["highlights"]["failing_spans_with_no_failing_child"] or [None]:
        print("  none" if h is None else f"  {h['service']}: {h['name']}  {h['status_message'] or ''}")
    for w in data["warnings"]:
        print(f"WARNING: {w}")


async def main(trace_id: str) -> None:
    async with Client(SERVER) as client:
        render((await client.call_tool("get_trace_waterfall", {"trace_id": trace_id})).data)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python mcp_server/show_trace.py <trace_id>")
    asyncio.run(main(sys.argv[1]))