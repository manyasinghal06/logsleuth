"""6F: run one agent version over many scenarios, score every run against the answer key, save the results.

    python agent/batch.py verified --quick            8 scenarios (2 for each fault type)
    python agent/batch.py single   --quick
    python agent/batch.py verified --all              all 50 scenarios
    python agent/batch.py verified --ids s03,s06      only these
    python agent/batch.py verified --all --runs 3     every scenario up to 3 times (for run-to-run variance)

Versions:  single = 6A (one agent with tools),  multi = 6C (triage + two analysts + lead),
           verified = 6D (6C plus the rule checker). The verified runs also contain the 6C answer (the first answer
           before the checker), so a separate 'multi' batch is not needed: same investigation, with and without checker.

The batch can be stopped (Ctrl+C) and started again with the same command: finished runs are skipped.
The model never sees the answer key. It is used only after each run, to score it.
Results: evals/agent_results.jsonl (small, goes into git).  Full run records: agent/runs/batch/ (not in git).
"""
import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastmcp import Client

import config
import llm
import tracing

VERSIONS = ("single", "multi", "verified")
RESULTS = config.ROOT / "evals" / "agent_results.jsonl"
BATCH_DIR = config.RUNS_DIR / "batch"
PACIFIC = ZoneInfo("America/Los_Angeles")
MOST_CALLS_ONE_RUN = 12            # a run may need up to this many model calls; do not start one without room


def get_investigate(version: str):
    if version == "single":
        import loop
        return loop.investigate
    if version == "multi":
        import multi_agent
        return multi_agent.investigate
    import verified_agent
    return verified_agent.investigate


def load_scenarios() -> list:
    return [json.loads(line) for line in open(config.ROOT / "evals" / "ground_truth.jsonl") if line.strip()]


def choose(scenarios: list, args) -> list:
    by_id = {s["scenario_id"]: s for s in scenarios}
    if args.ids:
        ids = [i.strip() for i in args.ids.split(",") if i.strip()]
        unknown = [i for i in ids if i not in by_id]
        if unknown:
            sys.exit(f"Unknown scenario id(s): {', '.join(unknown)}")
        return [by_id[i] for i in ids]
    if args.all:
        return [by_id[i] for i in sorted(by_id)]
    picked = []                                      # --quick: the first two (by id) of each fault type
    for fault in sorted({s["fault_type"] for s in scenarios}):
        picked += sorted((s for s in scenarios if s["fault_type"] == fault), key=lambda s: s["scenario_id"])[:2]
    return sorted(picked, key=lambda s: s["scenario_id"])


def read_results() -> list:
    if not RESULTS.exists():
        return []
    return [json.loads(line) for line in open(RESULTS) if line.strip()]


def calls_today() -> int:
    """Model calls made today by Pacific time (the free daily limit resets at midnight there)."""
    log = config.RUNS_DIR / "usage_log.jsonl"
    if not log.exists():
        return 0
    today = datetime.now(PACIFIC).date()
    return sum(1 for line in open(log)
               if datetime.fromisoformat(json.loads(line)["time"]).astimezone(PACIFIC).date() == today)


def verifier_summary(result: dict, scenario: dict):
    """For the verified version: what the first answer was, what the checker said, whether it changed anything."""
    check = result.get("verification")
    if not check:
        return None
    rule = lambda o: o["rule"] if isinstance(o, dict) else str(o)
    attempts = check["attempts"]
    first = attempts[0]["answer"] if attempts else None
    return {"first_service": first and first["root_cause_service"],
            "first_fault_type": first and first["fault_type"],
            "first_both_ok": bool(first) and first["root_cause_service"] == scenario["root_cause_service"]
                             and first["fault_type"] == scenario["fault_type"],
            "objections": [rule(o) for o in (attempts[0]["objections"] if attempts else [])],
            "revised": check["revised"],
            "unresolved": [rule(o) for o in check["unresolved"]]}


async def one_run(version: str, investigate, llm_client, scenario: dict, run_no: int) -> dict:
    sid = scenario["scenario_id"]
    start, end = scenario["started_at"], scenario["ended_at"]
    began = time.time()
    async with Client(config.SERVER) as raw_mcp:
        mcp = tracing.wrap_mcp(raw_mcp)
        with tracing.run(f"investigation {sid} ({version})", input={"window": [start, end]},
                         tags=["logsleuth", version, sid, "batch"],
                         metadata={"scenario": sid, "agent": version, "run": run_no, "model": config.MODEL}) as root:
            result = await investigate(llm_client, mcp, start, end)
            a = result["answer"]
            service_ok = a["service"] == scenario["root_cause_service"]
            type_ok = a["fault_type"] == scenario["fault_type"]
            if root is not None:                     # the answer key is added AFTER the run, as scores
                root.update(output=result["final_text"])
                key = f"key: {scenario['fault_type']} on {scenario['root_cause_service']}"
                tracing.score("service_correct", service_ok, key)
                tracing.score("fault_type_correct", type_ok, key)
                tracing.score("both_correct", service_ok and type_ok, key)
    u = result["usage"]
    record = {"version": version, "scenario_id": sid, "run": run_no, "model": config.MODEL,
              "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "service": a["service"], "fault_type": a["fault_type"],
              "key_service": scenario["root_cause_service"], "key_fault_type": scenario["fault_type"],
              "service_ok": service_ok, "type_ok": type_ok, "both_ok": service_ok and type_ok,
              "model_calls": u["model_calls"], "prompt_tokens": u["prompt_tokens"],
              "answer_tokens": u["answer_tokens"], "thinking_tokens": u["thinking_tokens"],
              "tool_calls": len(result["steps"]), "seconds": round(time.time() - began, 1),
              "forced_stop": bool(result.get("forced_stop")), "error": None}
    extra = verifier_summary(result, scenario)
    if extra:
        record["verifier"] = extra
    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    (BATCH_DIR / f"{version}-{sid}-run{run_no}.json").write_text(json.dumps(
        {"window": [start, end], **result, "key": {"service": scenario["root_cause_service"],
                                                   "fault_type": scenario["fault_type"]}}, indent=1, default=str))
    return record


