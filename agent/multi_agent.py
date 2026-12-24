"""6C: triage, then two specialists working at the same time, then a lead who decides.

    python agent/multi_agent.py s15
    python agent/multi_agent.py --diagram

          START -> triage -+-> metrics_agent -+-> conclude -> END
                           +-> trace_agent ---+
"""
import asyncio
import json
import operator
import sys
from typing import Annotated, TypedDict

from fastmcp import Client
from google.genai import types
from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

import config
import llm
import prompts
import tracing
from loop import load_scenario, parse_answer, run_tool
from schemas import Conclusion, TriageReport
from specialist import run_specialist, usage_record

METRICS_TOOLS = {"query_metrics", "get_logs"}
TRACE_TOOLS = {"find_traces", "get_trace_waterfall", "get_dependency_graph"}


class State(TypedDict):
    start: str
    end: str
    overview: str                                   # raw metrics + call graph, fetched by triage (as text)
    facts: dict                                     # the same two results as data, for the 6D verifier
    triage: dict                                    # the triage note
    metrics_report: str
    trace_report: str
    conclusion: dict | None
    final_text: str
    steps: Annotated[list, operator.add]            # every tool call, from any step
    usage_log: Annotated[list, operator.add]        # every model call, from any step


async def structured_call(llm_client, system_prompt: str, text: str, model_class, node: str):
    """One model call whose answer must match a Pydantic model. Returns (object or None, usage record)."""
    cfg = types.GenerateContentConfig(system_instruction=system_prompt, response_mime_type="application/json",
                                      response_schema=model_class)
    contents = [types.Content(role="user", parts=[types.Part(text=text)])]
    response = await asyncio.to_thread(llm.generate, llm_client, contents, cfg)
    try:
        obj = model_class.model_validate_json(response.text or "")
    except ValidationError:
        obj = None
    return obj, usage_record(node, response)


def render(answer: Conclusion) -> str:
    """The lead's structured answer as the same text format the 6A agent wrote."""
    return (f"ROOT_CAUSE_SERVICE: {answer.root_cause_service}\nFAULT_TYPE: {answer.fault_type}\n"
            f"CONFIDENCE: {answer.confidence}\nEVIDENCE:\n" + "\n".join(f"- {e}" for e in answer.evidence))


def make_nodes(llm_client, mcp, mcp_tools) -> dict:
    """The steps of the team, as plain functions. 6C and 6D wire the same steps together differently."""
    window_text = lambda s: f"An incident happened between {s['start']} and {s['end']} (UTC)."

    async def triage(state: State) -> dict:
        window = {"start": state["start"], "end": state["end"]}
        steps, pieces, facts = [], [], {}
        for name, key in (("query_metrics", "metrics"), ("get_dependency_graph", "graph")):   # the same two looks every time
            payload, size = await run_tool(mcp, name, window)
            if "result" in payload:                                   # keep the numbers as data too
                facts[key] = json.loads(json.dumps(payload["result"], default=str))
            print(f"  [triage] {name}  -> {size} chars" + ("  ERROR: " + payload["error"][:100] if "error" in payload else ""))
            steps.append({"agent": "triage", "tool": name, "args": window, "chars": size, "payload": payload})
            pieces.append(f"{name} result:\n{json.dumps(payload, default=str)}")
        overview = "\n\n".join(pieces)
        note, usage = await structured_call(llm_client, prompts.TRIAGE,
                                            f"{window_text(state)}\n\n{overview}", TriageReport, "triage")
        print("  [triage] suspects:", [s.service for s in note.suspects] if note else "(no valid answer)")
        return {"overview": overview, "facts": facts, "triage": note.model_dump() if note else {},
                "steps": steps, "usage_log": [usage]}

    def specialist_task(state: State) -> str:
        return (f"{window_text(state)}\n\nOVERVIEW:\n{state['overview']}\n\nTRIAGE NOTE:\n"
                f"{json.dumps(state['triage'])}\n\nInvestigate and write your report.")

    async def metrics_agent(state: State) -> dict:
        out = await run_specialist("metrics_agent", llm_client, mcp, mcp_tools, METRICS_TOOLS,
                                   prompts.METRICS_ANALYST, specialist_task(state))
        return {"metrics_report": out["report"], "steps": out["steps"], "usage_log": out["usage_log"]}

    async def trace_agent(state: State) -> dict:
        out = await run_specialist("trace_agent", llm_client, mcp, mcp_tools, TRACE_TOOLS,
                                   prompts.TRACE_ANALYST, specialist_task(state))
        return {"trace_report": out["report"], "steps": out["steps"], "usage_log": out["usage_log"]}

    async def conclude(state: State) -> dict:
        text = (f"{window_text(state)}\n\nTRIAGE NOTE:\n{json.dumps(state['triage'])}\n\n"
                f"METRICS AND LOGS ANALYST REPORT:\n{state['metrics_report']}\n\n"
                f"TRACE ANALYST REPORT:\n{state['trace_report']}")
        answer, usage = await structured_call(llm_client, prompts.LEAD, text, Conclusion, "conclude")
        if answer is None:
            return {"conclusion": None, "final_text": "(the lead engineer gave no valid answer)", "usage_log": [usage]}
        return {"conclusion": answer.model_dump(), "final_text": render(answer), "usage_log": [usage]}

    return tracing.nodes({"triage": triage, "metrics_agent": metrics_agent, "trace_agent": trace_agent,
                          "conclude": conclude})


