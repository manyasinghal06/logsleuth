"""6F: score the agents against the answer key and compare them with the rule-based baseline.

    python evals/score_agents.py

Reads evals/agent_results.jsonl (written by agent/batch.py) and evals/baseline_results.jsonl.
Prints the tables and saves the chart evals/charts/agent_accuracy.png.

Fairness rule: only scenarios that EVERY system has a result for are compared (same exam for everybody).
If a scenario was run more than once, its score is the share of runs that were right.

Systems:
  rule-based baseline       the thresholds from Phase 5 (no AI)
  single agent (6A)         one model with tools
  multi-agent (6C)          triage + two analysts + lead. Taken from the FIRST answer of the verified runs, i.e. the
                            answer before the checker looked at it (a separate 'multi' batch is used if you ran one)
  multi-agent + checker     the final answer of the verified runs (6D)
"""
import json
from math import sqrt
from pathlib import Path

HERE = Path(__file__).resolve().parent
AGENT_FILE = HERE / "agent_results.jsonl"
BASELINE_FILE = HERE / "baseline_results.jsonl"
CHART = HERE / "charts" / "agent_accuracy.png"

BASELINE = "rule-based baseline"
SINGLE = "single agent (6A)"
MULTI = "multi-agent (6C)"
VERIFIED = "multi-agent + checker (6D)"
ORDER = [BASELINE, SINGLE, MULTI, VERIFIED]
SHORT = {BASELINE: "rule-based\nbaseline", SINGLE: "single agent\n(6A)", MULTI: "multi-agent\n(6C)",
         VERIFIED: "multi-agent\n+ checker (6D)"}
COLORS = {BASELINE: "#7f7f7f", SINGLE: "#0072B2", MULTI: "#E69F00", VERIFIED: "#009E73"}


def read_jsonl(path: Path) -> list:
    return [json.loads(line) for line in open(path) if line.strip()] if path.exists() else []


def wilson(p: float, n: int, z: float = 1.96):
    """95% range for a share p measured on n cases. Small n gives a wide range, which is the honest message."""
    if n == 0:
        return 0.0, 0.0
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return max(0.0, centre - half), min(1.0, centre + half)


def mean(values) -> float:
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def load():
    """Returns (info, runs): info[sid] = fault type and level; runs[system][sid] = list of run dicts."""
    info, runs = {}, {name: {} for name in ORDER}
    for row in read_jsonl(BASELINE_FILE):
        sid = row["scenario_id"]
        info[sid] = {"fault": row["truth_type"], "level": row.get("level")}
        runs[BASELINE][sid] = [{"both": row["both_right"], "type": row["type_right"],
                                "service": row["service_right"], "calls": 0, "seconds": 0}]
    agent_rows = [r for r in read_jsonl(AGENT_FILE) if not r.get("error")]
    separate_multi = any(r["version"] == "multi" for r in agent_rows)
    for r in agent_rows:
        sid = r["scenario_id"]
        base = {"both": r["both_ok"], "type": r["type_ok"], "service": r["service_ok"],
                "calls": r["model_calls"], "seconds": r["seconds"]}
        if r["version"] == "single":
            runs[SINGLE].setdefault(sid, []).append(base)
        elif r["version"] == "multi":
            runs[MULTI].setdefault(sid, []).append(base)
        elif r["version"] == "verified":
            runs[VERIFIED].setdefault(sid, []).append(base)
            v = r.get("verifier")
            if v and not separate_multi:
                first_type = v["first_fault_type"] == r["key_fault_type"]
                first_service = v["first_service"] == r["key_service"]
                runs[MULTI].setdefault(sid, []).append(
                    {"both": bool(v["first_both_ok"]), "type": first_type, "service": first_service,
                     "calls": r["model_calls"] - (1 if v["revised"] else 0), "seconds": r["seconds"]})
    return info, {name: by_id for name, by_id in runs.items() if by_id}


def share(system_runs: dict, sids, field: str) -> float:
    return mean(mean(run[field] for run in system_runs[sid]) for sid in sids)


def pct(x: float) -> str:
    return f"{100 * x:3.0f}%"


def is_right(system_runs: dict, sid: str) -> bool:
    return mean(run["both"] for run in system_runs[sid]) >= 0.5


