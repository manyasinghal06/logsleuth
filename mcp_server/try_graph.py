"""Try the get_dependency_graph tool on a recorded scenario.

    python mcp_server/try_graph.py s15
"""
import asyncio
import sys

from fastmcp import Client

from try_tools import SERVER, load_scenario


def cell(x, key, digits=0):
    return "-" if x is None else f"{x[key]:.{digits}f}"


def render(data: dict) -> None:
    print(f"\ncall graph, window {data['window']['start']} to {data['window']['end']}  (before -> during)\n")
    print(f"{'caller -> callee':44}{'calls/s':>14}{'caller saw fail %':>20}{'callee fail %':>16}"
          f"{'callee outlived caller %':>26}{'p95 caller ms':>16}{'p95 callee ms':>16}")
    for e in data["edges"]:
        b, d = e["before"], e["during"]
        pair = lambda key, digits=0: f"{cell(b, key, digits)} -> {cell(d, key, digits)}"
        print(f"{e['caller'] + ' -> ' + e['callee']:44}{pair('calls_per_s', 1):>14}"
              f"{pair('caller_saw_failure_pct'):>20}{pair('callee_failed_pct'):>16}"
              f"{pair('callee_outlived_caller_pct'):>26}{pair('caller_p95_ms'):>16}{pair('callee_p95_ms'):>16}")
        if "note" in e:
            print(f"    note: {e['note']}")


async def main(scenario_id: str) -> None:
    scenario = load_scenario(scenario_id)
    window = {"start": scenario["started_at"], "end": scenario["ended_at"]}
    async with Client(SERVER) as client:
        render((await client.call_tool("get_dependency_graph", window)).data)
    print(f"\nANSWER KEY (the tool never saw this): {scenario['fault_type']} on "
          f"{scenario['root_cause_service']}, params {scenario['params']}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python mcp_server/try_graph.py <scenario id, e.g. s15>")
    asyncio.run(main(sys.argv[1]))