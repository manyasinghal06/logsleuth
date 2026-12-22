"""Tool 4: get_logs. Reads one service's application logs for a time window (docker compose logs)."""
import re
import subprocess
from collections import OrderedDict
from pathlib import Path

from backends import BackendError
from timeutil import parse_window, to_iso
from tool_metrics import SERVICES

PROJECT_ROOT = Path(__file__).resolve().parents[1]   # where docker-compose.yml lives
LEVEL_RANK = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
MAX_LINES_SCANNED = 300_000
MAX_LINES_RETURNED = 50
MAX_LINE_CHARS = 300

# docker adds its own timestamp (UTC, ends with Z) in front of every line when we pass -t
DOCKER_LINE = re.compile(r"^(?P<docker_ts>\d{4}-\d\d-\d\dT[\d:.]+Z)\s?(?P<text>.*)$")
# our services print: <time> <LEVEL> <service> trace_id=<id> <message>
APP_LINE = re.compile(r"^(?P<asctime>\d{4}-\d\d-\d\d[ T][\d:,.]+)\s+(?P<level>[A-Z]+)\s+(?P<service>\S+)\s+"
                      r"trace_id=(?P<trace>\S*)\s?(?P<message>.*)$")
LOOKS_BAD = re.compile(r"Traceback|Exception|Error|error|failed|timed out|timeout", re.I)
# Lines written by OUR chaos injector ("FAULT SET type=errors ...") are the benchmark's control messages.
# They would hand the answer to the AI, and a real system has no such line, so the tool never shows them.
HARNESS_LINE = re.compile(r"\bFAULT\b|\bchaos\b|\binjected\b", re.I)
HEX_ID = re.compile(r"\b[0-9a-f]{16,32}\b")
NUMBER = re.compile(r"\d+(\.\d+)?")


def _pattern(message: str) -> str:
    """Make 'order 123 failed after 1.5 s' and 'order 456 failed after 2.0 s' look the same."""
    return NUMBER.sub("<n>", HEX_ID.sub("<id>", message))[:160]


def _docker_logs(service: str, start: float, end: float) -> list:
    cmd = ["docker", "compose", "logs", "--no-color", "--no-log-prefix", "--timestamps",
           "--since", to_iso(start), "--until", to_iso(end), service]
    try:
        done = subprocess.run(cmd, cwd=PROJECT_ROOT, capture_output=True, text=True,
                              timeout=30, errors="replace")
    except FileNotFoundError:
        raise BackendError("The 'docker' command was not found, so logs cannot be read.") from None
    except subprocess.TimeoutExpired:
        raise BackendError("Reading the logs took more than 30 seconds. Try a shorter window.") from None
    if done.returncode != 0:
        raise BackendError("docker compose logs failed: " + (done.stderr.strip()[:300] or "no message"))
    return done.stdout.splitlines()[:MAX_LINES_SCANNED]


def _parse(raw: str) -> dict | None:
    docker = DOCKER_LINE.match(raw)
    if not docker:
        return None
    text = docker["text"]
    if HARNESS_LINE.search(text):
        return None
    app = APP_LINE.match(text)
    if app:
        return {"time": docker["docker_ts"], "level": app["level"], "trace": app["trace"],
                "message": app["message"], "text": text}
    # not one of our formatted lines (uvicorn banner, a traceback line, ...)
    return {"time": docker["docker_ts"], "level": "ERROR" if LOOKS_BAD.search(text) else "INFO",
            "trace": "", "message": text, "text": text}


def get_logs(service: str, start: str, end: str, min_level: str = "WARNING",
             trace_id: str | None = None, limit: int = 20) -> dict:
    if service not in SERVICES:
        raise ValueError(f"Unknown service '{service}'. Known services: {', '.join(SERVICES)}")
    if min_level not in LEVEL_RANK:
        raise ValueError(f"min_level must be one of: {', '.join(LEVEL_RANK)}")
    if trace_id is not None:
        trace_id = trace_id.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{32}", trace_id):
            raise ValueError("trace_id must be 32 hexadecimal characters. Copy it from find_traces.")
    limit = max(1, min(int(limit), MAX_LINES_RETURNED))
    start_s, end_s = parse_window(start, end)

    raw_lines = _docker_logs(service, start_s, end_s)
    entries, by_level = [], {}
    for raw in raw_lines:
        entry = _parse(raw)
        if entry is None:
            continue
        entries.append(entry)
        by_level[entry["level"]] = by_level.get(entry["level"], 0) + 1

    wanted = LEVEL_RANK[min_level]
    matching = [e for e in entries
                if LEVEL_RANK.get(e["level"], 20) >= wanted and (trace_id is None or trace_id in e["text"])]

    groups: "OrderedDict[tuple, dict]" = OrderedDict()
    for e in matching:
        key = (e["level"], _pattern(e["message"]))
        g = groups.setdefault(key, {"level": e["level"], "count": 0, "first_seen": e["time"],
                                    "last_seen": e["time"], "example": e["message"][:MAX_LINE_CHARS]})
        g["count"] += 1
        g["last_seen"] = e["time"]
    patterns = sorted(groups.values(), key=lambda g: -g["count"])[:8]

    warnings = []
    if not entries:
        warnings.append("No log lines were found for this service in this window. Docker logs disappear "
                        "when a container is re-created, so older windows can be empty.")
    return {
        "service": service,
        "window": {"start": to_iso(start_s), "end": to_iso(end_s)},
        "min_level": min_level,
        "lines_in_window": len(entries),
        "lines_by_level": by_level,
        "matching_lines": len(matching),
        "message_patterns": patterns,
        "lines": [{"time": e["time"], "level": e["level"],
                   "trace_id": e["trace"] if e["trace"] not in ("", "-") else None,
                   "message": e["message"][:MAX_LINE_CHARS]} for e in matching[:limit]],
        "warnings": warnings,
        "units": ("Times are UTC. message_patterns groups similar messages (numbers and ids replaced by "
                  "<n> and <id>) with how often each happened. 'lines' shows the first matching lines."),
    }