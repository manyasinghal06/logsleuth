"""6D: the 6C team plus a verifier. The lead's answer is treated as a hypothesis and checked against the numbers.

    python agent/verified_agent.py s06
    python agent/verified_agent.py --diagram

          START -> triage -+-> metrics_agent -+-> conclude -> verify -+-> END
                           +-> trace_agent ---+          ^            |
                                                         |            | objections and no retry used yet
                                                         +- reconsider +
"""
import asyncio
import json
import operator
import sys
from typing import Annotated

from langgraph.graph import END, START, StateGraph

import multi_agent
import prompts
import tracing
import verifier
from multi_agent import State, make_nodes, render, structured_call
from schemas import Conclusion

MAX_REVISIONS = 1   # the lead may reconsider once; a second round would cost another model call each time

RECONSIDER = prompts.SHOP + """

You are the lead engineer. You gave an earlier answer, and automatic checks against the measurements found \
problems with it. You receive the triage note, the two analyst reports, your earlier answer and the objections.

Re-examine the evidence. If an objection shows that your answer contradicts the measurements, change the answer. \
If you still believe your answer is right, keep it and explain in the evidence why the objection does not apply. \
Answer in the required JSON format."""


class VState(State):
    revisions: int                                   # how many times the lead has reconsidered
    objections: list                                 # the verifier's objections to the current answer
    attempts: Annotated[list, operator.add]          # every answer with the objections it got


def build_graph(llm_client, mcp, mcp_tools):
    nodes = make_nodes(llm_client, mcp, mcp_tools)

    async def verify(state: VState) -> dict:
        claim = state["conclusion"]
        if claim is None:
            return {"objections": [], "attempts": [{"answer": None, "objections": []}]}
        facts = state.get("facts") or {}
        found = verifier.verify(claim, facts.get("metrics"), facts.get("graph"))
        label = f"{claim['root_cause_service']} / {claim['fault_type']}"
        if found:
            print(f"  [verify] {label}: {len(found)} objection(s): {', '.join(o['rule'] for o in found)}")
        else:
            print(f"  [verify] {label}: no contradiction with the measurements")
        return {"objections": found, "attempts": [{"answer": claim, "objections": found}]}

    async def reconsider(state: VState) -> dict:
        window = f"An incident happened between {state['start']} and {state['end']} (UTC)."
        objections = "\n".join(f"- {o['text']}" for o in state["objections"])
        text = (f"{window}\n\nTRIAGE NOTE:\n{json.dumps(state['triage'])}\n\n"
                f"METRICS AND LOGS ANALYST REPORT:\n{state['metrics_report']}\n\n"
                f"TRACE ANALYST REPORT:\n{state['trace_report']}\n\n"
                f"YOUR EARLIER ANSWER:\n{state['final_text']}\n\n"
                f"AUTOMATIC CHECKS FOUND THESE PROBLEMS:\n{objections}")
        answer, usage = await structured_call(llm_client, RECONSIDER, text, Conclusion, "reconsider")
        update = {"revisions": state["revisions"] + 1, "usage_log": [usage]}
        if answer is None:                           # no valid reply: keep the earlier answer
            print("  [reconsider] no valid answer; keeping the earlier one")
            return update
        print(f"  [reconsider] new answer: {answer.root_cause_service} / {answer.fault_type}")
        return {**update, "conclusion": answer.model_dump(), "final_text": render(answer)}

    def after_verify(state: VState) -> str:
        if state["objections"] and state["revisions"] < MAX_REVISIONS:
            return "reconsider"
        return END

    graph = StateGraph(VState)
    for name, function in nodes.items():
        graph.add_node(name, function)
    graph.add_node("verify", tracing.node("verify", verify))
    graph.add_node("reconsider", tracing.node("reconsider", reconsider))
    graph.add_edge(START, "triage")
    graph.add_edge("triage", "metrics_agent")
    graph.add_edge("triage", "trace_agent")
    graph.add_edge(["metrics_agent", "trace_agent"], "conclude")
    graph.add_edge("conclude", "verify")
    graph.add_conditional_edges("verify", after_verify, {"reconsider": "reconsider", END: END})   # the loop
    graph.add_edge("reconsider", "verify")
    return graph.compile()


def describe(attempts: list) -> list:
    """Plain lines for the printout: what the verifier said about each answer."""
    lines = []
    first = attempts[0] if attempts else None
    if first is None or first["answer"] is None:
        return ["VERIFIER: there was no valid answer to check."]
    name = lambda a: f"{a['answer']['root_cause_service']} / {a['answer']['fault_type']}"
    if not first["objections"]:
        return [f"VERIFIER: the first answer ({name(first)}) does not contradict the measurements."]
    lines.append(f"VERIFIER: the first answer ({name(first)}) was challenged:")
    lines += [f"   - [{o['rule']}] {o['text']}" for o in first["objections"]]
    if len(attempts) > 1:
        second = attempts[1]
        lines.append(f"The lead reconsidered and answered {name(second)}.")
        if second["objections"]:
            lines.append("The new answer was still challenged by: "
                         + ", ".join(o["rule"] for o in second["objections"]) + " (reported, not hidden).")
        else:
            lines.append("The new answer does not contradict the measurements.")
    return lines


async def investigate(llm_client, mcp, start: str, end: str) -> dict:
    mcp_tools = await mcp.list_tools()
    graph = build_graph(llm_client, mcp, mcp_tools)
    first = {**multi_agent.first_state(start, end), "revisions": 0, "objections": [], "attempts": []}
    final = await graph.ainvoke(first, config={"recursion_limit": 40})
    result = multi_agent.package(final)
    attempts = final["attempts"]
    result["verification"] = {"attempts": attempts, "revised": len(attempts) > 1,
                              "unresolved": final["objections"]}
    result["notes"] = describe(attempts)
    return result


if __name__ == "__main__":
    if sys.argv[1:] == ["--diagram"]:
        print(build_graph(None, None, []).get_graph().draw_mermaid())
        print("\nPaste the text above into https://mermaid.live to see the picture.")
    elif len(sys.argv) == 2:
        import runner
        asyncio.run(runner.run_scenario(sys.argv[1], investigate, "verified"))
    else:
        sys.exit("Usage: python agent/verified_agent.py <scenario id>   or   --diagram")