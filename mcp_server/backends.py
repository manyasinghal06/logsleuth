"""
Shared helpers for the MCP tools: one function to ask Prometheus, one to ask ClickHouse.

Everything uses the Python standard library (urllib), so there is nothing extra to install.
Addresses and passwords can be overridden with environment variables, which is how we will
point the server at different machines later.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

PROM_URL = os.environ.get("PROM_URL", "http://localhost:9090")
CH_URL = os.environ.get("CH_URL", "http://localhost:8123")
CH_USER = os.environ.get("CH_USER", "agent_ro")          # the READ-ONLY user, never "logsleuth"
CH_PASSWORD = os.environ.get("CH_PASSWORD", "agent_ro")  # dev-only password (local laptop)

TIMEOUT_SECONDS = 15


class BackendError(Exception):
    """Raised with a short, readable message when Prometheus or ClickHouse says no."""


# ----------------------------------------------------------------------------- Prometheus
def _prom_get(path: str, params: dict) -> list:
    url = f"{PROM_URL}{path}?{urllib.parse.urlencode(params)}"
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as resp:
            body = json.load(resp)
    except urllib.error.HTTPError as exc:  # Prometheus explains a bad query in the body
        detail = exc.read().decode(errors="replace")[:300]
        raise BackendError(f"Prometheus rejected the query: {detail}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise BackendError(f"Could not reach Prometheus at {PROM_URL}: {exc}") from None
    if body.get("status") != "success":
        raise BackendError(f"Prometheus error: {body.get('error')}")
    return body["data"]["result"]


def prom_query(promql: str, at: float | None = None) -> list:
    """Instant query: the value of an expression at one moment (`at` = unix seconds)."""
    params = {"query": promql}
    if at is not None:
        params["time"] = f"{at:.3f}"
    return _prom_get("/api/v1/query", params)


def prom_range(promql: str, start: float, end: float, step: float = 5) -> list:
    """Range query: many values between two moments, one every `step` seconds."""
    params = {"query": promql, "start": f"{start:.3f}", "end": f"{end:.3f}", "step": f"{step}"}
    return _prom_get("/api/v1/query_range", params)


# ----------------------------------------------------------------------------- ClickHouse
def _short_error(text: str) -> str:
    """Pick the useful line out of a ClickHouse error reply (it can be plain text or JSON)."""
    for line in text.splitlines():
        if "Code:" in line or "DB::Exception" in line:
            return line.strip().strip(",")[:300]
    return " ".join(text.split())[:300] or "empty reply"
def _clickhouse_post(sql: str, params: dict | None = None) -> dict:
    """Send one query to ClickHouse over HTTP and return its JSON reply.

    Values go in as separate `param_<name>` URL fields and the SQL text refers to them as
    {name:Type}. The values can never turn into SQL code (that is what stops SQL injection).
    We send NO settings at all: the read-only user's profile already fixes the limits.
    """
    query_string = urllib.parse.urlencode({f"param_{k}": v for k, v in (params or {}).items()})
    url = f"{CH_URL}/?{query_string}" if query_string else f"{CH_URL}/"
    request = urllib.request.Request(
        url,
        data=(sql.rstrip().rstrip(";") + "\nFORMAT JSON").encode(),
        headers={"X-ClickHouse-User": CH_USER, "X-ClickHouse-Key": CH_PASSWORD},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as resp:
            text = resp.read().decode(errors="replace")
    except urllib.error.HTTPError as exc:
        detail = _short_error(exc.read().decode(errors="replace"))
        raise BackendError(f"ClickHouse refused the query: {detail}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise BackendError(f"Could not reach ClickHouse at {CH_URL}: {exc}") from None
    try:
        return json.loads(text)
    except json.JSONDecodeError:  # an error can arrive in the middle of a reply
        raise BackendError(f"ClickHouse returned an error: {_short_error(text)}") from None


def _convert(value, type_name: str):
    """ClickHouse sends 64-bit integers as text in JSON ("123"). Turn them back into numbers."""
    base = type_name.removeprefix("Nullable(").rstrip(")")
    if value is not None and base in ("UInt64", "Int64") and isinstance(value, str):
        return int(value)
    return value


def ch_query(sql: str, params: dict | None = None) -> list[dict]:
    """Run a SELECT and return the rows as a list of dicts. Refuses anything but SELECT/WITH."""
    if not sql.lstrip().upper().startswith(("SELECT", "WITH")):
        raise BackendError("Only SELECT queries are allowed.")
    reply = _clickhouse_post(sql, params)
    types = {col["name"]: col["type"] for col in reply["meta"]}
    return [{k: _convert(v, types[k]) for k, v in row.items()} for row in reply["data"]]