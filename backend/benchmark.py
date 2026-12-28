"""7E: the numbers behind the benchmark charts.

This file does NOT calculate accuracy itself. It asks evals/score_agents.py (the scorer you already trust) for the
results, so the dashboard and the printed tables can never disagree. It is read again on every request, so when a
batch finishes and you reload the page, the new numbers show up without restarting anything.
"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCORER = ROOT / "evals" / "score_agents.py"


def _load_scorer():
    spec = importlib.util.spec_from_file_location("score_agents", SCORER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def summary() -> dict:
    scorer = _load_scorer()
    info, runs = scorer.load()
    systems = [s for s in scorer.ORDER if s in runs]
    if len(systems) < 2:
        return {"ready": False, "message": "Not enough results yet. Run: python agent/batch.py verified --quick"}
    sids = sorted(set.intersection(*(set(runs[s]) for s in systems)) & set(info))
    if not sids:
        return {"ready": False, "message": "No scenario has a result from every system yet."}

    key = {scorer.BASELINE: "baseline", scorer.SINGLE: "single", scorer.MULTI: "multi", scorer.VERIFIED: "verified"}
    names = {scorer.BASELINE: "Rule-based baseline", scorer.SINGLE: "Single agent",
             scorer.MULTI: "Team of agents", scorer.VERIFIED: "Team + checker"}
    n = len(sids)

    overall = []
    for s in systems:
        p = scorer.share(runs[s], sids, "both")
        low, high = scorer.wilson(p, n)
        overall.append({
            "id": key[s], "name": names[s],
            "both": round(100 * p, 1), "low": round(100 * low, 1), "high": round(100 * high, 1),
            "fault_type": round(100 * scorer.share(runs[s], sids, "type"), 1),
            "service": round(100 * scorer.share(runs[s], sids, "service"), 1),
            "calls": round(scorer.mean(r["calls"] for sid in sids for r in runs[s][sid]), 1),
            "seconds": round(scorer.mean(r["seconds"] for sid in sids for r in runs[s][sid]), 1),
        })

    def groups(field, values):
        out = []
        for value in values:
            members = [sid for sid in sids if info[sid][field] == value]
            if members:
                out.append({"name": str(value), "n": len(members),
                            "values": {key[s]: round(100 * scorer.share(runs[s], members, "both"), 1) for s in systems}})
        return out

    levels = sorted({info[sid]["level"] for sid in sids if info[sid]["level"] is not None})

    rows = [r for r in scorer.read_jsonl(scorer.AGENT_FILE) if not r.get("error") and r["version"] == "verified"]
    objected = sum(1 for r in rows if (r.get("verifier") or {}).get("objections"))
    changed = sum(1 for r in rows if (r.get("verifier") or {}).get("revised"))

    return {
        "ready": True,
        "n": n,
        "systems": [{"id": key[s], "name": names[s]} for s in systems],
        "overall": overall,
        "by_fault": groups("fault", sorted({info[sid]["fault"] for sid in sids})),
        "by_level": groups("level", levels),
        "checker": {"runs": len(rows), "objected": objected, "changed_answer": changed},
    }
