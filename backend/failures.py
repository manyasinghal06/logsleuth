"""7F: the failures you can break the shop with.

The USER sees these names, the service and the settings. The AGENT never does: it only gets a time window and the
read-only monitoring tools. Each entry sends exactly the same settings that sandbox/chaos/inject.py would send.
To add a failure, add one more entry to the list below.
"""


def _entry(id_, service, fault, title, story, **settings):
    return {"id": id_, "service": service, "fault_type": fault, "title": title, "story": story,
            "payload": {"fault_type": fault, **settings}}


FAILURES = [
    _entry("payment-slow", "payment-service", "latency",
           "Payment provider is slow",
           "Every payment takes 0.8 s longer. Checkout slows down, and the services waiting on it look slow too.",
           latency_ms=800),
    _entry("inventory-slow", "inventory-service", "latency",
           "Stock lookups are slow",
           "Every stock check takes 0.8 s longer, and orders pile up behind it.",
           latency_ms=800),
    _entry("order-slow", "order-service", "latency",
           "Order service is slow",
           "Every order takes 0.8 s longer before it even calls payments or stock.",
           latency_ms=800),
    _entry("payment-errors", "payment-service", "errors",
           "Bad release: payments fail",
           "A bad deploy makes 4 in 10 payment requests return an error.",
           error_rate=0.4),
    _entry("inventory-errors", "inventory-service", "errors",
           "Bad release: stock checks fail",
           "A bad deploy makes 4 in 10 stock checks return an error.",
           error_rate=0.4),
    _entry("order-errors", "order-service", "errors",
           "Bad release: orders fail",
           "A bad deploy makes 4 in 10 orders return an error.",
           error_rate=0.4),
    _entry("payment-leak", "payment-service", "memory_leak",
           "Memory leak in payments",
           "Each payment request forgets to free 128 KB, so memory keeps growing until the service struggles.",
           leak_kb=128),
    _entry("inventory-leak", "inventory-service", "memory_leak",
           "Memory leak in stock service",
           "Each stock request forgets to free 128 KB, so memory keeps growing.",
           leak_kb=128),
    _entry("order-leak", "order-service", "memory_leak",
           "Memory leak in orders",
           "Each order request forgets to free 128 KB, so memory keeps growing.",
           leak_kb=128),
    _entry("inventory-pool", "inventory-service", "pool_exhaustion",
           "Database connections get stuck",
           "Every stock request holds a database connection for 0.8 s. The pool of 5 connections runs out and "
           "requests wait in line.",
           latency_ms=800),
]

_BY_ID = {f["id"]: f for f in FAILURES}


def by_id(failure_id: str):
    return _BY_ID.get(failure_id)


def public() -> list:
    """What the dashboard gets (the payload is an internal detail)."""
    return [{k: v for k, v in f.items() if k != "payload"} for f in FAILURES]
