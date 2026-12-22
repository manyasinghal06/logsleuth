"""The LogSleuth MCP server: the toolbox the AI investigates incidents with.

Run it directly (it waits for a client on stdin/stdout) or let a client launch it.
"""
from typing import Literal

from fastmcp import FastMCP

import tool_metrics
import tool_traces
import tool_waterfall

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


if __name__ == "__main__":
    mcp.run()