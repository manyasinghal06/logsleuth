"""Print a one-line-per-service health table from Prometheus.

  python3 sandbox/chaos/snapshot.py                          # one snapshot
  python3 sandbox/chaos/snapshot.py --repeat 12 --every 10   # watch for 2 minutes
"""
import argparse
import json
import math
import sys
import time
import urllib.parse
import urllib.request

import lib

PROMETHEUS = "http://localhost:9090"
WINDOW = "30s"  # rates are averaged over the last 30 seconds

QUERIES = {
    "rps": f"sum by (job) (rate(http_requests_total[{WINDOW}]))",
    "err5xx": f'sum by (job) (rate(http_requests_total{{status="5xx"}}[{WINDOW}]))',
    "p95_ms": (
        "histogram_quantile(0.95, sum by (job, le) "
        f"(rate(http_request_duration_highr_seconds_bucket[{WINDOW}]))) * 1000"
    ),
    "mem_mb": "process_resident_memory_bytes / 1024 / 1024",
    "pool": "db_pool_connections_in_use",
}


def query(promql: str) -> dict:
    """Ask Prometheus one question; return {service name: number}."""
    url = f"{PROMETHEUS}/api/v1/query?query=" + urllib.parse.quote(promql)
    with urllib.request.urlopen(url, timeout=5) as response:
        data = json.loads(response.read().decode())
    return {
        item["metric"].get("job", "?"): float(item["value"][1])
        for item in data["data"]["result"]
    }


def cell(value, fmt: str) -> str:
    if value is None or math.isnan(value):
        return "-"
    return format(value, fmt)


def snapshot() -> None:
    data = {name: query(promql) for name, promql in QUERIES.items()}
    print(f"\n{time.strftime('%H:%M:%S')}  (rates over the last {WINDOW})")
    print(f"{'service':<18}{'rps':>7}{'5xx/s':>8}{'p95_ms':>9}{'mem_MB':>9}{'pool':>6}")
    for job in lib.SERVICES:
        print(
            f"{job:<18}"
            f"{cell(data['rps'].get(job), '.1f'):>7}"
            f"{cell(data['err5xx'].get(job, 0.0), '.1f'):>8}"
            f"{cell(data['p95_ms'].get(job), '.0f'):>9}"
            f"{cell(data['mem_mb'].get(job), '.0f'):>9}"
            f"{cell(data['pool'].get(job), '.0f'):>6}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Show a metrics snapshot per service.")
    parser.add_argument("--repeat", type=int, default=1, help="how many snapshots")
    parser.add_argument("--every", type=int, default=10, help="seconds between snapshots")
    args = parser.parse_args()

    for i in range(args.repeat):
        try:
            snapshot()
        except OSError as error:
            print(f"Cannot reach Prometheus at {PROMETHEUS}: {error}")
            return 1
        if i < args.repeat - 1:
            time.sleep(args.every)
    return 0


if __name__ == "__main__":
    sys.exit(main())