"""Tool 1: query_metrics. Per-service health numbers for a time window, next to the quiet period before it."""
import math

from backends import BackendError, prom_query
from timeutil import parse_window, to_iso

SERVICES = ["api-gateway", "order-service", "payment-service", "inventory-service"]
MIN_WINDOW_SECONDS = 15  # Prometheus scrapes every 5 s; fewer than 3 samples is not a trend


def _by_service(result: list) -> dict:
    """Prometheus answer -> {service name: number}. The scrape 'job' label is the service name."""
    out = {}
    for series in result:
        value = float(series["value"][1])
        if not math.isnan(value) and not math.isinf(value):
            out[series["metric"].get("job", "?")] = value
    return out


def _snapshot(at: float, window_seconds: float) -> dict:
    """Numbers for every service over the `window_seconds` that end at moment `at`."""
    w = f"{int(window_seconds)}s"
    total = _by_service(prom_query(f"sum by (job) (rate(http_requests_total[{w}]))", at))
    errors = _by_service(prom_query(f'sum by (job) (rate(http_requests_total{{status="5xx"}}[{w}]))', at))
    p95 = _by_service(prom_query(
        f"histogram_quantile(0.95, sum by (job, le) (rate(http_request_duration_highr_seconds_bucket[{w}])))", at))
    memory = _by_service(prom_query("process_resident_memory_bytes", at))
    slope = _by_service(prom_query(f"deriv(process_resident_memory_bytes[{w}])", at))
    pool = _by_service(prom_query(f"max_over_time(db_pool_connections_in_use[{w}])", at))

    table = {}
    for name in SERVICES:
        if name not in total:
            continue  # no traffic recorded for this service in this window
        table[name] = {
            "requests_per_s": round(total[name], 2),
            "error_pct": round(100 * errors.get(name, 0.0) / total[name], 1) if total[name] > 0 else None,
            "p95_ms": round(p95[name] * 1000, 1) if name in p95 else None,
            "memory_mb": round(memory[name] / 1e6, 1) if name in memory else None,
            "memory_growth_mb_per_min": round(slope[name] * 60 / 1e6, 2) if name in slope else None,
            "db_pool_in_use_max": round(pool[name], 1) if name in pool else None,
        }
    return table


def _difference(during: dict, before: dict) -> dict:
    """How much each number moved between the quiet period and the window."""
    change = {}
    if during.get("error_pct") is not None and before.get("error_pct") is not None:
        change["error_pct_points"] = round(during["error_pct"] - before["error_pct"], 1)
    if during.get("p95_ms") and before.get("p95_ms"):
        change["p95_ratio"] = round(during["p95_ms"] / before["p95_ms"], 2)
    if during.get("memory_growth_mb_per_min") is not None and before.get("memory_growth_mb_per_min") is not None:
        change["memory_growth_mb_per_min"] = round(
            during["memory_growth_mb_per_min"] - before["memory_growth_mb_per_min"], 2)
    return change


def query_metrics(start: str, end: str, baseline_seconds: int = 45, service: str | None = None) -> dict:
    start_s, end_s = parse_window(start, end)
    if end_s - start_s < MIN_WINDOW_SECONDS:
        raise ValueError(f"The window must be at least {MIN_WINDOW_SECONDS} seconds long.")
    if not 15 <= baseline_seconds <= 600:
        raise ValueError("baseline_seconds must be between 15 and 600.")
    if service is not None and service not in SERVICES:
        raise ValueError(f"Unknown service '{service}'. Known services: {', '.join(SERVICES)}")

    during = _snapshot(end_s, end_s - start_s)
    before = _snapshot(start_s, baseline_seconds)
    if not during:
        raise BackendError("Prometheus has no data for this window. Was the system running and receiving traffic?")

    rows = []
    for name in SERVICES:
        if name not in during or (service and name != service):
            continue
        rows.append({
            "service": name,
            "during": during[name],
            "before": before.get(name),
            "change": _difference(during[name], before.get(name, {})),
        })
    return {
        "window": {"start": to_iso(start_s), "end": to_iso(end_s), "seconds": round(end_s - start_s),
                   "before_seconds": baseline_seconds},
        "units": ("requests_per_s = requests per second; error_pct = share of requests answered 5xx; "
                  "p95_ms = 95th percentile response time; memory_growth_mb_per_min = fitted memory trend "
                  "(a steady positive value on one service only suggests a leak; the BEFORE value is measured "
                  "over a short period and is noisy, so compare services within the DURING values); "
                  "db_pool_in_use_max = most database connections held at once (only services with a pool). "
                  "Each pool holds at most 5 connections, so a value of 5 means the pool was completely full."),
        "services": rows,
    }