"""7F: "Break the shop" (live). You pick a failure, the shop really breaks, and the agents investigate it for real.

What happens in one live run (the dashboard shows each phase):
  1. check that the shop is healthy, nothing is already broken and there are free model calls left
  2. INJECT the failure you chose (the same admin call that sandbox/chaos/inject.py makes)
  3. COLLECT: keep it broken for HOLD_SECONDS while the load generator sends customers to the shop
  4. CLEAR the failure and SETTLE for a moment so Prometheus and ClickHouse have the last data points
  5. INVESTIGATE: the agent team gets ONLY the time window. It never learns what you broke.
  6. send the answer, then the answer key (what you broke) as the last event
  7. restore: clear every fault, and restart a service that was leaking memory (leaked memory is not freed otherwise)

The failure list is in failures.py. The chaos helper code is the one you already wrote: sandbox/chaos/lib.py.

Check the setup without clicking anything:   python -m backend.live
"""
import asyncio
import importlib.util
import json
import math
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import replay
from .events import EDGES, LABELS, SERVICES, STAGES, make
from .failures import by_id

ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = ROOT / "agent"
CHAOS_LIB = ROOT / "sandbox" / "chaos" / "lib.py"

MIN_HOLD = 30               # shortest allowed (the page always asks for HOLD_SECONDS)
HOLD_SECONDS = 120          # how long the failure stays on (the benchmark windows are about two minutes too)
SETTLE_SECONDS = 20         # wait after clearing, so the monitoring data of the window has arrived
DAILY_LIMIT = 500           # free model calls per day (Gemini free tier for the Flash-Lite model)
CALLS_PER_RUN = 12          # the most one investigation can use; a run is not started without this much room
TYPICAL_CALLS = 7           # about what a verified investigation really uses (for "runs left")
PACIFIC = ZoneInfo("America/Los_Angeles")
PROM_URL = os.environ.get("PROM_URL", "http://localhost:9090")
MIN_TRAFFIC = 0.5           # requests per second the shop must be getting, or there is nothing for the agents to see

BUSY = False                # only one live run at a time
NEEDS_RESTART = set()       # services that leaked memory and must be restarted to be clean again
RECOVERING = set()          # services being restarted right now


# ---------------------------------------------------------------- the shop

_chaos = None


def chaos_lib():
    """Load sandbox/chaos/lib.py (your own helper code) without installing anything."""
    global _chaos
    if _chaos is None:
        if not CHAOS_LIB.exists():
            raise RuntimeError(f"{CHAOS_LIB.relative_to(ROOT)} was not found")
        spec = importlib.util.spec_from_file_location("logsleuth_chaos_lib", CHAOS_LIB)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _chaos = module
    return _chaos


def shop_state() -> dict:
    """{service: {"up": bool, "fault": "none" | "latency" | ... | None when unreachable}}"""
    lib = chaos_lib()
    state = {}
    for service in lib.SERVICES:
        try:
            state[service] = {"up": True, "fault": lib.call("GET", service, "/admin/fault", timeout=1.5)
                              .get("fault_type", "none")}
        except (OSError, ValueError):
            state[service] = {"up": False, "fault": None}
    return state


def traffic(seconds: int, at: float | None = None):
    """Customer requests per second over the last `seconds` (ending at `at`, a Unix time; default now).
    Returns None when Prometheus cannot be read."""
    params = {"query": f"sum(rate(http_requests_total[{int(seconds)}s]))"}
    if at is not None:
        params["time"] = at
    try:
        with urllib.request.urlopen(f"{PROM_URL}/api/v1/query?{urllib.parse.urlencode(params)}", timeout=3) as reply:
            result = json.load(reply)["data"]["result"]
    except (OSError, ValueError, KeyError):
        return None
    values = [float(row["value"][1]) for row in result]
    values = [v for v in values if not (math.isnan(v) or math.isinf(v))]
    return round(sum(values), 2) if values else 0.0


