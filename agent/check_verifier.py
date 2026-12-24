"""Safety test for the verifier, on all recorded scenarios. No AI calls, just the tools and the answer key.

    python agent/check_verifier.py             (first run takes about 1 minute: it fetches the numbers)
    python agent/check_verifier.py --refresh   (fetch the numbers again)

Two questions:
  1. Does the verifier ever object to the TRUE answer?  That would be a rule that is wrong. It must be 0.
  2. How many WRONG answers does it catch?  Not every wrong answer is catchable from these numbers, so this
     is information, not a target. We do not change rules to raise it.
"""
import asyncio
import json
import sys
from collections import Counter, defaultdict

from fastmcp import Client

import config
import verifier
from loop import run_tool

SERVICES = ["api-gateway", "order-service", "payment-service", "inventory-service"]
FAULTS = ["latency", "errors", "memory_leak", "pool_exhaustion"]
UPSTREAM = {"api-gateway": [], "order-service": ["api-gateway"],
            "payment-service": ["order-service", "api-gateway"], "inventory-service": ["order-service", "api-gateway"]}
CACHE = config.RUNS_DIR / "facts_cache.json"


def load_records() -> list:
    seen = {}
    for line in open(config.ROOT / "evals" / "ground_truth.jsonl"):
        record = json.loads(line)
        seen[record["scenario_id"]] = record
    return [seen[key] for key in sorted(seen)]


async def fetch_facts(records: list) -> dict:
    facts = {}
    async with Client(config.SERVER) as mcp:
        for record in records:
            window = {"start": record["started_at"], "end": record["ended_at"]}
            entry = {}
            for name, key in (("query_metrics", "metrics"), ("get_dependency_graph", "graph")):
                payload, _ = await run_tool(mcp, name, window)
                if "result" in payload:
                    entry[key] = json.loads(json.dumps(payload["result"], default=str))
            facts[record["scenario_id"]] = entry
            print(".", end="", flush=True)
    print()
    return facts


def key_numbers(entry: dict, service: str) -> dict:
    rows = {r["service"]: r for r in (entry.get("metrics") or {}).get("services", [])}
    during = (rows.get(service) or {}).get("during") or {}
    before = (rows.get(service) or {}).get("before") or {}
    ratio = round(during["p95_ms"] / before["p95_ms"], 1) if during.get("p95_ms") and before.get("p95_ms") else None
    return {"p95 ratio": ratio, "error %": during.get("error_pct"),
            "mem MB/min": during.get("memory_growth_mb_per_min"), "pool max": during.get("db_pool_in_use_max")}


def analyse(records: list, facts: dict) -> None:
    def objections(sid, service, fault):
        entry = facts.get(sid) or {}
        return verifier.verify({"root_cause_service": service, "fault_type": fault},
                               entry.get("metrics"), entry.get("graph"))

    usable = [r for r in records if (facts.get(r["scenario_id"]) or {}).get("metrics")]
    print(f"scenarios with data: {len(usable)} of {len(records)}")

    rejected_truth = []
    caught = defaultdict(lambda: [0, 0])                 # category -> [caught, total]
    caught_by_fault = defaultdict(lambda: [0, 0])        # (category, true fault) -> [caught, total]
    rule_hits = Counter()
    for r in usable:
        sid, true_s, true_f = r["scenario_id"], r["root_cause_service"], r["fault_type"]
        found = objections(sid, true_s, true_f)
        if found:
            rejected_truth.append((sid, true_s, true_f, [o["rule"] for o in found], [o["text"] for o in found]))
        for service in SERVICES:
            for fault in FAULTS:
                if (service, fault) == (true_s, true_f):
                    continue
                if service == true_s:
                    category = "right service, wrong fault type"
                elif service in UPSTREAM[true_s] and fault == true_f:
                    category = "blamed a service upstream of the real one (same fault type)"
                else:
                    category = "any other wrong answer"
                found = objections(sid, service, fault)
                hit = 1 if found else 0
                caught[category][0] += hit
                caught[category][1] += 1
                caught_by_fault[(category, true_f)][0] += hit
                caught_by_fault[(category, true_f)][1] += 1
                for o in found:
                    rule_hits[o["rule"]] += 1

    print(f"\n1. TRUE ANSWERS REJECTED: {len(rejected_truth)} of {len(usable)}   (must be 0)")
    for sid, service, fault, rules, texts in rejected_truth:
        print(f"   {sid} {service}/{fault}: {rules}")
        for text in texts:
            print(f"      {text}")

    print("\n2. WRONG ANSWERS CAUGHT (information only, not a target)")
    for category, (hit, total) in caught.items():
        print(f"   {category}: {hit} of {total}  ({100 * hit / total:.0f}%)")
        for fault in FAULTS:
            h, t = caught_by_fault.get((category, fault), (0, 0))
            if t:
                print(f"        when the real fault is {fault}: {h} of {t}")
    print("\n   objections raised on wrong answers, by rule:", dict(rule_hits))

    print("\n3. THE NUMBERS ON THE REAL FAULTY SERVICE, by fault type (min to max over scenarios)")
    ranges = defaultdict(lambda: defaultdict(list))
    for r in usable:
        for name, value in key_numbers(facts[r["scenario_id"]], r["root_cause_service"]).items():
            if value is not None:
                ranges[r["fault_type"]][name].append(value)
    for fault in FAULTS:
        if fault in ranges:
            parts = [f"{name} {min(vals)} to {max(vals)}" for name, vals in ranges[fault].items()]
            print(f"   {fault:16} " + "   ".join(parts))


async def main() -> None:
    records = load_records()
    if CACHE.exists() and "--refresh" not in sys.argv:
        facts = json.loads(CACHE.read_text())
        print(f"using saved numbers from {CACHE.relative_to(config.ROOT)} (add --refresh to fetch again)")
    else:
        print(f"fetching numbers for {len(records)} scenarios ", end="")
        facts = await fetch_facts(records)
        config.RUNS_DIR.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(facts))
    analyse(records, facts)


if __name__ == "__main__":
    asyncio.run(main())