def build_graph(llm_client, mcp, mcp_tools):
    nodes = make_nodes(llm_client, mcp, mcp_tools)
    graph = StateGraph(State)
    for name, function in nodes.items():
        graph.add_node(name, function)
    graph.add_edge(START, "triage")
    graph.add_edge("triage", "metrics_agent")          # two arrows out of triage = both run at the same time
    graph.add_edge("triage", "trace_agent")
    graph.add_edge(["metrics_agent", "trace_agent"], "conclude")   # conclude waits until BOTH have finished
    graph.add_edge("conclude", END)
    return graph.compile()


def total_usage(usage_log: list) -> dict:
    total = {"model_calls": len(usage_log), "prompt_tokens": 0, "answer_tokens": 0, "thinking_tokens": 0}
    for row in usage_log:
        for key in ("prompt_tokens", "answer_tokens", "thinking_tokens"):
            total[key] += row[key]
    return total


def first_state(start: str, end: str) -> dict:
    return {"start": start, "end": end, "overview": "", "facts": {}, "triage": {}, "metrics_report": "",
            "trace_report": "", "conclusion": None, "final_text": "", "steps": [], "usage_log": []}


def package(final: dict) -> dict:
    """What a finished run hands back to the runner."""
    return {"final_text": final["final_text"], "answer": parse_answer(final["final_text"]),
            "forced_stop": False, "steps": final["steps"], "usage": total_usage(final["usage_log"]),
            "usage_by_node": final["usage_log"], "triage": final["triage"],
            "metrics_report": final["metrics_report"], "trace_report": final["trace_report"]}


async def investigate(llm_client, mcp, start: str, end: str) -> dict:
    mcp_tools = await mcp.list_tools()
    graph = build_graph(llm_client, mcp, mcp_tools)
    final = await graph.ainvoke(first_state(start, end), config={"recursion_limit": 30})
    return package(final)


if __name__ == "__main__":
    if sys.argv[1:] == ["--diagram"]:
        print(build_graph(None, None, []).get_graph().draw_mermaid())
        print("\nPaste the text above into https://mermaid.live to see the picture.")
    elif len(sys.argv) == 2:
        import runner
        asyncio.run(runner.run_scenario(sys.argv[1], investigate, "multi"))
    else:
        sys.exit("Usage: python agent/multi_agent.py <scenario id>   or   --diagram")