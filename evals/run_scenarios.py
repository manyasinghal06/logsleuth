"""Run the benchmark: about 50 fault scenarios back to back, one answer-key line each.

  python3 evals/run_scenarios.py --list             # show the scenario list
  python3 evals/run_scenarios.py --limit 3          # trial run of the first 3
  python3 evals/run_scenarios.py                    # everything not done yet (resumable)
  python3 evals/run_scenarios.py --only s07 s12     # just these scenarios
"""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sandbox" / "chaos"))
import lib  # noqa: E402

GROUND_TRUTH = ROOT / "evals" / "ground_truth.jsonl"
SCENARIOS_FILE = ROOT / "evals" / "scenarios.json"
INJECT = ROOT / "sandbox" / "chaos" / "inject.py"

SEED = 42        # fixed, so the scenario order is the same every time
DURATION = 120   # seconds each fault stays on
SETTLE = 60      # quiet seconds before each scenario (the "healthy" window)

SERVICES = list(lib.SERVICES)
LATENCY_MS = [200, 500, 1000, 2000]
ERROR_RATES = [0.1, 0.3, 0.6, 0.9]
LEAK_KB = [16, 48, 96]
POOL_HOLD_MS = [400, 600, 800, 1200, 1800, 2500]

FLAGS = {
    "latency": "--ms",
    "errors": "--rate",
    "memory_leak": "--leak-kb",
    "pool_exhaustion": "--ms",
}


def build_scenarios() -> list:
    items = []
    for service in SERVICES:
        for level, ms in enumerate(LATENCY_MS, start=1):
            items.append({"fault": "latency", "service": service, "params": {"ms": ms}, "level": level})
        for level, rate in enumerate(ERROR_RATES, start=1):
            items.append({"fault": "errors", "service": service, "params": {"rate": rate}, "level": level})
        for level, kb in enumerate(LEAK_KB, start=1):
            items.append({"fault": "memory_leak", "service": service, "params": {"leak_kb": kb}, "level": level})
    for level, ms in enumerate(POOL_HOLD_MS, start=1):
        items.append({"fault": "pool_exhaustion", "service": "inventory-service", "params": {"ms": ms}, "level": level})

    random.Random(SEED).shuffle(items)
    for number, item in enumerate(items, start=1):
        item["scenario_id"] = f"s{number:02d}"
    return items


def done_ids() -> set:
    ids = set()
    if GROUND_TRUTH.exists():
        with open(GROUND_TRUTH) as f:
            for line in f:
                if line.strip():
                    record = json.loads(line)
                    if not record.get("interrupted"):
                        ids.add(record["scenario_id"])
    return ids


def traffic_ok() -> bool:
    """Is Locust sending traffic through the gateway?"""
    promql = 'sum(rate(http_requests_total{job="api-gateway"}[30s]))'
    url = "http://localhost:9090/api/v1/query?" + urllib.parse.urlencode({"query": promql})
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            result = json.loads(response.read().decode())["data"]["result"]
        return bool(result) and float(result[0]["value"][1]) > 1.0
    except (OSError, ValueError, KeyError):
        return False


def wait_for_traffic(timeout: int = 120) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if traffic_ok():
            return True
        time.sleep(5)
    return False


def clean_slate() -> bool:
    """Clear every fault and wait until all four services are healthy."""
    for service in SERVICES:
        try:
            lib.clear_fault(service)
        except OSError:
            pass
    return lib.wait_healthy(SERVICES, timeout=120)


def run_one(item: dict) -> bool:
    value = next(iter(item["params"].values()))
    command = [
        sys.executable, str(INJECT),
        item["fault"], "--service", item["service"], FLAGS[item["fault"]], str(value),
        "--duration", str(DURATION),
        "--id", item["scenario_id"],
        "--out", str(GROUND_TRUTH),
    ]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        print("  inject.py said:", (result.stdout + result.stderr)[-400:].strip())
    return result.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the fault-scenario benchmark.")
    parser.add_argument("--list", action="store_true", help="print the scenario list and exit")
    parser.add_argument("--limit", type=int, help="run only the first N unfinished scenarios")
    parser.add_argument("--only", nargs="+", help="run only these scenario ids (even if done)")
    args = parser.parse_args()

    scenarios = build_scenarios()
    SCENARIOS_FILE.write_text(json.dumps(scenarios, indent=2) + "\n")

    if args.list:
        for item in scenarios:
            print(f"{item['scenario_id']}  {item['fault']:<16}{item['service']:<19}{item['params']}  level {item['level']}")
        print(f"\n{len(scenarios)} scenarios (saved to {SCENARIOS_FILE.relative_to(ROOT)})")
        return 0

    if args.only:
        todo = [s for s in scenarios if s["scenario_id"] in args.only]
    else:
        finished = done_ids()
        todo = [s for s in scenarios if s["scenario_id"] not in finished]
    if args.limit:
        todo = todo[: args.limit]
    if not todo:
        print("Nothing to do: all scenarios are already recorded.")
        return 0

    per_scenario = SETTLE + DURATION + 25
    print(f"{len(todo)} scenario(s) to run, about {len(todo) * per_scenario / 60:.0f} minutes.")
    if not wait_for_traffic():
        print("No traffic is flowing through the gateway. Start Locust: docker compose --profile traffic up -d")
        return 1

    started = time.time()
    try:
        for index, item in enumerate(todo, start=1):
            print(f"[{index}/{len(todo)}] {item['scenario_id']}  {item['fault']} on {item['service']} {item['params']}", flush=True)
            for attempt in (1, 2):
                if not clean_slate():
                    print("  the services did not become healthy, stopping.")
                    return 1
                time.sleep(SETTLE)
                if not wait_for_traffic(timeout=60):
                    print("  traffic stopped, stopping.")
                    return 1
                if run_one(item):
                    break
                print(f"  attempt {attempt} failed")
            else:
                print("  failed twice, stopping.")
                return 1
            elapsed = time.time() - started
            remaining = elapsed / index * (len(todo) - index)
            print(f"  done. about {remaining / 60:.0f} minutes left", flush=True)
    except KeyboardInterrupt:
        print("\nStopped by you. Clearing faults...")
        clean_slate()
        return 130

    clean_slate()
    print("All done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())