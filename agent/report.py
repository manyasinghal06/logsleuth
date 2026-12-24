"""6E: turn one finished investigation into a readable incident report (one extra model call).

    python agent/report.py s06                                      newest saved run of s06 (verified, else multi)
    python agent/report.py agent/runs/s06-verified-2026....json     a specific saved run

The report may only use what the investigation already found: the analysts' reports, the final answer and
the verifier's notes. It cannot look anything up. The suggested steps are NOT written by the model: they come from a
fixed checklist for the kind of fault (PLAYBOOK below), because a small model made up a wrong step from a routine log line.
Used later by the dashboard (Phase 7) through write_report().
"""
import asyncio
import json
import sys
from pathlib import Path

from pydantic import BaseModel, Field

import config
import llm
import prompts
import tracing
from multi_agent import structured_call


class IncidentReport(BaseModel):
    title: str = Field(description="One line, for example 'Inventory service ran out of database connections'")
    summary: str = Field(description="2 to 3 plain sentences for someone who does not know the system")
    root_cause: str = Field(description="Which service, what exactly was wrong, and why that explains the symptoms")
    impact: list[str] = Field(description="What users or other services experienced, with numbers from the material")
    evidence: list[str] = Field(description="3 to 6 facts with numbers, taken from the material")
    ruled_out: list[str] = Field(description="Other services or fault types that were considered and why they do not fit")
    caveats: list[str] = Field(description="What is still uncertain, including any objection that stayed unresolved")


REPORT_PROMPT = prompts.SHOP + """

You are writing the incident report for the engineer on call. You receive the final answer of an investigation, \
the triage note, the reports of two analysts and the notes of an automatic checker.

Rules:
- Use ONLY facts that appear in the material. Do not invent numbers, times, services or causes.
- Write in plain words. Explain terms briefly (for example "p95 = the response time that 95 percent of requests beat").
- Client errors such as 404 and 409 are normal traffic in this shop (about one request in ten). They are not faults. \
Never mention them, and never use log lines about missing or non-existent items as evidence.
- Every item under "ruled out" must give a measured reason with a number (for example "error rate 0.0%"), \
never "because the real cause is something else".
- Caveats are real uncertainties only. If the checker raised an objection that was not resolved, say so. \
If there is nothing uncertain, write a single item: "None identified."
- Answer in the required JSON format."""


# Suggested steps are a fixed checklist per kind of fault, not model-written.
PLAYBOOK = {
    "pool_exhaustion": [
        "Find what keeps {service}'s database connections busy: slow queries, or code that holds a connection while it waits for something else.",
        "Check that every connection is handed back after use (for example with `async with pool.acquire()`).",
        "Raise the pool size only after that. A bigger pool on a slow database often just moves the queue.",
        "Add an alert for when in-use connections stay at the maximum for more than a minute.",
    ],
    "latency": [
        "Look at {service}'s own work and at what it waits for (database, other service, network). Find which part got slow.",
        "Check what changed shortly before the slowdown: a release, a configuration change or a jump in traffic.",
        "Check that every caller has a sensible timeout, so one slow service cannot hold up the whole chain.",
        "Add an alert on the p95 response time of {service}.",
    ],
    "errors": [
        "Read the error logs of {service} for the failing requests and find the first error that appears.",
        "Check what changed shortly before the errors began: a release, a configuration change or a failing dependency.",
        "If a release is the cause, roll it back first and investigate afterwards.",
        "Add an alert on the 5xx error rate of {service}.",
    ],
    "memory_leak": [
        "Restart {service} for short-term relief. This hides the leak, it does not fix it.",
        "Take a memory profile of {service} over time and find the objects that keep growing.",
        "Check what changed shortly before the memory began growing: a release or a configuration change.",
        "Set a memory limit and an alert on memory growth per minute for {service}.",
    ],
}

# Lines about routine client errors are never evidence. Dropped in code because a small model ignored the rule above.
ROUTINE_NOISE = ("non-existent", "nonexistent", "not found", "404", "409", "missing item", "unknown item")


def keep_line(text: str, needs_number: bool = False) -> bool:
    low = text.lower()
    if any(word in low for word in ROUTINE_NOISE):
        return False
    return any(ch.isdigit() for ch in text) if needs_number else True


def clean(report: "IncidentReport") -> "IncidentReport":
    """Code-side guard: evidence must not rest on routine 404/409 noise; ruled-out lines must contain a number."""
    report.evidence = [line for line in report.evidence if keep_line(line)]
    report.impact = [line for line in report.impact if keep_line(line)]
    report.ruled_out = [line for line in report.ruled_out if keep_line(line, needs_number=True)]
    return report


