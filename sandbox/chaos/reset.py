"""Clear every fault. Use --restart for a completely clean slate.

  python3 sandbox/chaos/reset.py
  python3 sandbox/chaos/reset.py --restart
"""
import argparse
import sys

import lib


def main() -> int:
    parser = argparse.ArgumentParser(description="Clear all injected faults.")
    parser.add_argument("--restart", action="store_true",
                        help="also restart the four app services (frees leaked memory)")
    args = parser.parse_args()

    ok = True
    for service in lib.SERVICES:
        try:
            lib.clear_fault(service)
            state = lib.get_fault(service)["fault_type"]
            print(f"{service:<18} fault = {state}")
        except OSError as error:
            ok = False
            print(f"{service:<18} UNREACHABLE ({error})")

    if args.restart:
        print("Restarting services...")
        healthy = lib.restart(list(lib.SERVICES))
        print("All services healthy." if healthy else "WARNING: some services are not healthy yet.")
        ok = ok and healthy

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())