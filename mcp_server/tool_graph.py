"""Tool 5: get_dependency_graph. Who calls whom, and how those calls behaved, built from the traces."""
from backends import ch_query
from timeutil import parse_window, to_iso
from tool_metrics import SERVICES
from tool_traces import ERROR   # "failed" = error status that is not a plain 4xx answer

PARENT_LOOKBACK_S = 10   # a parent span can start a little before the window opens
OUTLIVE_NS = 5_000_000   # callee ends more than 5 ms after the caller ended = the caller gave up waiting

_SPANS = f"""
    (SELECT TraceId, SpanId, ParentSpanId, ServiceName, Duration,
            {ERROR} AS failed,
            toUnixTimestamp64Nano(Timestamp) + Duration AS end_ns,
            Timestamp
     FROM otel.otel_traces
     WHERE Timestamp >= fromUnixTimestamp64Milli({{lo_ms:Int64}})
       AND Timestamp <  fromUnixTimestamp64Milli({{hi_ms:Int64}}))"""

EDGES_SQL = f"""
    SELECT p.ServiceName AS caller,
           c.ServiceName AS callee,
           count() AS calls,
           countIf(p.failed) AS caller_failed,
           countIf(c.failed) AS callee_failed,
           countIf(c.end_ns > p.end_ns + {OUTLIVE_NS}) AS callee_outlived_caller,
           quantile(0.95)(p.Duration) / 1000000 AS caller_p95_ms,
           quantile(0.95)(c.Duration) / 1000000 AS callee_p95_ms
    FROM {_SPANS} AS c
    INNER JOIN {_SPANS} AS p ON c.TraceId = p.TraceId AND c.ParentSpanId = p.SpanId
    WHERE c.ServiceName != p.ServiceName
      AND c.Timestamp >= fromUnixTimestamp64Milli({{start_ms:Int64}})
    GROUP BY caller, callee"""


def _edges(start_s: float, end_s: float) -> dict:
    """{(caller, callee): numbers} for calls whose callee span started inside [start_s, end_s)."""
    params = {"lo_ms": int((start_s - PARENT_LOOKBACK_S) * 1000), "hi_ms": int(end_s * 1000),
              "start_ms": int(start_s * 1000)}
    seconds = end_s - start_s
    out = {}
    for r in ch_query(EDGES_SQL, params):
        calls = r["calls"]
        pct = lambda n: round(100 * n / calls, 1)
        out[(r["caller"], r["callee"])] = {
            "calls_per_s": round(calls / seconds, 2),
            "calls": calls,
            "caller_saw_failure_pct": pct(r["caller_failed"]),
            "callee_failed_pct": pct(r["callee_failed"]),
            "callee_outlived_caller_pct": pct(r["callee_outlived_caller"]),
            "caller_p95_ms": round(r["caller_p95_ms"], 1),
            "callee_p95_ms": round(r["callee_p95_ms"], 1),
        }
    return out


def get_dependency_graph(start: str, end: str, baseline_seconds: int = 45) -> dict:
    start_s, end_s = parse_window(start, end)
    if end_s - start_s < 15:
        raise ValueError("The window must be at least 15 seconds long.")
    if not 15 <= baseline_seconds <= 600:
        raise ValueError("baseline_seconds must be between 15 and 600.")
    during = _edges(start_s, end_s)
    before = _edges(start_s - baseline_seconds, start_s)

    order = {name: i for i, name in enumerate(SERVICES)}
    edges = []
    for key in sorted(set(during) | set(before), key=lambda k: (order.get(k[0], 9), order.get(k[1], 9))):
        d, b = during.get(key), before.get(key)
        entry = {"caller": key[0], "callee": key[1], "during": d, "before": b}
        if b and not d:
            entry["note"] = "calls were made BEFORE the window but none during it"
        elif b and d and d["calls_per_s"] < 0.5 * b["calls_per_s"]:
            entry["note"] = (f"call rate fell from {b['calls_per_s']} to {d['calls_per_s']} per second")
        elif d and not b:
            entry["note"] = "no calls before the window; this edge is new"
        edges.append(entry)
    return {
        "window": {"start": to_iso(start_s), "end": to_iso(end_s)},
        "baseline": {"start": to_iso(start_s - baseline_seconds), "end": to_iso(start_s)},
        "edges": edges,
        "units": ("Each edge is one service calling another. caller_saw_failure_pct = share of calls where the "
                  "caller's own call span failed (error or timeout); callee_failed_pct = share where the called "
                  "service's span failed; callee_outlived_caller_pct = share where the called service kept "
                  "working after the caller gave up (timeouts). p95 values are in ms. calls_per_s is the "
                  "call rate."),
    }