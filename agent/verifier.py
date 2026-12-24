"""6D: the verifier. Plain code (no AI) that checks an answer against the measurements.

An answer is a claim: "service S has fault F". Some claims contradict simple physical facts in the numbers
the tools already returned, for example "this service is just slow" when its database pool was completely
full. Each rule below finds one kind of contradiction and returns a sentence that says what is wrong.

The rules come from how the system physically works, not from the answer key:
  - a service that only PASSES ALONG a failure from a service it calls is not the origin
  - a database pool holds at most 5 connections, so "pool full" and "pool never filled" are facts
  - a memory leak is memory that keeps growing on the claimed service (but growth alone does NOT prove a leak:
    see the note in check_memory)
  - "slow" needs a slowdown, "errors" needs 5xx answers

Rules only object when the numbers clearly contradict the claim. Missing data means no objection.

    python agent/verifier.py          runs the built-in self-test (no Docker needed)
"""

POOL_MAX = 5.0            # every database pool holds at most 5 connections
POOL_NEVER_FULL = 4.0     # a pool that peaked below this was never anywhere near full
FAILING_PCT = 20.0        # a call edge where at least this share of calls fail or outlive the caller is "failing"
MIN_EDGE_CALLS = 5        # ignore edges with fewer calls than this (too few to judge)
LEAK_NOISE = 0.1          # MB per minute: healthy services stay below this
SLOWDOWN_MIN = 1.3        # a "latency" claim needs the service's p95 to be at least this many times its quiet-period p95
ERRORS_MIN_PCT = 1.0      # an "errors" claim needs at least this share of the service's own answers to be 5xx


def _rows(metrics) -> dict:
    return {row["service"]: row for row in (metrics or {}).get("services", [])}


def _during(rows: dict, service: str, key: str):
    return ((rows.get(service) or {}).get("during") or {}).get(key)


def _before(rows: dict, service: str, key: str):
    return ((rows.get(service) or {}).get("before") or {}).get(key)


def _failing_calls(service: str, graph) -> list:
    """Calls this service makes that clearly fail: [(callee, sentence)]."""
    found = []
    for edge in (graph or {}).get("edges", []):
        d = edge.get("during")
        if edge.get("caller") != service or not d or d.get("calls", 0) < MIN_EDGE_CALLS:
            continue
        callee = edge["callee"]
        if d["callee_failed_pct"] >= FAILING_PCT:
            found.append((callee, f"{callee} itself failed in {d['callee_failed_pct']}% of the calls it received "
                                  f"from {service}"))
        elif d["callee_outlived_caller_pct"] >= FAILING_PCT:
            found.append((callee, f"{service} gave up waiting for {callee} in {d['callee_outlived_caller_pct']}% "
                                  f"of calls, while {callee} kept working (p95 {d['callee_p95_ms']} ms)"))
    return found


def _chain_end(service: str, graph, seen=()) -> str:
    """Follow failing calls downward until a service whose own calls are all fine."""
    for callee, _ in _failing_calls(service, graph):
        if callee not in seen and callee != service:
            return _chain_end(callee, graph, seen + (service,))
    return service


def check_passes_along(claim: dict, rows: dict, graph) -> list:
    service = claim["root_cause_service"]
    failing = _failing_calls(service, graph)
    if not failing:
        return []
    end = _chain_end(service, graph)
    return [{"rule": "passes_along_failure",
             "text": (f"{service} is not the end of the failing chain: {failing[0][1]}. A service whose calls to "
                      f"another service fail is showing that service's problem. Following the failing calls leads "
                      f"to {end}.")}]


