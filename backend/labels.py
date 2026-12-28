"""Plain-words names for the incidents, so the dashboard can show "Requests timing out" instead of "s17".

The names describe what a customer or an on-call engineer would NOTICE, never which service is broken.
They do reveal the broad kind of failure (slow, failing, ...), like a real alert would. The real cause (service and
fault) is only sent when the dashboard asks for spoilers.
"""

LABELS = {
    "latency": {"kind": "slow", "title": "Slow responses",
                "blurb": "Requests take far longer than normal to complete."},
    "errors": {"kind": "failing", "title": "Requests failing",
               "blurb": "A share of requests come back with errors."},
    "memory_leak": {"kind": "degrading", "title": "Slow degradation",
                    "blurb": "Memory use keeps climbing and the system gets heavier."},
    "pool_exhaustion": {"kind": "timeouts", "title": "Requests timing out",
                        "blurb": "Requests pile up waiting for a resource and then time out."},
}
OTHER = {"kind": "other", "title": "Unusual behaviour", "blurb": "Something in the system is not behaving normally."}


def describe(scenario_id: str, fault_type: str) -> dict:
    label = LABELS.get(fault_type, OTHER)
    return {"number": int(scenario_id[1:]), **label}