START_TRAFFIC = ["docker", "compose", "--profile", "traffic", "up", "-d", "locust"]
NO_TRAFFIC = ("No customers are using the shop right now ({rate} requests per second), so there would be nothing for "
              "the agents to find. Start the load generator: docker compose --profile traffic up -d locust")


def ensure_traffic():
    """Customer traffic (requests/s). If nobody is using the shop, start the load generator (Locust) and wait for it."""
    rate = traffic(30)
    if rate is None or rate >= MIN_TRAFFIC:
        return rate
    try:
        subprocess.run(START_TRAFFIC, cwd=ROOT, capture_output=True, timeout=90)
    except (OSError, subprocess.SubprocessError):
        return rate
    deadline = time.time() + 45
    while time.time() < deadline:
        time.sleep(3)
        now = traffic(15)
        if now is not None and now >= MIN_TRAFFIC:
            return now
    return traffic(30)


def restore_all() -> dict:
    """Clear every fault; restart services that leaked memory. Safe to call at any time."""
    lib = chaos_lib()
    faults = {}
    for service in lib.SERVICES:
        try:
            lib.clear_fault(service)
            faults[service] = lib.get_fault(service).get("fault_type", "none")
        except (OSError, ValueError):
            faults[service] = "unreachable"
    todo = sorted(NEEDS_RESTART)
    if todo:
        RECOVERING.update(todo)
        try:
            lib.restart(todo)
        finally:
            RECOVERING.difference_update(todo)
            NEEDS_RESTART.difference_update(todo)
    return {"faults": faults, "restarted": todo}


# ---------------------------------------------------------------- limits

