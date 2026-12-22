"""The LogSleuth MCP server: the toolbox the AI investigates incidents with.

Run it directly (it waits for a client on stdin/stdout) or let a client launch it.
"""
from typing import Literal

from fastmcp import FastMCP

import tool_metrics
import tool_traces
import tool_waterfall
import tool_logs
import tool_graph

mcp = FastMCP("logsleuth")


@mcp.tool
def query_metrics(start: str, end: str, baseline_seconds: int = 45, service: str | None = None) -> dict:
    """Show per-service health numbers for a time window, next to the quiet period just before it.

    For each service (api-gateway, order-service, payment-service, inventory-service) it returns
    requests per second, the share of 5xx errors, p95 response time, memory and its growth trend,
    and database-pool use, once DURING the window and once in the BEFORE period, plus how much
    each number changed. Use it first to see which services look different from normal.
    Times are ISO 8601 in UTC, e.g. 2026-12-20T12:00:00Z. The window can be at most 60 minutes.
    """
    return tool_metrics.query_metrics(start, end, baseline_seconds, service)


@mcp.tool
def find_traces(start: str, end: str, kind: Literal["slow", "failing"] = "failing",
                service: str | None = None, min_duration_ms: float = 500, limit: int = 10) -> dict:
    """List example requests (traces) in a time window that were slow or that failed.

    kind="failing" returns traces containing at least one server-side failure (5xx answer, exception
    or timeout), earliest first. Normal 4xx answers such as out-of-stock (409) or unknown item (404)
    are NOT counted as failures.
    kind="slow" returns traces whose total time is at least min_duration_ms, slowest first.
    Optionally keep only traces that touch one service. Each trace shows its id, total time,
    span count and which services had errors. Also reports how many traces matched in total.
    Times are ISO 8601 in UTC, e.g. 2026-12-20T12:00:00Z. At most 20 traces are returned.
    """
    return tool_traces.find_traces(start, end, kind, service, min_duration_ms, limit)


@mcp.tool
def get_trace_waterfall(trace_id: str) -> dict:
    """Show every span of ONE request (trace) as an indented tree with timing.

    For each span it gives the service, the operation, when it started (ms after the first span),
    its total duration, its SELF time (time spent in the span itself, not waiting for its children),
    its outcome (ok, failed, or a normal 4xx rejection) and the HTTP status. It also highlights the
    spans with the largest self time and the failing spans that have no failing child. A note
    "ends AFTER its parent ended" means the caller stopped waiting (a timeout) while the called
    service kept working. Get trace ids from find_traces.
    """
    return tool_waterfall.get_trace_waterfall(trace_id)

@mcp.tool
def get_logs(service: str, start: str, end: str,
             min_level: Literal["INFO", "WARNING", "ERROR"] = "WARNING",
             trace_id: str | None = None, limit: int = 20) -> dict:
    """Read the application log lines of ONE service for a time window.

    Returns how many lines the service wrote at each level, the most common message patterns
    among lines at or above min_level (with counts and an example), and the first matching lines.
    Optionally keep only lines that mention one trace id. Use it to read the actual error message
    (for example an exception, a pool timeout or an injected failure) after metrics and traces
    have pointed at a service. Times are ISO 8601 in UTC. At most 50 lines are returned.
    """
    return tool_logs.get_logs(service, start, end, min_level, trace_id, limit)

@mcp.tool
def get_dependency_graph(start: str, end: str, baseline_seconds: int = 45) -> dict:
    """Show which service calls which, and how each of those calls behaved, for a time window.

    Built from the traces. For every caller -> callee pair it gives the call rate, the share of calls
    where the caller saw a failure, the share where the called service itself failed, the share where
    the called service kept working after the caller gave up (a timeout), and p95 times seen by each
    side. Everything is shown DURING the window and in the BEFORE period, so a pair that stopped
    being called stands out. Use it to see which service is the origin of a failure and which
    ones only passed it on. Times are ISO 8601 in UTC. The window can be at most 60 minutes.
    """
    return tool_graph.get_dependency_graph(start, end, baseline_seconds)

if __name__ == "__main__":
    mcp.run()