def check_pool(claim: dict, rows: dict, graph) -> list:
    service, fault = claim["root_cause_service"], claim["fault_type"]
    pool = _during(rows, service, "db_pool_in_use_max")
    if fault == "latency" and pool is not None and pool >= POOL_MAX:
        return [{"rule": "pool_full_not_latency",
                 "text": (f"{service}'s database pool was completely full ({pool} of {POOL_MAX:g} connections in "
                          f"use at its peak). A service that is simply slow does not run out of connections; a full "
                          f"pool together with slow answers points to pool_exhaustion.")}]
    if fault == "pool_exhaustion":
        if rows.get(service) is not None and pool is None:
            return [{"rule": "pool_needs_a_pool",
                     "text": f"{service} has no database pool in the metrics, so it cannot run out of connections."}]
        if pool is not None and pool < POOL_NEVER_FULL:
            return [{"rule": "pool_never_full",
                     "text": (f"{service}'s database pool peaked at {pool} of {POOL_MAX:g} connections, so it never "
                              f"came close to running out.")}]
    return []


def check_memory(claim: dict, rows: dict, graph) -> list:
    """Only checks claims OF a memory leak. There is deliberately no rule of the form "this service's memory is
    growing, so the answer must be a leak": the check on all 50 scenarios showed order-service memory growing
    1.5 to 16.8 MB per minute in scenarios that had no leak (probably requests piling up while it waits on a
    slow service), and that rule rejected 6 true answers. Growth is evidence for a leak, not proof."""
    service, fault = claim["root_cause_service"], claim["fault_type"]
    if fault != "memory_leak":
        return []
    slopes = {name: _during(rows, name, "memory_growth_mb_per_min") for name in rows}
    slopes = {name: value for name, value in slopes.items() if value is not None}
    own = slopes.get(service)
    if own is not None and own <= LEAK_NOISE:
        return [{"rule": "leak_needs_growth",
                 "text": f"{service}'s memory is not growing ({own} MB per minute during the window)."}]
    bigger = [(name, v) for name, v in slopes.items() if name != service and own is not None and v > own]
    if bigger:
        name, v = max(bigger, key=lambda item: item[1])
        return [{"rule": "leak_is_elsewhere",
                 "text": (f"{name}'s memory grows faster ({v} MB per minute) than {service}'s ({own}); "
                          f"a leak is the service whose memory keeps growing the most.")}]
    return []


def check_latency(claim: dict, rows: dict, graph) -> list:
    service = claim["root_cause_service"]
    if claim["fault_type"] != "latency":
        return []
    now, quiet = _during(rows, service, "p95_ms"), _before(rows, service, "p95_ms")
    if now and quiet and now < SLOWDOWN_MIN * quiet:
        return [{"rule": "latency_needs_slowdown",
                 "text": (f"{service}'s p95 response time did not rise ({quiet} ms before, {now} ms during), "
                          f"so it is not the slow service.")}]
    return []


def check_errors(claim: dict, rows: dict, graph) -> list:
    service = claim["root_cause_service"]
    if claim["fault_type"] != "errors":
        return []
    pct = _during(rows, service, "error_pct")
    if pct is not None and pct < ERRORS_MIN_PCT:
        return [{"rule": "errors_needs_5xx",
                 "text": f"{service} answered with 5xx errors in only {pct}% of its requests during the window."}]
    return []


RULES = [check_passes_along, check_pool, check_memory, check_latency, check_errors]


def verify(claim: dict, metrics, graph) -> list:
    """claim = {"root_cause_service": ..., "fault_type": ...}. Returns a list of objections (empty = no contradiction)."""
    rows = _rows(metrics)
    objections = []
    for rule in RULES:
        objections.extend(rule(claim, rows, graph))
    return objections


# ---------------------------------------------------------------- self-test (made-up numbers, no Docker)

def _row(service, p95=10.0, p95_before=10.0, err=0.0, slope=0.02, pool=None):
    return {"service": service,
            "during": {"p95_ms": p95, "error_pct": err, "memory_growth_mb_per_min": slope, "db_pool_in_use_max": pool},
            "before": {"p95_ms": p95_before}}


