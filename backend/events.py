"""7B: the events contract. The exact messages the backend sends to the dashboard, and the facts both sides rely on.

The dashboard (7C, 7D) is written against THIS list. Replay (saved investigations) and live runs send the same events,
so the page cannot tell them apart.

event            when                                   data
---------------  -------------------------------------  ---------------------------------------------------------
run_started      once, first                            scenario_id, start, end, agent, mode, model, stages, services, edges
step_started     a stage of the investigation begins    step, label
tool_call        a stage used one of the read-only      step, tool, args, chars, ok  (+ error when ok is false)
                 tools
suspect_update   a stage named a suspect service        step, service, fault_type (or null), confidence (or null), rank
step_finished    a stage is done                        step, summary (depends on the step), model_calls, tokens
final_answer     the investigation's answer             service, fault_type, confidence, evidence, first_answer, revised, unresolved
done             once, last: the answer key is shown    key, correct, usage
error            something went wrong; the stream ends  message
live_phase       live runs only: where the "break the     phase, message, elapsed, total (+ failure on the first one)
                 shop" run is (injecting, collecting,
                 settling, investigating)

`summary` by step:  triage -> suspects, symptoms | metrics_agent / trace_agent -> report |
                    conclude / reconsider -> answer, evidence | verify -> passed, objections | investigator -> report
Notes:
 - The answer key appears ONLY in `done`, after the answer. Nothing before it contains the key.
 - `stages` tells the page which steps this agent version has, in order (the single agent has just one).
 - In a live run the page also gets `live_phase` events before run_started. `failure` names what the USER broke; the
   agent never receives it. Tool calls of a live run arrive when their stage finishes, not one by one.
 - Tool results are not sent (they are large). The page shows the tool name, its arguments and its size.
"""

SERVICES = ["api-gateway", "order-service", "payment-service", "inventory-service"]
FAULTS = ["latency", "errors", "memory_leak", "pool_exhaustion"]
EDGES = [["api-gateway", "order-service"], ["order-service", "payment-service"], ["order-service", "inventory-service"]]

STAGES = {
    "single": ["investigator"],
    "multi": ["triage", "metrics_agent", "trace_agent", "conclude"],
    "verified": ["triage", "metrics_agent", "trace_agent", "conclude", "verify"],
}

LABELS = {
    "investigator": "Investigator: using the tools to find the cause",
    "triage": "Triage: looking at all metrics and the call graph",
    "metrics_agent": "Metrics analyst: checking metrics and logs",
    "trace_agent": "Trace analyst: following requests through the services",
    "conclude": "Lead engineer: deciding the root cause",
    "verify": "Checker: testing the answer against the measurements",
    "reconsider": "Lead engineer: reconsidering after the checker's objection",
}

REQUIRED = {
    "run_started": {"scenario_id", "start", "end", "agent", "mode", "model", "stages", "services", "edges"},
    "step_started": {"step", "label"},
    "tool_call": {"step", "tool", "args", "chars", "ok"},
    "suspect_update": {"step", "service", "fault_type", "confidence", "rank"},
    "step_finished": {"step", "summary", "model_calls", "tokens"},
    "final_answer": {"service", "fault_type", "confidence", "evidence", "first_answer", "revised", "unresolved"},
    "done": {"key", "correct", "usage"},
    "error": {"message"},
    "live_phase": {"phase", "message", "elapsed", "total"},
}


def make(name: str, **data):
    """Build one event and check it against the contract, so a typo is caught here and not in the browser."""
    missing = REQUIRED[name] - set(data)
    if missing:
        raise ValueError(f"event '{name}' is missing {sorted(missing)}")
    return name, data
