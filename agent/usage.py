"""How many model calls have I made today? Google's daily limit resets at midnight Pacific time.

    python agent/usage.py
"""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import config

PACIFIC = ZoneInfo("America/Los_Angeles")
log = config.RUNS_DIR / "usage_log.jsonl"
today = datetime.now(PACIFIC).date()
calls = tokens = 0
if log.exists():
    for line in open(log):
        row = json.loads(line)
        if datetime.fromisoformat(row["time"]).astimezone(PACIFIC).date() == today:
            calls += 1
            tokens += row["prompt_tokens"] + row["answer_tokens"] + row["thinking_tokens"]
print(f"Model calls today (Pacific date {today}): {calls}   tokens: {tokens}")
print("The free limit for the Flash-Lite model was 500 calls a day (check AI Studio for your number).")