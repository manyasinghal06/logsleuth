"""Final check of the toolbox: run all five tools on every recorded scenario and look for two problems.

    python mcp_server/audit_tools.py            (all scenarios, takes several minutes)
    python mcp_server/audit_tools.py s03 s15    (only these)

1. LEAKS: any tool output that mentions the injected fault (the answer key) is a failure.
2. SIZE: how much text the AI has to read per tool call, which decides what each call costs.
"""
import asyncio
import json
import re
import sys
import time

from fastmcp import Client
from fastmcp.exceptions import ToolError

import tool_logs
from try_tools import ROOT, SERVER

SERVICES = ["api-gateway", "order-service", "payment-service", "inventory-service"]
FORBIDDEN = {
    "the word 'fault'": r"\bfault\b",
    "chaos": r"chaos",
    "inject": r"inject",
    "leak_kb": r"leak_kb",
    "error_rate": r"error_rate",
    "latency_ms=": r"latency_ms\s*=",
    "scenario id": r"\bs\d{2}\b",
    "fault type name": r"pool_exhaustion|memory_leak",
}


def scan(tool: str, scenario_id: str, data) -> list:
    """Return one finding per forbidden pattern that appears in a tool's output."""
    text = json.dumps(data, default=str)
    findings = []
    for label, pattern in FORBIDDEN.items():
        match = re.search(pattern, text, re.I)
        if match:
            a, b = max(0, match.start() - 50), min(len(text), match.end() + 50)
            findings.append({"scenario": scenario_id, "tool": tool, "what": label, "context": text[a:b]})
    return findings


def self_test() -> None:
    """The log filter must drop the injector's own lines before we trust any audit result."""
    for line in ("2026-12-21T18:26:54Z 2026-12-21 18:26:54,138 WARNING api-gateway trace_id=- FAULT CLEARED",
                 "2026-12-21T18:26:54Z 2026-12-21 18:26:54,138 WARNING inventory-service trace_id=- "
                 "FAULT SET type=errors latency_ms=0 error_rate=0.6 leak_kb=128"):
        assert tool_logs._parse(line) is None, f"log filter lets this through: {line}"


def scenarios_to_audit(wanted: list) -> list:
    seen = {}
    for line in open(ROOT / "evals" / "ground_truth.jsonl"):
        record = json.loads(line)
        seen[record["scenario_id"]] = record
    chosen = [seen[s] for s in wanted] if wanted else [seen[k] for k in sorted(seen)]
    return chosen


async def audit_scenario(client, scenario: dict):
    """Call all five tools the way the AI would. Returns (calls, leaks, errors)."""
    sid = scenario["scenario_id"]
    window = {"start": scenario["started_at"], "end": scenario["ended_at"]}
    calls, leaks, errors = [], [], []

    async def call(name: str, args: dict):
        try:
            data = (await client.call_tool(name, args)).data
        except ToolError as error:
            errors.append((sid, name, str(error)[:150]))
            return None
        calls.append((name, len(json.dumps(data, default=str))))
        leaks.extend(scan(name, sid, data))
        return data

    await call("query_metrics", window)
    failing = await call("find_traces", {**window, "kind": "failing", "limit": 10})
    slow = await call("find_traces", {**window, "kind": "slow", "limit": 10})
    for found in (failing, slow):
        if found and found["traces"]:
            await call("get_trace_waterfall", {"trace_id": found["traces"][0]["trace_id"]})
            break
    for service in SERVICES:
        await call("get_logs", {**window, "service": service, "min_level": "INFO", "limit": 50})
    await call("get_dependency_graph", window)
    return calls, leaks, errors


def report(per_tool: dict, per_scenario: list, leaks: list, errors: list) -> None:
    print("\nSIZE of one tool answer (characters; about 4 characters = 1 token)")
    print(f"{'tool':24}{'calls':>7}{'average':>10}{'largest':>10}{'~tokens avg':>14}")
    for name, sizes in per_tool.items():
        avg = sum(sizes) / len(sizes)
        print(f"{name:24}{len(sizes):>7}{avg:>10.0f}{max(sizes):>10}{avg / 4:>14.0f}")
    total = [sum(size for _, size in calls) for calls in per_scenario]
    print(f"\nOne full pass over all five tools: average {sum(total) / len(total):.0f} characters "
          f"(about {sum(total) / len(total) / 4:.0f} tokens), largest {max(total)} (about {max(total) / 4:.0f} tokens)")
    print(f"\nTOOL ERRORS: {len(errors)}")
    for sid, tool, message in errors[:10]:
        print(f"  {sid} {tool}: {message}")
    print(f"\nLEAKS: {len(leaks)}")
    for leak in leaks[:15]:
        print(f"  {leak['scenario']} {leak['tool']} mentions {leak['what']}: ...{leak['context']}...")
    print("\nRESULT:", "PASS, no tool output mentions the injected fault" if not leaks else "FAIL, see LEAKS above")


async def main(wanted: list) -> int:
    self_test()
    print("self-test ok: the log filter drops the chaos injector's lines")
    scenarios = scenarios_to_audit(wanted)
    per_tool, per_scenario, leaks, errors = {}, [], [], []
    started = time.time()
    async with Client(SERVER) as client:
        for number, scenario in enumerate(scenarios, 1):
            calls, found, failed = await audit_scenario(client, scenario)
            for name, size in calls:
                per_tool.setdefault(name, []).append(size)
            per_scenario.append(calls)
            leaks += found
            errors += failed
            print(f"[{number}/{len(scenarios)}] {scenario['scenario_id']}  {sum(s for _, s in calls)} chars, "
                  f"{len(found)} leaks, {len(failed)} errors  ({time.time() - started:.0f}s)", flush=True)
    report(per_tool, per_scenario, leaks, errors)
    return 1 if leaks else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))