def append_result(record: dict) -> None:
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    with open(RESULTS, "a") as f:
        f.write(json.dumps(record) + "\n")


def pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "-"


def summarize(version: str) -> None:
    rows = [r for r in read_results() if r["version"] == version and not r.get("error")]
    if not rows:
        return
    n = len(rows)
    both, typ, svc = (sum(r[k] for r in rows) for k in ("both_ok", "type_ok", "service_ok"))
    print(f"\nSo far for '{version}': {n} finished runs ({len({r['scenario_id'] for r in rows})} scenarios)")
    print(f"  both right {pct(both, n)}   fault type right {pct(typ, n)}   service right {pct(svc, n)}")
    print(f"  average per run: {sum(r['model_calls'] for r in rows) / n:.1f} model calls, "
          f"{sum(r['seconds'] for r in rows) / n:.0f} s")
    checked = [r for r in rows if r.get("verifier")]
    if checked:
        first = sum(r["verifier"]["first_both_ok"] for r in checked)
        changed = [r for r in checked if r["verifier"]["revised"]]
        print(f"  the same runs WITHOUT the checker (first answers): both right {pct(first, len(checked))}")
        print(f"  the checker objected in {sum(bool(r['verifier']['objections']) for r in checked)} runs "
              f"and the answer changed in {len(changed)}")


async def main(args) -> None:
    config.require_key()
    investigate = get_investigate(args.version)
    chosen = choose(load_scenarios(), args)
    done = {(r["version"], r["scenario_id"], r["run"]) for r in read_results() if not r.get("error")}
    todo = [(run_no, s) for run_no in range(1, args.runs + 1) for s in chosen
            if (args.version, s["scenario_id"], run_no) not in done]
    print(f"Version '{args.version}': {len(chosen)} scenarios x {args.runs} run(s); "
          f"{len(done & {(args.version, s['scenario_id'], r) for s in chosen for r in range(1, args.runs + 1)})} "
          f"already done, {len(todo)} to do.")
    print(f"Model calls used so far today: {calls_today()} (daily limit about {args.daily_limit}). "
          f"This batch stops after {args.max_calls} calls.")
    use_trace = tracing.init() if args.trace else False
    print("tracing:", "on (Langfuse)" if use_trace else "off", "\n")
    if not todo:
        summarize(args.version)
        return
    llm_client = tracing.wrap_genai(llm.make_client())
    used = 0
    for number, (run_no, scenario) in enumerate(todo, 1):
        sid = scenario["scenario_id"]
        if used >= args.max_calls:
            print(f"\nStopped: this batch used {used} model calls (limit {args.max_calls}). "
                  "Run the same command again to continue.")
            break
        if calls_today() + MOST_CALLS_ONE_RUN > args.daily_limit:
            print(f"\nStopped: not enough free calls left today for another whole investigation "
                  f"({calls_today()} used). Run the same command again after the daily reset "
                  "(about 12:30 pm India time).")
            break
        print(f"--- [{number}/{len(todo)}] {sid}  {args.version}  run {run_no}")
        try:
            record = await one_run(args.version, investigate, llm_client, scenario, run_no)
        except (Exception, SystemExit) as error:
            text = str(error)
            if "Daily request limit" in text:
                print(f"\nStopped: {text}")
                break
            print(f"=> {sid} FAILED ({type(error).__name__}: {text[:200]}). Saved as an error; it will be retried next time.")
            append_result({"version": args.version, "scenario_id": sid, "run": run_no,
                           "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                           "error": f"{type(error).__name__}: {text[:300]}"})
            continue
        finally:
            if use_trace:
                tracing.flush()
        used += record["model_calls"]
        append_result(record)
        verdict = ("RIGHT" if record["service_ok"] else "WRONG") + "/" + ("RIGHT" if record["type_ok"] else "WRONG")
        print(f"=> {sid}: {record['service']} / {record['fault_type']}   service/type {verdict}   "
              f"{record['model_calls']} calls, {record['seconds']:.0f} s   (key: {record['key_service']} / "
              f"{record['key_fault_type']})")
    summarize(args.version)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run an agent version over many scenarios and score it.")
    parser.add_argument("version", choices=VERSIONS)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--quick", action="store_true", help="8 scenarios, 2 per fault type")
    group.add_argument("--all", action="store_true", help="all scenarios")
    group.add_argument("--ids", help="comma-separated scenario ids, for example s03,s06")
    parser.add_argument("--runs", type=int, default=1, help="how many times to run each scenario (default 1)")
    parser.add_argument("--max-calls", type=int, default=250, help="stop this batch after this many model calls")
    parser.add_argument("--daily-limit", type=int, default=500, help="your free model calls per day")
    parser.add_argument("--trace", action="store_true", help="send every run to Langfuse (about 20 units each)")
    asyncio.run(main(parser.parse_args()))