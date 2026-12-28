"""7B: replay a saved investigation as if it were running live. No model calls, no quota.

A saved run (the .json files that the agents write) is turned into the event list from events.py.
The timing is made up (short pauses), because the saved files do not record when each step happened.
"""
import re
from pathlib import Path

from .events import EDGES, FAULTS, LABELS, SERVICES, STAGES, make

ROOT = Path(__file__).resolve().parents[1]
# Where saved runs are looked for, in this order. backend/replays is for runs you choose to keep in the repository.
SEARCH = [ROOT / "backend" / "replays", ROOT / "agent" / "runs" / "batch", ROOT / "agent" / "runs"]

PAUSE_START, PAUSE_TOOL, PAUSE_SUSPECT, PAUSE_FINISH, PAUSE_ANSWER = 0.4, 0.9, 0.5, 0.8, 0.6

BATCH_NAME = re.compile(r"^(single|multi|verified)-(s\d+)-run\d+\.json$")
RUN_NAME = re.compile(r"^(s\d+)-(multi|verified)-\d{8}-\d{6}\.json$")
SINGLE_NAME = re.compile(r"^(s\d+)-\d{8}-\d{6}\.json$")


def find_run(scenario_id: str, version: str):
    """The newest saved run for this scenario and agent version, or None. scenario_id must already be validated."""
    patterns = [f"{version}-{scenario_id}-run*.json"]
    patterns.append(f"{scenario_id}-2*.json" if version == "single" else f"{scenario_id}-{version}-*.json")
    found = [path for folder in SEARCH if folder.is_dir() for pattern in patterns for path in folder.glob(pattern)]
    if not found and version == "multi":
        return find_run(scenario_id, "verified")           # the team without checker is inside every verified run
    return max(found, key=lambda path: path.stat().st_mtime) if found else None


def available() -> dict:
    """{scenario id: [agent versions that have a saved run]}"""
    result = {}
    for folder in SEARCH:
        if not folder.is_dir():
            continue
        for path in folder.glob("*.json"):
            if match := BATCH_NAME.match(path.name):
                version, sid = match.groups()
            elif match := RUN_NAME.match(path.name):
                sid, version = match.groups()
            elif match := SINGLE_NAME.match(path.name):
                sid, version = match.group(1), "single"
            else:
                continue
            result.setdefault(sid, set()).add(version)
    for versions in result.values():                         # the "agent team" can be shown from any verified run
        if "verified" in versions:
            versions.add("multi")
    return {sid: sorted(versions) for sid, versions in sorted(result.items())}


def suspect_from_report(text: str):
    """The analysts end their report with SUSPECT_SERVICE / FAULT_HINT / CONFIDENCE lines."""
    service = re.search(r"SUSPECT_SERVICE:\s*([\w-]+)", text or "")
    if not service or service.group(1) not in SERVICES:
        return None
    fault = re.search(r"FAULT_HINT:\s*(\w+)", text or "")
    confidence = re.search(r"CONFIDENCE:\s*(\w+)", text or "")
    return {"service": service.group(1), "fault_type": fault.group(1) if fault and fault.group(1) in FAULTS else None,
            "confidence": confidence.group(1).lower() if confidence else None}


def evidence_from_text(text: str) -> list:
    lines, collecting = [], False
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("EVIDENCE"):
            collecting = True
        elif collecting and line.startswith("- "):
            lines.append(line[2:])
    return lines


def usage_for(run: dict, node: str) -> dict:
    rows = [u for u in run.get("usage_by_node", []) if u.get("node") == node]
    return {"model_calls": len(rows),
            "tokens": sum(u["prompt_tokens"] + u["answer_tokens"] + u["thinking_tokens"] for u in rows)}


def tool_event(step: str, record: dict):
    error = (record.get("payload") or {}).get("error")
    extra = {"error": str(error)[:200]} if error else {}
    return make("tool_call", step=step, tool=record.get("tool"), args=record.get("args", {}),
                chars=record.get("chars", 0), ok=not error, **extra), PAUSE_TOOL


def interleave(first: list, second: list) -> list:
    """Two analysts work at the same time, so their tool calls are shown alternately."""
    merged = []
    for i in range(max(len(first), len(second))):
        merged += [lst[i] for lst in (first, second) if i < len(lst)]
    return merged


def answer_summary(answer: dict) -> dict:
    return {"service": answer.get("root_cause_service"), "fault_type": answer.get("fault_type"),
            "confidence": answer.get("confidence")}


