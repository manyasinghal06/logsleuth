"""Tool 3: get_trace_waterfall. Every span of one request as a tree, with each span's own time."""
import re
from collections import defaultdict

from backends import BackendError, ch_query

ERROR_STATUSES = ("Error", "STATUS_CODE_ERROR")
OUTLIVE_TOLERANCE_NS = 5_000_000  # 5 ms of clock slack before we call a child "later than its parent"

SPANS_SQL = """
    SELECT SpanId AS span_id,
           ParentSpanId AS parent_id,
           ServiceName AS service,
           SpanName AS name,
           SpanKind AS kind,
           toUnixTimestamp64Nano(Timestamp) AS start_ns,
           Duration AS duration_ns,
           StatusCode AS status,
           StatusMessage AS status_message,
           greatest(toUInt16OrZero(SpanAttributes['http.status_code']),
                    toUInt16OrZero(SpanAttributes['http.response.status_code'])) AS http_status
    FROM otel.otel_traces
    WHERE TraceId = {tid:String}
    ORDER BY Timestamp
    LIMIT 500"""


def _union_length(intervals: list) -> int:
    """Total length covered by a list of (start, end) pairs, counting overlaps once."""
    total, cur_start, cur_end = 0, None, None
    for start, end in sorted(intervals):
        if cur_end is None or start > cur_end:
            if cur_end is not None:
                total += cur_end - cur_start
            cur_start, cur_end = start, end
        else:
            cur_end = max(cur_end, end)
    if cur_end is not None:
        total += cur_end - cur_start
    return total


def get_trace_waterfall(trace_id: str) -> dict:
    tid = trace_id.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{32}", tid):
        raise ValueError("trace_id must be 32 hexadecimal characters. Copy it from find_traces.")
    rows = ch_query(SPANS_SQL, {"tid": tid})
    if not rows:
        raise BackendError(f"No spans found for trace {tid}. It may not exist, may be older than the "
                           "retention period, or its spans may not have been exported yet.")

    t0 = min(r["start_ns"] for r in rows)
    by_id = {r["span_id"]: r for r in rows}
    children, roots, orphans = defaultdict(list), [], 0
    for r in rows:
        r["end_ns"] = r["start_ns"] + r["duration_ns"]
        # failed = error status, but NOT a plain 4xx answer (out of stock / unknown item are normal)
        r["failed"] = r["status"] in ERROR_STATUSES and not 400 <= r["http_status"] <= 499
        r["notes"] = []
        parent = r["parent_id"]
        if parent and parent in by_id and parent != r["span_id"]:
            children[parent].append(r)
        else:
            roots.append(r)
            orphans += 1 if parent else 0

    # Self time = the span's duration minus the time covered by its children (overlaps counted once).
    for r in rows:
        covered = []
        for child in children[r["span_id"]]:
            start, end = max(child["start_ns"], r["start_ns"]), min(child["end_ns"], r["end_ns"])
            if end > start:
                covered.append((start, end))
            if child["end_ns"] > r["end_ns"] + OUTLIVE_TOLERANCE_NS:
                late_ms = (child["end_ns"] - r["end_ns"]) / 1e6
                child["notes"].append(f"ends {late_ms:.0f} ms AFTER its parent ended "
                                      "(the caller stopped waiting; this work kept running)")
        r["self_ns"] = max(0, r["duration_ns"] - _union_length(covered))

    # Depth-first order, earliest child first, so the list reads like a waterfall.
    ordered, seen = [], set()

    def walk(span, depth):
        if span["span_id"] in seen:
            return
        seen.add(span["span_id"])
        span["depth"] = depth
        ordered.append(span)
        for child in sorted(children[span["span_id"]], key=lambda c: c["start_ns"]):
            walk(child, depth + 1)

    for root in sorted(roots, key=lambda r: r["start_ns"]):
        walk(root, 0)

    def outcome(span):
        if span["failed"]:
            return "failed"
        return "4xx (normal rejection)" if span["status"] in ERROR_STATUSES else "ok"

    spans = [{
        "depth": s["depth"],
        "service": s["service"],
        "name": s["name"],
        "kind": s["kind"],
        "start_ms": round((s["start_ns"] - t0) / 1e6, 1),
        "duration_ms": round(s["duration_ns"] / 1e6, 1),
        "self_ms": round(s["self_ns"] / 1e6, 1),
        "outcome": outcome(s),
        "http_status": s["http_status"] or None,
        "status_message": s["status_message"][:150] or None,
        "notes": s["notes"],
    } for s in ordered]

    biggest_self = sorted((s for s in ordered if s["self_ns"] > 0), key=lambda s: -s["self_ns"])[:3]
    failing_leaves = [s for s in ordered
                      if s["failed"] and not any(c["failed"] for c in children[s["span_id"]])]
    total_ns = roots[0]["duration_ns"] if len(roots) == 1 else max(r["end_ns"] for r in rows) - t0

    warnings = []
    if orphans:
        warnings.append(f"{orphans} span(s) refer to a parent that is not in the data. The trace may be "
                        "incomplete (spans are exported in batches, so very recent traces can miss some).")
    return {
        "trace_id": tid,
        "total_ms": round(total_ns / 1e6, 1),
        "span_count": len(rows),
        "services": sorted({r["service"] for r in rows}),
        "spans": spans,
        "highlights": {
            "largest_self_time": [{"service": s["service"], "name": s["name"],
                                   "self_ms": round(s["self_ns"] / 1e6, 1)} for s in biggest_self],
            "failing_spans_with_no_failing_child": [{"service": s["service"], "name": s["name"],
                                                     "status_message": s["status_message"][:150] or None}
                                                    for s in failing_leaves],
        },
        "warnings": warnings,
        "units": ("self_ms = time spent in the span itself, not waiting for its children. A long self_ms "
                  "marks where the time really went."),
    }