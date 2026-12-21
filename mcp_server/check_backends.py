"""Check that the MCP server can reach Prometheus and ClickHouse, and that the safety rules hold.

Run from the project folder:  python mcp_server/check_backends.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import backends as b  # noqa: E402


def ok(message):
    print(f"  OK    {message}")


def fail(message):
    print(f"  FAIL  {message}")


def must_be_refused(what, action):
    """Run `action`; it SHOULD raise BackendError. If it succeeds, the safety rule is broken."""
    try:
        action()
    except b.BackendError as exc:
        ok(f"refused {what}: {str(exc)[:110]}")
    else:
        fail(f"{what} was NOT refused")


print("Prometheus")
try:
    targets = b.prom_query("up")
    up = sum(1 for t in targets if t["value"][1] == "1")
    ok(f"reachable, {up} of {len(targets)} scrape targets are up")
except b.BackendError as exc:
    fail(exc)

print("ClickHouse, logged in as the read-only user")
try:
    row = b.ch_query("SELECT currentUser() AS me, count() AS spans FROM otel.otel_traces")[0]
    ok(f"user={row['me']}, otel_traces holds {row['spans']:,} spans")
except b.BackendError as exc:
    fail(exc)

print("Values are passed safely")
count_sql = "SELECT count() AS n FROM otel.otel_traces WHERE ServiceName = {svc:String}"
try:
    normal = b.ch_query(count_sql, {"svc": "order-service"})[0]["n"]
    trick = b.ch_query(count_sql, {"svc": "order-service' OR '1'='1"})[0]["n"]
    ok(f"order-service has {normal:,} spans; the trick value matched {trick} (treated as plain text)")
except b.BackendError as exc:
    fail(exc)

print("Things that MUST be refused")
must_be_refused("a non-SELECT statement (our code)", lambda: b.ch_query("DROP TABLE otel.otel_traces"))
must_be_refused("creating a table (the database)",
                lambda: b._clickhouse_post("CREATE TABLE otel.hack (a UInt8) ENGINE = Memory"))
must_be_refused("returning 5000 rows (limit is 1000)",
                lambda: b.ch_query("SELECT TraceId FROM otel.otel_traces LIMIT 5000"))