def events_from_run(run: dict, version: str, scenario_id: str) -> list:
    """Returns a list of ((event name, data), pause in seconds before sending it)."""
    out = []
    add = lambda event, pause=0.0: out.append((event, pause))
    if version == "multi" and run.get("verification"):
        # A verified run is the team plus the checker. The team alone is the same run without the checker steps, and
        # (if the checker ever changed the answer) with the lead's FIRST answer.
        check, first_try = run["verification"], ((run["verification"].get("attempts") or [{}])[0].get("answer"))
        run = {key: value for key, value in run.items() if key != "verification"}
        if check.get("revised") and first_try:
            run["answer"] = {"service": first_try["root_cause_service"], "fault_type": first_try["fault_type"],
                             "confidence": first_try["confidence"]}
    start, end = run["window"]
    add(make("run_started", scenario_id=scenario_id, start=start, end=end, agent=version, mode="replay",
             model=run.get("model"), stages=STAGES[version], services=SERVICES, edges=EDGES))

    def begin(step):
        add(make("step_started", step=step, label=LABELS[step]), PAUSE_START)

    def suspect(step, found, rank=1):
        if found:
            add(make("suspect_update", step=step, service=found["service"], fault_type=found.get("fault_type"),
                     confidence=found.get("confidence"), rank=rank), PAUSE_SUSPECT)

    steps = run.get("steps", [])
    final_text = run.get("final_text", "")
    answer = run.get("answer") or {}
    check = run.get("verification") or {}
    attempts = check.get("attempts") or []
    first = attempts[0]["answer"] if attempts and attempts[0].get("answer") else None
    first_summary = answer_summary(first) if first else None

    if version == "single":
        begin("investigator")
        for record in steps:
            add(*tool_event("investigator", record))
        usage = run.get("usage", {})
        add(make("step_finished", step="investigator", summary={"report": final_text},
                 model_calls=usage.get("model_calls", 0),
                 tokens=sum(usage.get(k, 0) for k in ("prompt_tokens", "answer_tokens", "thinking_tokens"))), PAUSE_FINISH)
    else:
        by_agent = lambda name: [s for s in steps if s.get("agent") == name]
        begin("triage")
        for record in by_agent("triage"):
            add(*tool_event("triage", record))
        triage = run.get("triage") or {}
        for rank, item in enumerate(triage.get("suspects", []), 1):
            suspect("triage", {"service": item["service"], "fault_type": None, "confidence": None}, rank)
        add(make("step_finished", step="triage", summary={"suspects": triage.get("suspects", []),
                                                           "symptoms": triage.get("symptoms", [])},
                 **usage_for(run, "triage")), PAUSE_FINISH)

        begin("metrics_agent")
        begin("trace_agent")
        for record in interleave(by_agent("metrics_agent"), by_agent("trace_agent")):
            add(*tool_event(record["agent"], record))
        for name, key in (("metrics_agent", "metrics_report"), ("trace_agent", "trace_report")):
            report = run.get(key, "")
            suspect(name, suspect_from_report(report))
            add(make("step_finished", step=name, summary={"report": report}, **usage_for(run, name)), PAUSE_FINISH)

        begin("conclude")
        lead = first_summary or {"service": answer.get("service"), "fault_type": answer.get("fault_type"),
                                 "confidence": answer.get("confidence")}
        lead_evidence = (first or {}).get("evidence") or evidence_from_text(final_text)
        suspect("conclude", {"service": lead["service"], "fault_type": lead["fault_type"],
                             "confidence": lead["confidence"]} if lead["service"] in SERVICES else None)
        add(make("step_finished", step="conclude", summary={"answer": lead, "evidence": lead_evidence},
                 **usage_for(run, "conclude")), PAUSE_FINISH)

        for number, attempt in enumerate(attempts):
            if number > 0:                                   # the lead reconsidered after an objection
                begin("reconsider")
                revised = answer_summary(attempt["answer"]) if attempt.get("answer") else lead
                suspect("reconsider", {**revised} if revised["service"] in SERVICES else None)
                add(make("step_finished", step="reconsider",
                         summary={"answer": revised, "evidence": (attempt.get("answer") or {}).get("evidence", [])},
                         **usage_for(run, "reconsider")), PAUSE_FINISH)
            if attempt.get("answer") is None:
                continue
            begin("verify")
            objections = [{"rule": o.get("rule"), "text": o.get("text")} for o in attempt.get("objections", [])]
            add(make("step_finished", step="verify", summary={"passed": not objections, "objections": objections},
                     model_calls=0, tokens=0), PAUSE_FINISH)

    unresolved = [o if isinstance(o, str) else o.get("rule") for o in check.get("unresolved", [])]
    add(make("final_answer", service=answer.get("service"), fault_type=answer.get("fault_type"),
             confidence=answer.get("confidence"), evidence=evidence_from_text(final_text),
             first_answer=first_summary, revised=bool(check.get("revised")), unresolved=unresolved), PAUSE_ANSWER)
    key = run.get("key") or {}
    right_service = answer.get("service") == key.get("service")
    right_type = answer.get("fault_type") == key.get("fault_type")
    add(make("done", key=key, correct={"service": right_service, "fault_type": right_type,
                                       "both": right_service and right_type}, usage=run.get("usage", {})), PAUSE_ANSWER)
    return out
