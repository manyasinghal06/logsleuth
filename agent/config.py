"""Settings for the agent. Secrets come from the .env file in the project root (never committed)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

API_KEY = os.environ.get("GEMINI_API_KEY", "")
MODEL = os.environ.get("GEMINI_MODEL", "")

SERVER = ROOT / "mcp_server" / "server.py"
RUNS_DIR = ROOT / "agent" / "runs"

# Guard rails: the agent can never spend more than this on one investigation.
MAX_STEPS = 10                  # model calls per investigation
MAX_TOTAL_TOKENS = 150_000      # prompt + answer + thinking tokens, all calls together
MIN_SECONDS_BETWEEN_CALLS = 5   # free tier allows 15 calls a minute; 5 s keeps us at 12
MAX_TOOL_RESULT_CHARS = 12_000  # a tool answer longer than this is cut before the model sees it


def require_key() -> None:
    if not API_KEY or not MODEL:
        raise SystemExit("Missing settings. Create the file .env in the project root with two lines:\n"
                         "GEMINI_API_KEY=your key\nGEMINI_MODEL=the model id from AI Studio")