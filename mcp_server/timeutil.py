"""Small helpers for turning the time strings the AI sends into numbers, and back."""
from datetime import datetime, timezone

MAX_WINDOW_SECONDS = 3600  # one tool call may look at most one hour


def parse_time(text: str) -> float:
    """'2026-12-20T12:00:00Z' (or with +00:00, or no zone = UTC) -> unix seconds."""
    try:
        moment = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"'{text}' is not a valid time. Use ISO 8601 like 2026-12-20T12:00:00Z") from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


def to_iso(seconds: float) -> str:
    """unix seconds -> '2026-12-20T12:00:00Z'"""
    return datetime.fromtimestamp(seconds, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_window(start: str, end: str) -> tuple[float, float]:
    """Parse and validate a start/end pair."""
    start_s, end_s = parse_time(start), parse_time(end)
    if end_s <= start_s:
        raise ValueError("end must be later than start")
    if end_s - start_s > MAX_WINDOW_SECONDS:
        raise ValueError(f"The window is too long. Use at most {MAX_WINDOW_SECONDS // 60} minutes.")
    return start_s, end_s