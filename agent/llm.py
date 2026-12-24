"""One place that talks to the Gemini API: rate limiting, retries and a usage log."""
import json
import threading
import time
from datetime import datetime, timezone

from google import genai
from google.genai import errors

import config

_last_call = 0.0
_lock = threading.Lock()   # two analysts can call at once; the lock keeps their calls spaced out


def make_client():
    config.require_key()
    return genai.Client(api_key=config.API_KEY)


def _log_usage(response) -> None:
    usage = response.usage_metadata
    config.RUNS_DIR.mkdir(parents=True, exist_ok=True)
    with open(config.RUNS_DIR / "usage_log.jsonl", "a") as f:
        f.write(json.dumps({
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "model": config.MODEL,
            "prompt_tokens": usage.prompt_token_count or 0,
            "answer_tokens": usage.candidates_token_count or 0,
            "thinking_tokens": usage.thoughts_token_count or 0,
        }) + "\n")


def generate(client, contents, generation_config):
    """One model call. Waits between calls, retries short-lived errors, stops on the daily limit."""
    global _last_call
    for attempt in range(1, 5):
        with _lock:
            wait = config.MIN_SECONDS_BETWEEN_CALLS - (time.time() - _last_call)
            if wait > 0:
                time.sleep(wait)
            _last_call = time.time()
        try:
            response = client.models.generate_content(model=config.MODEL, contents=contents,
                                                      config=generation_config)
            _log_usage(response)
            return response
        except errors.APIError as error:
            text = str(error)
            if error.code == 429 and ("PerDay" in text or "per day" in text.lower()):
                raise SystemExit("Daily request limit reached. Try again tomorrow (the limit resets at "
                                 "midnight Pacific time, about 12:30 pm India time).") from None
            if error.code in (429, 500, 503) and attempt < 4:
                pause = 20 * attempt
                print(f"   (API error {error.code}; waiting {pause}s and trying again)")
                time.sleep(pause)
                continue
            raise