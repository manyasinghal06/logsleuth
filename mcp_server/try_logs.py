"""Try the get_logs tool on a recorded scenario: what did each service write during the fault?

    python mcp_server/try_logs.py s15
"""
import asyncio
import sys

from fastmcp import Client
from fastmcp.exceptions import ToolError

from try_tools import SERVER, load_scenario

SERVICES = ["api-gateway", "order-service", "payment-service", "inventory-service"]


async def main(scenario_id: str) -> None:
    scenario = load_scenario(scenario_id)
    window = {"start": scenario["started_at"], "end": scenario["ended_at"]}
    async with Client(SERVER) as client:
        for service in SERVICES:
            try:
                data = (await client.call_tool("get_logs", {**window, "service": service,
                                                            "min_level": "WARNING"})).data
            except ToolError as error:
                print(f"\n=== {service}: tool error: {error}")
                continue
            print(f"\n=== {service}: {data['lines_in_window']} lines {data['lines_by_level']}, "
                  f"{data['matching_lines']} at WARNING or above")
            for p in data["message_patterns"][:5]:
                print(f"  {p['count']:>6}x {p['level']:8} {p['example'][:110]}")
            for w in data["warnings"]:
                print(f"  WARNING: {w}")
    print(f"\nANSWER KEY (the tool never saw this): {scenario['fault_type']} on "
          f"{scenario['root_cause_service']}, params {scenario['params']}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python mcp_server/try_logs.py <scenario id, e.g. s15>")
    asyncio.run(main(sys.argv[1]))