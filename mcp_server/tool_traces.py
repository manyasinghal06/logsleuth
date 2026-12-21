"""Tool 2: find_traces. Lists slow or failing requests (traces) in a time window."""
from typing import Literal

from backends import ch_query
from timeutil import parse_window, to_iso

# The HTTP status of a span, read from either spelling of the attribute (0 when the span has none).
HTTP_STATUS = ("greatest(toUInt16OrZero(SpanAttributes['http.status_code']), "
               "toUInt16OrZero(SpanAttributes['http.response.status_code']))")
# A failing span has an error status BUT is not a plain 4xx answer. Out-of-stock (409) and
# unknown-item (404) replies are normal business results, not failures of the system.
ERROR = (f"(StatusCode IN ('Error', 'STATUS_CODE_ERROR') "
         f"AND NOT ({HTTP_STATUS} BETWEEN 400 AND 499))")  # works with either spelling of the status


def _inner_sql(kind: str, service: str | None) -> str:
    """One row per trace in the window, keeping only slow ones or failing ones.
    Only fixed text is chosen here; every value the AI supplies goes in as a {parameter}."""
    conditions = ["root_ms >= {min_ms:Float64}"] if kind == "slow" else ["error_spans > 0"]
    if service:
        conditions.append("has(services, {svc:String})")
    return f"""
        SELECT TraceId AS trace_id,
               min(Timestamp) AS started,
               maxIf(Duration, ParentSpanId = '') / 1000000 AS root_ms,
               anyIf(SpanName, ParentSpanId = '') AS root_span,
               count() AS spans,
               countIf({ERROR}) AS error_spans,
               groupUniqArray(ServiceName) AS services,
               groupUniqArrayIf(ServiceName, {ERROR}) AS error_services
        FROM otel.otel_traces
        WHERE Timestamp >= fromUnixTimestamp64Milli({{start_ms:Int64}})
          AND Timestamp <= fromUnixTimestamp64Milli({{end_ms:Int64}})
        GROUP BY TraceId
        HAVING {' AND '.join(conditions)}"""


def find_traces(start: str, end: str, kind: Literal["slow", "failing"] = "failing",
                service: str | None = None, min_duration_ms: float = 500, limit: int = 10) -> dict:
    start_s, end_s = parse_window(start, end)
    limit = max(1, min(int(limit), 20))
    params = {"start_ms": int(start_s * 1000), "end_ms": int(end_s * 1000)}
    if kind == "slow":
        params["min_ms"] = float(min_duration_ms)
    if service:
        params["svc"] = service

    inner = _inner_sql(kind, service)
    order = "root_ms DESC" if kind == "slow" else "started ASC"
    total = ch_query(
        "SELECT uniqExact(TraceId) AS n FROM otel.otel_traces "
        "WHERE Timestamp >= fromUnixTimestamp64Milli({start_ms:Int64}) "
        "AND Timestamp <= fromUnixTimestamp64Milli({end_ms:Int64})", params)[0]["n"]
    matching = ch_query(f"SELECT count() AS n FROM ({inner})", params)[0]["n"]
    rows = ch_query(
        f"""SELECT trace_id,
                   formatDateTime(started, '%Y-%m-%dT%H:%i:%SZ', 'UTC') AS started_at,
                   round(root_ms, 1) AS duration_ms, root_span, spans, error_spans, services, error_services
            FROM ({inner}) ORDER BY {order} LIMIT {{limit:UInt32}}""",
        {**params, "limit": limit})
    return {
        "window": {"start": to_iso(start_s), "end": to_iso(end_s)},
        "kind": kind,
        "service_filter": service,
        "traces_in_window": total,
        "matching_traces": matching,
        "shown": len(rows),
        "order": "slowest first" if kind == "slow" else "earliest first",
        "traces": rows,
        "next_step": "Call get_trace_waterfall with a trace_id to see where the time went or what failed first.",
    }