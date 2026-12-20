"""Rule-based baseline: guess the root cause from Prometheus metrics alone.

No AI, no traces, and no knowledge of which service calls which.

  python3 baselines/rule_based.py --file evals/dry_run.jsonl --all
  python3 baselines/rule_based.py --file evals/dry_run.jsonl --scenario dry-latency
  python3 baselines/rule_based.py --start 2026-12-20T18:30:00Z --end 2026-12-20T18:31:30Z
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROMETHEUS = "http://localhost:9090"
SERVICES = ["api-gateway", "order-service", "payment-service", "inventory-service"]
WINDOW_SECONDS = 45

# The rules' thresholds. Chosen by reasoning, then frozen before the benchmark.
MEMORY_GROWTH_MB_PER_MIN = 20  # memory growing faster than this = leak
POOL_BUSY = 4                  # this many of the 5 DB connections busy = exhausted
ERROR_RATE_INCREASE = 0.05     # 5xx share must rise by 5 percentage points
LATENCY_RATIO = 2.0            # p95 must at least double
MIN_P95_FLOOR_MS = 20          # avoids dividing by a tiny healthy number


def parse_time(text: str) -> float:
    """'2026-12-20T18:30:12.123Z' -> unix seconds"""
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def prom(promql: str, at: float) -> dict:
    """Ask Prometheus one question as of time `at`; return {service: number}."""
    query = urllib.parse.urlencode({"query": promql, "time": f"{at:.3f}"})
    with urllib.request.urlopen(f"{PROMETHEUS}/api/v1/query?{query}", timeout=10) as response:
        data = json.loads(response.read().decode())
    result = {}
    for item in data["data"]["result"]:
        value = float(item["value"][1])
        if not math.isnan(value):
            result[item["metric"].get("job", "?")] = value
    return result


def features(at: float) -> dict:
    """Summarise every service over the 45 seconds before time `at`."""
    w = f"{WINDOW_SECONDS}s"
    rps = prom(f"sum by (job) (rate(http_requests_total[{w}]))", at)
    err = prom(f'sum by (job) (rate(http_requests_total{{status="5xx"}}[{w}]))', at)
    p95 = prom(
        "histogram_quantile(0.95, sum by (job, le) "
        f"(rate(http_request_duration_highr_seconds_bucket[{w}]))) * 1000",
        at,
    )
    growth = prom(f"delta(process_resident_memory_bytes[{w}]) / 1024 / 1024", at)
    pool = prom(f"max_over_time(db_pool_connections_in_use[{w}])", at)

    summary = {}
    for service in SERVICES:
        requests_per_s = rps.get(service, 0.0)
        summary[service] = {
            "rps": requests_per_s,
            "err_frac": err.get(service, 0.0) / requests_per_s if requests_per_s > 0 else 0.0,
            "p95_ms": p95.get(service),
            "mem_growth_mb_min": growth.get(service, 0.0) * 60 / WINDOW_SECONDS,
            "pool_max": pool.get(service),
        }
    return summary


def guess(fault_type: str, service: str | None, reason: str) -> dict:
    return {"fault_type": fault_type, "root_cause_service": service, "reason": reason}


def diagnose(start: float, end: float) -> dict:
    before = features(start)  # healthy: the 45 s before the fault started
    during = features(end)    # faulty: the last 45 s before the fault ended

    if all(during[s]["rps"] == 0 for s in SERVICES):
        return guess("no_data", None, "Prometheus has no traffic data for this window")

    # Rule 1: memory growing fast
    growth = {s: during[s]["mem_growth_mb_min"] for s in SERVICES}
    worst = max(growth, key=growth.get)
    if growth[worst] >= MEMORY_GROWTH_MB_PER_MIN:
        return guess("memory_leak", worst, f"memory grew {growth[worst]:.0f} MB/min")

    # Rule 2: DB pool nearly full
    pools = {s: during[s]["pool_max"] for s in SERVICES if during[s]["pool_max"] is not None}
    if pools:
        worst = max(pools, key=pools.get)
        if pools[worst] >= POOL_BUSY:
            return guess("pool_exhaustion", worst, f"{pools[worst]:.0f} of 5 DB connections busy")

    # Rule 3: share of 5xx responses rose (a near-tie is decided by noise)
    rise = {s: during[s]["err_frac"] - before[s]["err_frac"] for s in SERVICES}
    worst = max(rise, key=rise.get)
    if rise[worst] >= ERROR_RATE_INCREASE:
        return guess("errors", worst, f"5xx share rose by {rise[worst] * 100:.0f} points")

    # Rule 4: p95 latency at least doubled
    ratio = {}
    for s in SERVICES:
        healthy, faulty = before[s]["p95_ms"], during[s]["p95_ms"]
        if healthy is not None and faulty is not None:
            ratio[s] = faulty / max(healthy, MIN_P95_FLOOR_MS)
    if ratio:
        worst = max(ratio, key=ratio.get)
        if ratio[worst] >= LATENCY_RATIO:
            return guess("latency", worst, f"p95 latency rose {ratio[worst]:.1f}x")

    return guess("none", None, "no rule fired")


def label(fault_type: str, service: str | None) -> str:
    return f"{fault_type}@{service}"


def load_records(path: Path) -> list:
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def run_record(record: dict) -> dict:
    return diagnose(parse_time(record["started_at"]), parse_time(record["ended_at"]))


def main() -> int:
    parser = argparse.ArgumentParser(description="Rule-based baseline diagnosis.")
    parser.add_argument("--file", default=str(ROOT / "evals" / "ground_truth.jsonl"))
    parser.add_argument("--scenario", help="scenario_id in --file to diagnose")
    parser.add_argument("--all", action="store_true", help="diagnose every scenario in --file")
    parser.add_argument("--start", help="incident start, e.g. 2026-12-20T18:30:00Z")
    parser.add_argument("--end", help="incident end")
    args = parser.parse_args()

    try:
        if args.start and args.end:
            diag = diagnose(parse_time(args.start), parse_time(args.end))
            print(label(diag["fault_type"], diag["root_cause_service"]), "-", diag["reason"])
            return 0

        records = load_records(Path(args.file))
        if args.scenario:
            records = [r for r in records if r["scenario_id"] == args.scenario]
            if not records:
                print(f"Scenario {args.scenario!r} not found in {args.file}")
                return 1
        elif not args.all:
            print("Give --scenario ID, --all, or --start and --end.")
            return 1

        correct_service = correct_type = correct_both = total = 0
        print(f"{'scenario':<18}{'truth':<36}{'baseline guess':<36}svc  type")
        reasons = []
        for record in records:
            if record.get("interrupted"):
                continue
            diag = run_record(record)
            service_ok = diag["root_cause_service"] == record["root_cause_service"]
            type_ok = diag["fault_type"] == record["fault_type"]
            total += 1
            correct_service += service_ok
            correct_type += type_ok
            correct_both += service_ok and type_ok
            truth = label(record["fault_type"], record["root_cause_service"])
            guessed = label(diag["fault_type"], diag["root_cause_service"])
            print(f"{record['scenario_id']:<18}{truth:<36}{guessed:<36}{'yes' if service_ok else 'NO':<5}{'yes' if type_ok else 'NO'}")
            reasons.append(f"  {record['scenario_id']}: {diag['reason']}")

        print("\nWhy the baseline said that:")
        print("\n".join(reasons))
        if total:
            print(f"\nService right: {correct_service}/{total}   Type right: {correct_type}/{total}   Both right: {correct_both}/{total}")
    except OSError as error:
        print(f"Could not reach Prometheus at {PROMETHEUS}: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())