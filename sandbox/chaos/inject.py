"""Inject one fault, hold it for a while, clear it, and record the answer key.

Examples:
  python3 sandbox/chaos/inject.py latency --service payment-service --ms 800 --duration 60
  python3 sandbox/chaos/inject.py errors --service order-service --rate 0.4
  python3 sandbox/chaos/inject.py memory_leak --service payment-service --leak-kb 128
  python3 sandbox/chaos/inject.py pool_exhaustion --service inventory-service --ms 800
"""
import argparse
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import lib

FAULTS = ["latency", "errors", "memory_leak", "pool_exhaustion"]


def build_payload(args) -> dict:
    if args.fault == "latency":
        return {"fault_type": "latency", "latency_ms": args.ms}
    if args.fault == "errors":
        return {"fault_type": "errors", "error_rate": args.rate}
    if args.fault == "memory_leak":
        return {"fault_type": "memory_leak", "leak_kb": args.leak_kb}
    return {"fault_type": "pool_exhaustion", "latency_ms": args.ms}


def main() -> int:
    parser = argparse.ArgumentParser(description="Inject a fault and record the answer key.")
    parser.add_argument("fault", choices=FAULTS)
    parser.add_argument("--service", required=True, choices=list(lib.SERVICES))
    parser.add_argument("--ms", type=int, default=800,
                        help="latency in ms (latency), or how long each request holds a DB connection (pool_exhaustion)")
    parser.add_argument("--rate", type=float, default=0.4, help="error rate between 0 and 1 (errors)")
    parser.add_argument("--leak-kb", type=int, default=128, help="memory leaked per request in KB (memory_leak)")
    parser.add_argument("--duration", type=int, default=120, help="how long to keep the fault on, in seconds")
    parser.add_argument("--id", default=None, help="scenario id (default: manual-<timestamp>)")
    parser.add_argument("--out", default=str(lib.GROUND_TRUTH), help="answer key file to append to")
    args = parser.parse_args()

    # Guardrails: refuse experiments that cannot work
    if args.fault == "pool_exhaustion" and args.service != "inventory-service":
        print("pool_exhaustion only makes sense on inventory-service (the only service with a DB pool).")
        return 1
    if not 0 <= args.rate <= 1:
        print("--rate must be between 0 and 1.")
        return 1

    # Start from a clean slate, or the answer key would be wrong
    for service in lib.SERVICES:
        try:
            current = lib.get_fault(service)["fault_type"]
        except OSError as error:
            print(f"Cannot reach {service} ({error}). Is 'docker compose up' running?")
            return 1
        if current != "none":
            print(f"{service} already has a fault ({current}). Run reset.py first.")
            return 1

    scenario_id = args.id or "manual-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    payload = build_payload(args)
    params = {k: v for k, v in payload.items() if k != "fault_type"}

    try:
        lib.set_fault(args.service, payload)
    except OSError as error:
        print(f"Could not set the fault: {error}")
        return 1
    started_at = lib.utc_now()
    print(f"[{scenario_id}] {args.fault} on {args.service} {params} for {args.duration}s")

    interrupted = False
    ended_at = started_at
    try:
        end = time.time() + args.duration
        while time.time() < end:
            print(f"  fault active... {int(end - time.time()):>4}s left", flush=True)
            time.sleep(min(10, max(end - time.time(), 0)))
    except KeyboardInterrupt:
        interrupted = True
        print("\nInterrupted: cleaning up before exiting...")
    finally:
        try:
            lib.clear_fault(args.service)
        except OSError as error:
            print(f"WARNING: could not clear the fault: {error}")
        ended_at = lib.utc_now()
        if args.fault == "memory_leak":
            print("  restarting the service to free the leaked memory...")
            try:
                lib.restart([args.service])
            except Exception as error:
                print(f"WARNING: restart failed: {error}")

    record = {
        "scenario_id": scenario_id,
        "fault_type": args.fault,
        "root_cause_service": args.service,
        "params": params,
        "started_at": started_at,
        "ended_at": ended_at,
        "affected_services": [args.service] + lib.CALLERS[args.service],
        "interrupted": interrupted,
    }
    lib.append_ground_truth(record, Path(args.out))
    print(f"Fault cleared at {ended_at}. Saved to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())