def main() -> None:
    info, runs = load()
    systems = [s for s in ORDER if s in runs]
    if len(systems) < 2:
        raise SystemExit("Not enough results yet. Run: python agent/batch.py verified --quick")
    sids = sorted(set.intersection(*(set(runs[s]) for s in systems)) & set(info))
    if not sids:
        raise SystemExit("No scenario has a result from every system yet.")
    n = len(sids)
    print(f"Compared on {n} scenarios that every system has a result for: {', '.join(sids) if n <= 12 else '...'}")
    repeated = {s: sum(1 for sid in sids if len(runs[s][sid]) > 1) for s in systems}
    if any(repeated.values()):
        print("Scenarios with more than one run:", {s: c for s, c in repeated.items() if c})

    print("\n=== OVERALL ===")
    print(f"{'system':28} {'both right':>10} {'95% range':>11} {'fault type':>11} {'service':>8} {'calls/run':>10} {'sec/run':>8}")
    for s in systems:
        both = share(runs[s], sids, "both")
        low, high = wilson(both, n)
        calls = mean(run["calls"] for sid in sids for run in runs[s][sid])
        seconds = mean(run["seconds"] for sid in sids for run in runs[s][sid])
        print(f"{s:28} {pct(both):>10} {f'{100 * low:.0f}-{100 * high:.0f}%':>11} "
              f"{pct(share(runs[s], sids, 'type')):>11} {pct(share(runs[s], sids, 'service')):>8} "
              f"{calls:>10.1f} {seconds:>8.0f}")
    print(f"(95% range: with only {n} scenario(s) the true accuracy could be anywhere in that range. "
          "Differences smaller than the range are not proof.)")

    def table(title, key, values):
        print(f"\n=== {title} (both right) ===")
        print(f"{'':22}" + "".join(f"{s[:26]:>28}" for s in systems))
        for value in values:
            group = [sid for sid in sids if info[sid][key] == value]
            if group:
                print(f"{f'{value} (n={len(group)})':22}" + "".join(f"{pct(share(runs[s], group, 'both')):>28}" for s in systems))

    table("BY FAULT TYPE", "fault", sorted({info[sid]["fault"] for sid in sids}))
    levels = sorted({info[sid]["level"] for sid in sids if info[sid]["level"] is not None})
    if levels:
        table("BY SEVERITY LEVEL (1 = weakest fault, as in the baseline file)", "level", levels)

    print("\n=== HEAD TO HEAD WITH THE BASELINE (a run counts as right if at least half of its runs were) ===")
    for s in systems[1:]:
        fixed = [sid for sid in sids if not is_right(runs[BASELINE], sid) and is_right(runs[s], sid)]
        broke = [sid for sid in sids if is_right(runs[BASELINE], sid) and not is_right(runs[s], sid)]
        print(f"{s}:\n   fixed {len(fixed)} the baseline got wrong: {', '.join(fixed) or '-'}"
              f"\n   broke {len(broke)} the baseline got right: {', '.join(broke) or '-'}")

    if MULTI in runs and VERIFIED in runs:
        print("\n=== WHAT THE CHECKER CHANGED (6C answer vs final answer, same runs) ===")
        helped = [sid for sid in sids if not is_right(runs[MULTI], sid) and is_right(runs[VERIFIED], sid)]
        hurt = [sid for sid in sids if is_right(runs[MULTI], sid) and not is_right(runs[VERIFIED], sid)]
        print(f"   turned wrong into right: {len(helped)} ({', '.join(helped) or '-'})")
        print(f"   turned right into wrong: {len(hurt)} ({', '.join(hurt) or '-'})")

    for s in systems[1:]:
        mixed = [sid for sid in sids if 0 < mean(run["both"] for run in runs[s][sid]) < 1 and len(runs[s][sid]) > 1]
        if any(len(runs[s][sid]) > 1 for sid in sids):
            print(f"\n{s}: {len(mixed)} scenarios gave a different outcome on different runs: {', '.join(mixed) or '-'}")

    draw_chart(info, runs, systems, sids)


def draw_chart(info, runs, systems, sids) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    faults = sorted({info[sid]["fault"] for sid in sids})
    figure, (left, right) = plt.subplots(1, 2, figsize=(13, 4.8), gridspec_kw={"width_ratios": [1, 2]})
    n = len(sids)
    for i, s in enumerate(systems):
        p = share(runs[s], sids, "both")
        low, high = wilson(p, n)
        left.bar(i, 100 * p, color=COLORS[s], width=0.65)
        left.errorbar(i, 100 * p, yerr=[[100 * (p - low)], [100 * (high - p)]], color="#333333", capsize=4, linewidth=1.2)
        left.text(i, 3, f"{100 * p:.0f}%", ha="center", va="bottom", color="white", fontsize=12, fontweight="bold")
    left.set_xticks(range(len(systems)))
    left.set_xticklabels([SHORT[s] for s in systems], fontsize=8)
    left.set_ylim(0, 112)
    left.set_ylabel("scenarios with service AND fault type right (%)")
    left.set_title(f"Overall, {n} scenarios (bars: 95% range)")
    width = 0.8 / len(systems)
    for i, s in enumerate(systems):
        values = [100 * share(runs[s], [sid for sid in sids if info[sid]["fault"] == f], "both") for f in faults]
        positions = [j + i * width for j in range(len(faults))]
        right.bar(positions, values, width=width * 0.92, color=COLORS[s], label=s)
        for x, value in zip(positions, values):
            right.text(x, value + 1.5, f"{value:.0f}", ha="center", fontsize=7)
    right.set_xticks([j + width * (len(systems) - 1) / 2 for j in range(len(faults))])
    right.set_xticklabels([f"{f}\n(n={sum(1 for sid in sids if info[sid]['fault'] == f)})" for f in faults])
    right.set_ylim(0, 112)
    right.set_title("By fault type")
    right.legend(fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=4, frameon=False)
    for ax in (left, right):
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", alpha=0.25)
    figure.tight_layout()
    CHART.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(CHART, dpi=150, bbox_inches="tight")
    print(f"\nchart saved: {CHART.relative_to(HERE.parent)}")


if __name__ == "__main__":
    main()