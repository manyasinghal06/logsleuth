"""
Phase 4C: score the rule-based baseline on the 50-scenario answer key.

What this script does, in order:
  1. Read the answer key (evals/ground_truth.jsonl).
  2. Ask the baseline to guess what broke in each scenario (it queries Prometheus
     for the past time window of each scenario).
  3. Save every guess to evals/baseline_results.jsonl.
  4. Compare guesses with the answer key and print summary tables.
  5. Draw one chart: evals/charts/baseline_accuracy.png

Run it from the project folder, with the virtual environment on:
    source .venv/bin/activate
    python evals/score_baseline.py

The baseline's thresholds are FROZEN. Do not tune them after seeing these results,
otherwise the benchmark stops being a fair test.
"""
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # draw to a file, no window needed (we are in WSL)
import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "baselines"))
import rule_based  # noqa: E402  (our baseline from Phase 4A)

GROUND_TRUTH = ROOT / "evals" / "ground_truth.jsonl"
RESULTS = ROOT / "evals" / "baseline_results.jsonl"
CHART = ROOT / "evals" / "charts" / "baseline_accuracy.png"

FAULT_ORDER = ["latency", "errors", "memory_leak", "pool_exhaustion"]

# Which entry inside "params" says how severe the fault was.
SEVERITY_KEYS = {
    "latency": ["ms", "latency_ms"],
    "errors": ["rate", "error_rate"],
    "memory_leak": ["leak_kb"],
    "pool_exhaustion": ["ms", "latency_ms"],
}


# ---------------------------------------------------------------- step 1: load
def load_answer_key() -> list[dict]:
    """Read the answer key. If a scenario appears twice, keep the LAST record."""
    latest = {}
    for line in GROUND_TRUTH.read_text().splitlines():
        if line.strip():
            rec = json.loads(line)
            latest[rec["scenario_id"]] = rec
    # Drop experiments that were cut short: their data is not trustworthy.
    return [r for r in latest.values() if not r.get("interrupted")]


def severity_value(fault_type: str, params: dict):
    for key in SEVERITY_KEYS.get(fault_type, []):
        if key in params:
            return params[key]
    return None


# ----------------------------------------------------------- step 2: run baseline
def run_baseline(records: list[dict]) -> pd.DataFrame:
    rows = []
    for i, rec in enumerate(sorted(records, key=lambda r: r["scenario_id"]), 1):
        try:
            guess = rule_based.run_record(rec)
        except Exception as exc:  # e.g. Prometheus has no data for that time
            guess = {"fault_type": "no_data", "root_cause_service": None,
                     "reason": f"baseline crashed: {exc}"}
        truth_type = rec["fault_type"]
        truth_service = rec["root_cause_service"]
        type_right = guess["fault_type"] == truth_type
        service_right = guess["root_cause_service"] == truth_service
        rows.append({
            "scenario_id": rec["scenario_id"],
            "truth_type": truth_type,
            "truth_service": truth_service,
            "severity_value": severity_value(truth_type, rec.get("params", {})),
            "guess_type": guess["fault_type"],
            "guess_service": guess["root_cause_service"],
            "reason": guess["reason"],
            "type_right": type_right,
            "service_right": service_right,
            "both_right": type_right and service_right,
        })
        print(f"  [{i}/{len(records)}] {rec['scenario_id']}  truth={truth_type}@{truth_service}"
              f"  guess={guess['fault_type']}@{guess['root_cause_service']}"
              f"  {'OK' if type_right and service_right else 'miss'}")

    df = pd.DataFrame(rows)

    # Severity level inside each fault type: 1 = mildest, higher = harsher.
    df["level"] = (
        df.groupby("truth_type")["severity_value"].rank(method="dense").astype("Int64")
    )
    return df


# ------------------------------------------------------------- step 3: save guesses
def save_results(df: pd.DataFrame) -> None:
    # One JSON object per line; pandas writes missing values as null.
    df.to_json(RESULTS, orient="records", lines=True)


# -------------------------------------------------------------- step 4: summaries
def pct(series) -> str:
    return f"{series.mean() * 100:.0f}%"


