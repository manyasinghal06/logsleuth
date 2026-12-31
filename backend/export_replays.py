"""Copy saved investigations into backend/replays/ so they can be committed to git and shown on a public demo.

The fulls run records in agent/runs/batch/ are big (they hold every tool result) and are not in git. The replay only
needs to know whether a tool call failed, so this keeps just that and drops the rest of each tool result.

  python -m backend.export_replays                 every saved run of every scenario (about 150 small files)
  python -m backend.export_replays --ids s02,s06   only these scenarios
"""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "agent" / "runs" / "batch"
TARGET = ROOT / "backend" / "replays"
NAME = re.compile(r"^(single|multi|verified)-(s\d+)-run1\.json$")  # the first run of each scenario and agent


def slim(value):
    """The same data, but every tool 'payload' reduced to its error message (or nothing)."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key == "payload":
                error = item.get("error") if isinstance(item, dict) else None
                out[key] = {"error": str(error)[:300]} if error else {}
            else:
                out[key] = slim(item)
        return out
    if isinstance(value, list):
        return [slim(item) for item in value]
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Copy saved runs into backend/replays/")
    parser.add_argument("--ids", default="", help="only these scenarios, for example s02,s06 (default: all)")
    wanted = {part.strip() for part in parser.parse_args().ids.split(",") if part.strip()}

    TARGET.mkdir(parents=True, exist_ok=True)
    copied, size = 0, 0
    for path in sorted(SOURCE.glob("*.json")):
        match = NAME.match(path.name)
        if not match or (wanted and match.group(2) not in wanted):
            continue
        text = json.dumps(slim(json.loads(path.read_text())), separators=(",", ":"), default=str)
        (TARGET / path.name).write_text(text)
        copied += 1
        size += len(text)
    print(f"{copied} runs copied to {TARGET.relative_to(ROOT)}  ({size / 1e6:.1f} MB in total)")
    if copied == 0:
        print(f"Nothing found in {SOURCE.relative_to(ROOT)}. Run the batch first: python agent/batch.py verified --all")


if __name__ == "__main__":
    main()