def find_run(argument: str):
    if argument.endswith(".json"):
        path = Path(argument)
        return path if path.is_absolute() else config.ROOT / path
    for tag in ("verified", "multi"):
        found = sorted(config.RUNS_DIR.glob(f"{argument}-{tag}-*.json"))
        if found:
            return found[-1]
    sys.exit(f"No saved verified or multi-agent run for '{argument}'. Run: python agent/verified_agent.py {argument}")


def material(run: dict) -> str:
    start, end = run["window"]
    parts = [f"INCIDENT WINDOW (UTC): {start} to {end}",
             f"FINAL ANSWER OF THE INVESTIGATION:\n{run['final_text']}",
             f"TRIAGE NOTE:\n{json.dumps(run.get('triage', {}))}",
             f"METRICS AND LOGS ANALYST REPORT:\n{run.get('metrics_report', '')}",
             f"TRACE ANALYST REPORT:\n{run.get('trace_report', '')}"]
    if run.get("notes"):
        parts.append("AUTOMATIC CHECKER NOTES:\n" + "\n".join(run["notes"]))
    return "\n\n".join(parts)


def checker_sentence(run: dict) -> str:
    """One sentence about what the automatic checker (6D verifier) said, for the report footer."""
    check = run.get("verification")
    attempts = (check or {}).get("attempts") or []
    if not attempts or attempts[0]["answer"] is None:
        return "No automatic checks were run."
    rules = ", ".join(o["rule"] for o in attempts[0]["objections"])
    if not attempts[0]["objections"]:
        return "An automatic checker found no contradiction between the answer and the measurements."
    if check["unresolved"]:
        return f"An automatic checker objected to the answer ({rules}) and the objection was not resolved."
    return f"An automatic checker challenged the first answer ({rules}); the revised answer passed the checks."


def render(run: dict, report: IncidentReport) -> str:
    start, end = run["window"]
    answer = run["answer"]

    def bullets(items):
        return "\n".join(f"- {item}" for item in items) or "- none"

    steps = [step.format(service=answer["service"]) for step in PLAYBOOK.get(answer["fault_type"], [])]
    actions = "\n".join(f"{i}. {item}" for i, item in enumerate(steps, 1)) or "- none"
    checker = checker_sentence(run)
    return (f"# {report.title}\n\n"
            f"**When:** {start} to {end} (UTC)  \n"
            f"**Root cause:** {answer['service']}, {answer['fault_type']}  "
            f"(confidence: {answer.get('confidence') or 'not stated'})\n\n"
            f"## Summary\n{report.summary}\n\n"
            f"## What went wrong\n{report.root_cause}\n\n"
            f"## Impact\n{bullets(report.impact)}\n\n"
            f"## Evidence\n{bullets(report.evidence)}\n\n"
            f"## What was ruled out\n{bullets(report.ruled_out) if report.ruled_out else '- Nothing could be ruled out with a measured reason.'}\n\n"
            f"## Suggested next steps (standard checklist for this kind of fault)\n{actions}\n\n"
            f"## Caveats\n{bullets(report.caveats)}\n\n"
            f"---\n*Written by LogSleuth from the investigation's own findings. {checker} "
            f"The suggested steps are a fixed checklist, not part of the investigation, and have not been carried out.*\n")


async def write_report(llm_client, run: dict):
    """Returns (markdown text, usage record). The text is None if the model gave no valid report."""
    report, usage = await structured_call(llm_client, REPORT_PROMPT, material(run), IncidentReport, "report")
    return (render(run, clean(report)) if report else None), usage


async def main(argument: str) -> None:
    path = find_run(argument)
    run = json.loads(path.read_text())
    print(f"Writing the report for {path.name}\ntracing:", "on (Langfuse)" if tracing.init() else "off", "\n")
    llm_client = tracing.wrap_genai(llm.make_client())
    with tracing.run(f"incident report {run['scenario_id']}", input={"run": path.name},
                     tags=["logsleuth", "report", run["scenario_id"]], metadata={"model": config.MODEL}):
        markdown, usage = await write_report(llm_client, run)
    tracing.flush()
    if markdown is None:
        sys.exit("The model did not return a valid report. Try again.")
    out = path.with_name(path.stem + "-report.md")
    out.write_text(markdown)
    print(markdown)
    print(f"model call tokens: prompt {usage['prompt_tokens']}, answer {usage['answer_tokens']}")
    print(f"saved: {out.relative_to(config.ROOT)}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python agent/report.py <scenario id or saved run .json>")
    asyncio.run(main(sys.argv[1]))