def print_summary(df: pd.DataFrame) -> None:
    n = len(df)
    print("\n=== OVERALL ===")
    print(f"Scenarios scored : {n}")
    print(f"Type right       : {df.type_right.sum()}/{n}  ({pct(df.type_right)})")
    print(f"Service right    : {df.service_right.sum()}/{n}  ({pct(df.service_right)})")
    print(f"Both right       : {df.both_right.sum()}/{n}  ({pct(df.both_right)})")

    print("\n=== BY FAULT TYPE (fraction correct) ===")
    by_type = (
        df.groupby("truth_type")[["type_right", "service_right", "both_right"]]
        .mean().round(2).reindex(FAULT_ORDER)
    )
    by_type.insert(0, "n", df.groupby("truth_type").size().reindex(FAULT_ORDER))
    print(by_type.to_string())

    print("\n=== BOTH RIGHT BY SEVERITY LEVEL (1 = mildest) ===")
    print(
        df.pivot_table(index="truth_type", columns="level",
                       values="both_right", aggfunc="mean")
        .round(2).reindex(FAULT_ORDER).to_string()
    )

    print("\n=== CONFUSION MATRIX (rows = truth, columns = baseline's guess) ===")
    print(pd.crosstab(df.truth_type, df.guess_type).reindex(FAULT_ORDER).to_string())

    misses = df[~df.both_right]
    print(f"\n=== MISSES ({len(misses)}) ===")
    for _, r in misses.iterrows():
        guessed_service = r.guess_service if pd.notna(r.guess_service) else "-"
        print(f"{r.scenario_id}: truth={r.truth_type}@{r.truth_service} (level {r.level}) "
              f"-> guess={r.guess_type}@{guessed_service} | {r.reason}")


# ------------------------------------------------------------------ step 5: chart
# Colours: first three slots of a colour-blind-safe palette (light surface).
SURFACE = "#ffffff"
TEXT = "#191919"
TEXT_SOFT = "#666666"
GRID = "#e6e6e6"
SERIES = [
    ("type_right", "Fault type right", "#257de0"),     # blue
    ("service_right", "Service right", "#f47230"),     # orange
    ("both_right", "Both right", "#00b894"),           # aqua
]


def draw_chart(df: pd.DataFrame) -> None:
    CHART.parent.mkdir(parents=True, exist_ok=True)

    groups = [("All scenarios", df)] + [
        (ft, df[df.truth_type == ft]) for ft in FAULT_ORDER if (df.truth_type == ft).any()
    ]
    labels = [f"{name.replace('_', ' ')}\n(n={len(sub)})" for name, sub in groups]

    fig, ax = plt.subplots(figsize=(10, 5.6), dpi=160, facecolor=SURFACE)
    ax.set_facecolor(SURFACE)

    width = 0.26
    for s, (col, name, colour) in enumerate(SERIES):
        xs = [g + (s - 1) * (width + 0.02) for g in range(len(groups))]
        vals = [sub[col].mean() * 100 for _, sub in groups]
        bars = ax.bar(xs, vals, width=width, color=colour, label=name, zorder=3)
        for bar, v in zip(bars, vals):  # value labels in text ink, not series colour
            ax.text(bar.get_x() + bar.get_width() / 2, v + 1.5, f"{v:.0f}%",
                    ha="center", va="bottom", fontsize=8.5, color=TEXT)

    ax.set_xticks(range(len(groups)))
    ax.set_xticklabels(labels, fontsize=10, color=TEXT)
    ax.set_ylim(0, 112)
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.set_yticklabels([f"{t}%" for t in [0, 25, 50, 75, 100]], fontsize=9, color=TEXT_SOFT)
    ax.set_ylabel("Share of scenarios diagnosed correctly", fontsize=10, color=TEXT_SOFT)
    ax.grid(axis="y", color=GRID, linewidth=0.8, zorder=0)
    ax.tick_params(axis="both", length=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)

    ax.set_title("Rule-based baseline: accuracy on the 50-scenario benchmark",
                 loc="left", fontsize=13, color=TEXT, pad=26)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, frameon=False,
              fontsize=9.5, labelcolor=TEXT)

    fig.tight_layout()
    fig.savefig(CHART, facecolor=SURFACE)
    plt.close(fig)


# ------------------------------------------------------------------------- main
def main() -> int:
    records = load_answer_key()
    print(f"Loaded {len(records)} valid scenarios from the answer key.")
    if len(records) < 50:
        print("Warning: fewer than 50 scenarios. Is the benchmark run finished?")

    print("Running the baseline on each scenario (queries Prometheus)...")
    df = run_baseline(records)

    save_results(df)
    print(f"\nSaved guesses to {RESULTS.relative_to(ROOT)}")

    print_summary(df)

    draw_chart(df)
    print(f"\nSaved chart to {CHART.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())