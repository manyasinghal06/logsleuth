"""Try the MCP tools on a recorded scenario, the way the AI will call them.

    python mcp_server/try_tools.py s03

The tools only receive the time window. The answer key is printed at the end, for YOU to compare.
"""
import asyncio
import json
import sys
from pathlib import Path

from fastmcp import Client

ROOT = Path(__file__).resolve().parents[1]
SERVER = Path(__file__).with_name("server.py")


def load_scenario(scenario_id: str) -> dict:
    for line in open(ROOT / "evals" / "ground_truth.jsonl"):
        record = json.loads(line)
        if record["scenario_id"] == scenario_id:
            return record
    sys.exit(f"No scenario called {scenario_id} in evals/ground_truth.jsonl")


def move(before, during, digits=1):
    """'12.0 -> 40.5' style text for one number, tolerant of missing values."""
    fmt = lambda x: "-" if x is None else f"{x:.{digits}f}"
    return f"{fmt(before)} -> {fmt(during)}"


def show_metrics(data: dict) -> None:
    print(f"\nquery_metrics, window {data['window']['start']} to {data['window']['end']}  (before -> during)")
    print(f"{'service':18}{'req/s':>12}{'error %':>16}{'p95 ms':>18}{'mem MB/min':>18}{'pool max':>14}")
    for row in data["services"]:
        d, b = row["during"], row["before"] or {}
        print(f"{row['service']:18}"
              f"{move(b.get('requests_per_s'), d['requests_per_s']):>12}"
              f"{move(b.get('error_pct'), d['error_pct']):>16}"
              f"{move(b.get('p95_ms'), d['p95_ms'], 0):>18}"
              f"{move(b.get('memory_growth_mb_per_min'), d['memory_growth_mb_per_min'], 2):>18}"
              f"{move(b.get('db_pool_in_use_max'), d['db_pool_in_use_max']):>14}")


def show_traces(data: dict) -> None:
    print(f"\nfind_traces kind={data['kind']}: {data['matching_traces']} of {data['traces_in_window']} "
          f"traces match, showing {data['shown']} ({data['order']})")
    for t in data["traces"]:
        print(f"  {t['trace_id']}  {t['started_at']}  {t['duration_ms']:>8} ms  {t['spans']} spans  "
              f"errors in: {', '.join(t['error_services']) or '-'}")


async def main(scenario_id: str) -> None:
    scenario = load_scenario(scenario_id)
    window = {"start": scenario["started_at"], "end": scenario["ended_at"]}
    async with Client(SERVER) as client:
        show_metrics((await client.call_tool("query_metrics", window)).data)
        for kind in ("failing", "slow"):
            show_traces((await client.call_tool("find_traces", {**window, "kind": kind, "limit": 5})).data)
    print(f"\nANSWER KEY (the tools never saw this): {scenario['fault_type']} on "
          f"{scenario['root_cause_service']}, params {scenario['params']}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "s03"))