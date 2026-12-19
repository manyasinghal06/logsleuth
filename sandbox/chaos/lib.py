"""Shared helpers for the chaos scripts (standard library only, nothing to install)."""
from __future__ import annotations

import json
import subprocess
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # the logsleuth folder
GROUND_TRUTH = ROOT / "evals" / "ground_truth.jsonl"

# Host port of each service (the admin API lives on the same port as the service)
SERVICES = {
    "api-gateway": 8000,
    "order-service": 8001,
    "payment-service": 8002,
    "inventory-service": 8003,
}

# If a service breaks, these upstream services will show symptoms too
CALLERS = {
    "payment-service": ["order-service", "api-gateway"],
    "inventory-service": ["order-service", "api-gateway"],
    "order-service": ["api-gateway"],
    "api-gateway": [],
}


def utc_now() -> str:
    """Current time in UTC, like 2026-12-20T18:30:12.123Z"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def call(method: str, service: str, path: str, body: dict | None = None, timeout: float = 5.0) -> dict:
    url = f"http://localhost:{SERVICES[service]}{path}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        text = response.read().decode()
        return json.loads(text) if text else {}


def get_fault(service: str) -> dict:
    return call("GET", service, "/admin/fault")


def set_fault(service: str, payload: dict) -> dict:
    return call("POST", service, "/admin/fault", payload)


def clear_fault(service: str) -> dict:
    return call("DELETE", service, "/admin/fault")


def is_healthy(service: str) -> bool:
    try:
        call("GET", service, "/health", timeout=2)
        return True
    except (OSError, ValueError):
        return False


def wait_healthy(services: list[str], timeout: float = 90) -> bool:
    deadline = time.time() + timeout
    pending = list(services)
    while pending and time.time() < deadline:
        pending = [s for s in pending if not is_healthy(s)]
        if pending:
            time.sleep(2)
    return not pending


def restart(services: list[str]) -> bool:
    """Restart containers (this also frees leaked memory), then wait until they are healthy."""
    subprocess.run(
        ["docker", "compose", "restart", *services],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return wait_healthy(services)


def append_ground_truth(record: dict, path: Path = GROUND_TRUTH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(record) + "\n")