def budget() -> dict:
    """Free model calls used today (Pacific date: Google's daily limit resets at midnight there)."""
    log = ROOT / "agent" / "runs" / "usage_log.jsonl"
    used = 0
    if log.exists():
        today = datetime.now(PACIFIC).date()
        for line in open(log):
            try:
                if datetime.fromisoformat(json.loads(line)["time"]).astimezone(PACIFIC).date() == today:
                    used += 1
            except (ValueError, KeyError):
                continue
    return {"used": used, "limit": DAILY_LIMIT, "runs_left": max(0, (DAILY_LIMIT - used) // TYPICAL_CALLS)}


def _agent_path() -> None:
    if str(AGENT_DIR) not in sys.path:
        sys.path.insert(0, str(AGENT_DIR))


def key_problem():
    """None when the Gemini key and model are set in .env, otherwise a plain-words message."""
    _agent_path()
    try:
        import config
        config.require_key()
    except SystemExit as stop:
        return str(stop)
    except Exception as problem:
        return f"The agent code could not be loaded: {type(problem).__name__}: {problem}"
    return None


def problem_before_start(start_traffic: bool = False, idle_is_ok: bool = False):
    """Why a live run cannot start now (plain words), or None. With start_traffic the load generator is started if needed."""
    try:
        shop = shop_state()
    except RuntimeError as problem:
        return str(problem)
    down = [name for name, info in shop.items() if not info["up"]]
    if down:
        return f"Cannot reach {', '.join(down)}. Is the shop running? Start it with: docker compose up -d --wait"
    on = [f"{name} ({info['fault']})" for name, info in shop.items() if info["fault"] != "none"]
    if on:
        return f"A failure is already switched on: {', '.join(on)}. Press Restore first."
    if RECOVERING:
        return f"{', '.join(sorted(RECOVERING))} is restarting. Wait a few seconds."
    rate = ensure_traffic() if start_traffic else traffic(30)
    if rate is None:
        return f"Cannot read Prometheus at {PROM_URL}. Is the monitoring running? docker compose up -d --wait"
    if rate < MIN_TRAFFIC and not idle_is_ok:
        return NO_TRAFFIC.format(rate=rate)
    if problem := key_problem():
        return problem
    left = DAILY_LIMIT - budget()["used"]
    if left < CALLS_PER_RUN:
        return (f"Only {left} free model calls are left today. The limit resets at midnight Pacific time "
                "(about 1:30 pm India time in winter).")
    return None


async def status() -> dict:
    """For the dashboard: is the shop up, can a run start, how many free runs are left."""
    try:
        shop = await asyncio.to_thread(shop_state)
        problem = None if BUSY else await asyncio.to_thread(problem_before_start, False, True)   # no customers yet is fine: Break now starts them
    except RuntimeError as broken:
        shop, problem = {}, str(broken)
    return {"shop": shop, "busy": BUSY, "traffic_rps": await asyncio.to_thread(traffic, 30), "recovering": sorted(RECOVERING), "ready": problem is None and not BUSY,
            "problem": problem, "budget": budget(), "hold_seconds": HOLD_SECONDS}


# ---------------------------------------------------------------- events from the agent team

def phase(name: str, message: str, elapsed: int = 0, total: int = 0, **extra):
    return make("live_phase", phase=name, message=message, elapsed=elapsed, total=total, **extra)


class Tracker:
    """Turns each finished step of the agent team into dashboard events.

    LangGraph tells us "this node just finished, and this is what it produced". We keep a running copy of the state,
    and from each message we make the same events that the replay makes from a saved run (tool calls, suspects, the
    stage summary), then announce which stage starts next.
    """

    def __init__(self, version: str, start: str, end: str, scenario_id: str, max_revisions: int = 1):
        self.version, self.start, self.end, self.scenario_id = version, start, end, scenario_id
        self.max_revisions = max_revisions
        self.state = {"steps": [], "usage_log": [], "attempts": [], "triage": {}, "metrics_report": "",
                      "trace_report": "", "conclusion": None, "final_text": "", "objections": [], "revisions": 0}
        self.analysts_done = set()

    def feed(self, node: str, update) -> list:
        update = update or {}
        for key, value in update.items():
            if key in ("steps", "usage_log", "attempts"):
                self.state[key] = self.state[key] + list(value)
            else:
                self.state[key] = value
        handler = getattr(self, "_" + node, None)
        return handler(update) if handler else []

    # small helpers
    def _begin(self, step):
        return make("step_started", step=step, label=LABELS[step])

    def _usage(self, node):
        return replay.usage_for({"usage_by_node": self.state["usage_log"]}, node)

    def _tools(self, step, update):
        return [replay.tool_event(step, record)[0] for record in update.get("steps", []) if record.get("agent") == step]

    def _suspect(self, step, found, rank=1):
        if not found or found["service"] not in SERVICES:
            return []
        return [make("suspect_update", step=step, service=found["service"], fault_type=found.get("fault_type"),
                     confidence=found.get("confidence"), rank=rank)]

    # one handler per stage of the graph
    def _triage(self, update):
        out = self._tools("triage", update)
        note = self.state["triage"] or {}
        for rank, item in enumerate(note.get("suspects", []), 1):
            out += self._suspect("triage", {"service": item["service"]}, rank)
        out.append(make("step_finished", step="triage", summary={"suspects": note.get("suspects", []),
                                                                  "symptoms": note.get("symptoms", [])},
                        **self._usage("triage")))
        return out + [self._begin("metrics_agent"), self._begin("trace_agent")]

    def _analyst(self, name, report_key, update):
        report = self.state[report_key]
        out = self._tools(name, update) + self._suspect(name, replay.suspect_from_report(report))
        out.append(make("step_finished", step=name, summary={"report": report}, **self._usage(name)))
        self.analysts_done.add(name)
        if len(self.analysts_done) == 2:
            out.append(self._begin("conclude"))
        return out

    def _metrics_agent(self, update):
        return self._analyst("metrics_agent", "metrics_report", update)

    def _trace_agent(self, update):
        return self._analyst("trace_agent", "trace_report", update)

    def _answer_events(self, step):
        claim = self.state["conclusion"]
        lead = replay.answer_summary(claim) if claim else {"service": None, "fault_type": None, "confidence": None}
        out = self._suspect(step, lead)
        out.append(make("step_finished", step=step, summary={"answer": lead, "evidence": (claim or {}).get("evidence", [])},
                        **self._usage(step)))
        return out

    def _conclude(self, update):
        out = self._answer_events("conclude")
        return out + ([self._begin("verify")] if self.version == "verified" else [])

    def _verify(self, update):
        objections = update.get("objections") or []
        shown = [{"rule": o.get("rule"), "text": o.get("text")} for o in objections]
        out = [make("step_finished", step="verify", summary={"passed": not objections, "objections": shown},
                    model_calls=0, tokens=0)]
        if objections and self.state["revisions"] < self.max_revisions:
            out.append(self._begin("reconsider"))
        return out

    def _reconsider(self, update):
        return self._answer_events("reconsider") + [self._begin("verify")]

    def final_run(self, key: dict) -> dict:
        """The finished run in the same shape as the saved run files (agent/runs/batch/*.json)."""
        _agent_path()
        import multi_agent
        run = multi_agent.package(self.state)
        if self.version == "verified":
            attempts = self.state["attempts"]
            run["verification"] = {"attempts": attempts, "revised": len(attempts) > 1,
                                   "unresolved": self.state["objections"]}
        return {"scenario_id": self.scenario_id, "window": [self.start, self.end], **run, "key": key}


async def agent_events(version: str, start: str, end: str, failure: dict, scenario_id: str):
    """Run the agent team for real and yield (event name, data). It receives the window only, never `failure`."""
    _agent_path()
    import config
    import llm
    import loop
    import multi_agent
    import tracing
    import verified_agent
    from fastmcp import Client

    config.require_key()
    key = {"service": failure["service"], "fault_type": failure["fault_type"]}
    yield make("run_started", scenario_id=scenario_id, start=start, end=end, agent=version, mode="live",
               model=config.MODEL, stages=STAGES[version], services=SERVICES, edges=EDGES)

    tracing.init()                                         # Langfuse tracing if the keys are in .env, else nothing
    llm_client = tracing.wrap_genai(llm.make_client())
    async with Client(config.SERVER) as raw_mcp:
        mcp = tracing.wrap_mcp(raw_mcp)
        with tracing.run(f"live investigation {scenario_id} ({version})", input={"window": [start, end]},
                         tags=["logsleuth", version, "live"],
                         metadata={"scenario": scenario_id, "agent": version, "model": config.MODEL}) as root:
            if version == "single":
                yield make("step_started", step="investigator", label=LABELS["investigator"])
                result = await loop.investigate(llm_client, mcp, start, end)
                final = {"scenario_id": scenario_id, "window": [start, end], **result, "key": key}
                for (name, data), _pause in replay.events_from_run(final, "single", scenario_id)[2:]:
                    yield name, data                       # tool calls, step_finished, final_answer, done
            else:
                module = verified_agent if version == "verified" else multi_agent
                graph = module.build_graph(llm_client, mcp, await mcp.list_tools())
                first = multi_agent.first_state(start, end)
                if version == "verified":
                    first.update(revisions=0, objections=[], attempts=[])
                tracker = Tracker(version, start, end, scenario_id, verified_agent.MAX_REVISIONS)
                yield tracker._begin("triage")
                async for chunk in graph.astream(first, config={"recursion_limit": 40}, stream_mode="updates"):
                    for node, update in chunk.items():
                        for event in tracker.feed(node, update):
                            yield event
                final = tracker.final_run(key)
                for (name, data), _pause in replay.events_from_run(final, version, scenario_id)[-2:]:
                    yield name, data                       # final_answer, done (the key is revealed here)
            if root is not None:
                root.update(output=final.get("final_text"))
                comment = f"key: {key['fault_type']} on {key['service']}"
                right_service = final["answer"]["service"] == key["service"]
                right_type = final["answer"]["fault_type"] == key["fault_type"]
                tracing.score("service_correct", right_service, comment)
                tracing.score("fault_type_correct", right_type, comment)
                tracing.score("both_correct", right_service and right_type, comment)
    tracing.flush()
    try:                                                   # keep the run so it can be replayed later
        folder = ROOT / "agent" / "runs" / "live"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{scenario_id}-{version}.json").write_text(json.dumps(final, indent=1, default=str))
    except OSError:
        pass


# ---------------------------------------------------------------- the whole live run

def utc_now() -> str:
    return chaos_lib().utc_now()


async def run_live(failure_id: str, version: str, hold: int = HOLD_SECONDS):
    """Yield (event name, data) for one whole live run. Always restores the shop at the end."""
    global BUSY
    failure = by_id(failure_id)
    if failure is None:
        yield make("error", message=f"Unknown failure '{failure_id}'.")
        return
    if BUSY:
        yield make("error", message="Another live run is already in progress. Press Restore to stop it.")
        return
    BUSY = True
    injected = False
    try:
        yield phase("preparing", "Checking the shop and making sure customers are using it…")
        problem = await asyncio.to_thread(problem_before_start, True)
        if problem:
            yield make("error", message=problem)
            return

        lib = chaos_lib()
        shown = {"id": failure["id"], "title": failure["title"], "story": failure["story"],
                 "service": failure["service"], "fault_type": failure["fault_type"]}
        yield phase("injecting", f"Breaking {failure['service']}…", 0, hold, failure=shown)
        try:
            await asyncio.to_thread(lib.set_fault, failure["service"], failure["payload"])
        except OSError as problem:
            yield make("error", message=f"Could not break {failure['service']}: {problem}")
            return
        injected = True
        if failure["fault_type"] == "memory_leak":
            NEEDS_RESTART.add(failure["service"])
        start = lib.utc_now()
        scenario_id = "live-" + datetime.now(PACIFIC).strftime("%Y%m%d-%H%M%S")

        began = time.monotonic()
        while (elapsed := time.monotonic() - began) < hold:
            yield phase("collecting", f"Customers are using the broken shop… {int(elapsed)} of {hold} s",
                        int(elapsed), hold)
            await asyncio.sleep(min(2.0, hold - elapsed))

        end = lib.utc_now()
        end_unix = time.time()
        await asyncio.to_thread(lib.clear_fault, failure["service"])
        began = time.monotonic()
        while (elapsed := time.monotonic() - began) < SETTLE_SECONDS:
            yield phase("settling", "Failure removed. Waiting for the last monitoring data to arrive…",
                        int(elapsed), SETTLE_SECONDS)
            await asyncio.sleep(min(2.0, SETTLE_SECONDS - elapsed))

        seen = await asyncio.to_thread(traffic, hold, end_unix)       # no data in the window = nothing to investigate
        if seen is None or seen < MIN_TRAFFIC:
            yield make("error", message="No customer traffic was recorded while the shop was broken, so the agents "
                                        "would have nothing to analyse. No model calls were used. "
                                        + ("Check that the load generator is running: docker compose --profile traffic up -d locust" if seen is not None
                                           else f"(Prometheus could not be read at {PROM_URL}.)"))
            return
        yield phase("investigating", "The agents are looking at the monitoring data. They were told only the time window.")
        async for event in agent_events(version, start, end, failure, scenario_id):
            yield event
    except asyncio.CancelledError:
        raise                                               # the page closed the stream (Stop / Restore)
    except SystemExit as stop:                              # the model code stops this way when the daily limit is hit
        yield make("error", message=str(stop))
    except Exception as problem:
        yield make("error", message=f"The live run failed: {type(problem).__name__}: {problem}")
    finally:
        BUSY = False
        if injected:                                        # in a thread: this must not wait or be cancelled
            threading.Thread(target=restore_all, daemon=True).start()


if __name__ == "__main__":                                   # python -m backend.live
    print("Live-run check (nothing is broken by this)\n")
    try:
        for name, info in shop_state().items():
            print(f"  {name:<18} {'up' if info['up'] else 'NOT REACHABLE':<14} fault: {info['fault']}")
    except RuntimeError as error:
        print("  ", error)
    print("\nbudget:", budget())
    problem = problem_before_start()
    print("\n" + ("READY: a live run can start." if problem is None else f"NOT READY: {problem}"))