def _edge(caller, callee, calls=300, failed=0.0, callee_failed=0.0, outlived=0.0, callee_p95=10.0):
    return {"caller": caller, "callee": callee,
            "during": {"calls": calls, "caller_saw_failure_pct": failed, "callee_failed_pct": callee_failed,
                       "callee_outlived_caller_pct": outlived, "caller_p95_ms": 10.0, "callee_p95_ms": callee_p95}}


def _selftest() -> None:
    names = ["api-gateway", "order-service", "payment-service", "inventory-service"]

    def metrics(**changes):
        rows = {n: _row(n, pool=(1.0 if n in ("order-service", "inventory-service") else None)) for n in names}
        for n, kw in changes.items():
            rows[n.replace("_", "-")] = _row(n.replace("_", "-"), **kw)
        return {"services": list(rows.values())}

    healthy_edges = [_edge("api-gateway", "order-service"), _edge("order-service", "payment-service"),
                     _edge("order-service", "inventory-service")]

    def claim(service, fault):
        return {"root_cause_service": service, "fault_type": fault}

    def rules_for(c, m, g):
        return sorted(o["rule"] for o in verify(c, m, {"edges": g}))

    # errors on inventory: 60% 5xx; both callers fail because inventory failed
    m = metrics(inventory_service=dict(err=60.5, pool=1.0), order_service=dict(err=60.3, pool=1.0),
                api_gateway=dict(err=60.5))
    g = [_edge("api-gateway", "order-service", failed=60, callee_failed=60),
         _edge("order-service", "inventory-service", failed=61, callee_failed=61),
         _edge("order-service", "payment-service")]
    assert rules_for(claim("inventory-service", "errors"), m, g) == []
    assert rules_for(claim("order-service", "errors"), m, g) == ["passes_along_failure"]
    assert rules_for(claim("api-gateway", "errors"), m, g) == ["passes_along_failure"]

    # latency on inventory with timeouts: callers give up, inventory keeps working, shows 0% errors
    m = metrics(inventory_service=dict(p95=2475.0, p95_before=9.5, pool=1.0), order_service=dict(err=100.0, p95=1009.0, p95_before=15.0, pool=1.0))
    g = [_edge("api-gateway", "order-service", failed=100, callee_failed=100),
         _edge("order-service", "inventory-service", failed=100, outlived=100, callee_p95=2005.0)]
    assert rules_for(claim("inventory-service", "latency"), m, g) == []
    assert rules_for(claim("order-service", "latency"), m, g) == ["passes_along_failure"]
    assert rules_for(claim("inventory-service", "errors"), m, g) == ["errors_needs_5xx"]

    # pool exhaustion on inventory: pool full, slow, no errors
    m = metrics(inventory_service=dict(p95=748.0, p95_before=9.5, pool=5.0))
    assert rules_for(claim("inventory-service", "pool_exhaustion"), m, healthy_edges) == []
    assert rules_for(claim("inventory-service", "latency"), m, healthy_edges) == ["pool_full_not_latency"]
    assert rules_for(claim("order-service", "pool_exhaustion"), m, healthy_edges) == ["pool_never_full"]
    assert rules_for(claim("payment-service", "pool_exhaustion"), m, healthy_edges) == ["pool_needs_a_pool"]

    # memory leak on order: one service growing
    m = metrics(order_service=dict(slope=7.79, pool=1.0))
    assert rules_for(claim("order-service", "memory_leak"), m, healthy_edges) == []
    assert rules_for(claim("inventory-service", "memory_leak"), m, healthy_edges) == ["leak_needs_growth"]
    # growth alone never rejects a non-leak answer (the 50-scenario check showed it happens without a leak)
    assert rules_for(claim("order-service", "latency"), m, healthy_edges) == ["latency_needs_slowdown"]
    assert rules_for(claim("order-service", "errors"), m, healthy_edges) == ["errors_needs_5xx"]

    # missing data never objects
    assert verify(claim("order-service", "latency"), None, None) == []
    assert verify(claim("order-service", "memory_leak"), {"services": []}, {"edges": []}) == []
    print("verifier self-test passed")


if __name__ == "__main__":
    _selftest()