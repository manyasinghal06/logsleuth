"""6B: the same investigation as 6A, rebuilt as a LangGraph graph.

    python agent/graph_agent.py s15
    python agent/graph_agent.py --diagram      (prints the graph's shape as text for a diagram viewer)

Same model, same tools, same answer format. What changes is the structure: named steps (nodes),
connections between them (edges) and a shared notebook (state), instead of one big while-loop.
"""
import asyncio
import json
import operator
import sys
from datetime import datetime, timezone
from typing import Annotated, TypedDict

from fastmcp import Client
from google.genai import types
from langgraph.graph import END, START, StateGraph

import config
import llm
from loop import (FORCE_ANSWER, SYSTEM_PROMPT, gemini_tools, load_scenario, parse_answer, run_tool,
                  tidy_args)


class State(TypedDict):
    """The shared notebook every step reads from and writes to."""
    start: str
    end: str
    contents: Annotated[list, operator.add]   # the conversation; each step ADDS to it
    steps: Annotated[list, operator.add]      # a record of every tool call
    pending: list                              # tool requests from the model that are waiting to be run
    usage: dict                                # calls and tokens used so far
    final_text: str | None                     # set when we have the final answer
    forced: bool                               # True if a limit stopped the investigation


def spent(usage: dict) -> int:
    return usage["prompt_tokens"] + usage["answer_tokens"] + usage["thinking_tokens"]


def add_usage(usage: dict, response) -> dict:
    meta = response.usage_metadata
    return {"model_calls": usage["model_calls"] + 1,
            "prompt_tokens": usage["prompt_tokens"] + (meta.prompt_token_count or 0),
            "answer_tokens": usage["answer_tokens"] + (meta.candidates_token_count or 0),
            "thinking_tokens": usage["thinking_tokens"] + (meta.thoughts_token_count or 0)}


def build_graph(llm_client, mcp, tools):
    """Create the graph. The three steps are small functions; the edges below connect them."""
    base_config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT, tools=tools,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
    no_tools_config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT, tools=tools,
        tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(
            mode=types.FunctionCallingConfigMode.NONE)),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))

    # ---- node 1: ask the model what to do next -------------------------------------------------
    def call_model(state: State) -> dict:
        response = llm.generate(llm_client, state["contents"], base_config)
        usage = add_usage(state["usage"], response)
        if not response.candidates:
            return {"usage": usage, "pending": [], "final_text": ""}
        calls = list(response.function_calls or [])
        if not calls:                                   # no tool requested: this is the final answer
            return {"usage": usage, "pending": [], "final_text": response.text or ""}
        return {"usage": usage, "pending": calls,       # the model asked for tools: remember what it said
                "contents": [response.candidates[0].content]}

    # ---- node 2: run the tools the model asked for -----------------------------------------------
    async def run_tools(state: State) -> dict:
        parts, records = [], []
        for call in state["pending"]:
            args = tidy_args(dict(call.args or {}))
            payload, size = await run_tool(mcp, call.name, args)
            print(f"  [run_tools] {call.name}({', '.join(f'{k}={v}' for k, v in args.items())})  -> {size} chars"
                  + ("  ERROR: " + payload["error"][:100] if "error" in payload else ""))
            records.append({"step": state["usage"]["model_calls"], "tool": call.name, "args": args,
                            "chars": size, "payload": payload})
            parts.append(types.Part.from_function_response(name=call.name, response=payload))
        return {"contents": [types.Content(role="user", parts=parts)], "steps": records, "pending": []}

    # ---- node 3: a limit was hit, so make the model answer without tools ---------------------------
    def force_answer(state: State) -> dict:
        print("  [force_answer] limit reached: asking for the final answer now")
        last = state["contents"][-1]                    # the tool results; add the instruction next to them
        merged = types.Content(role="user", parts=list(last.parts) + [types.Part(text=FORCE_ANSWER)])
        response = llm.generate(llm_client, state["contents"][:-1] + [merged], no_tools_config)
        return {"usage": add_usage(state["usage"], response), "final_text": response.text or "", "forced": True}

    # ---- edges: who runs after whom --------------------------------------------------------------
    def after_model(state: State) -> str:
        return "run_tools" if state["pending"] else "finish"

    def after_tools(state: State) -> str:
        limit_hit = state["usage"]["model_calls"] >= config.MAX_STEPS or spent(state["usage"]) >= config.MAX_TOTAL_TOKENS
        return "force_answer" if limit_hit else "call_model"

    graph = StateGraph(State)
    graph.add_node("call_model", call_model)
    graph.add_node("run_tools", run_tools)
    graph.add_node("force_answer", force_answer)
    graph.add_edge(START, "call_model")
    graph.add_conditional_edges("call_model", after_model, {"run_tools": "run_tools", "finish": END})
    graph.add_conditional_edges("run_tools", after_tools, {"call_model": "call_model",
                                                           "force_answer": "force_answer"})
    graph.add_edge("force_answer", END)
    return graph.compile()


async def investigate(llm_client, mcp, start: str, end: str) -> dict:
    tools = gemini_tools(await mcp.list_tools())
    task = (f"An incident happened between {start} and {end} (UTC). Investigate it with the tools and "
            "give your answer in the required format.")
    first_state: State = {
        "start": start, "end": end,
        "contents": [types.Content(role="user", parts=[types.Part(text=task)])],
        "steps": [], "pending": [], "final_text": None, "forced": False,
        "usage": {"model_calls": 0, "prompt_tokens": 0, "answer_tokens": 0, "thinking_tokens": 0},
    }
    graph = build_graph(llm_client, mcp, tools)
    final = await graph.ainvoke(first_state, config={"recursion_limit": 60})
    return {"final_text": final["final_text"], "answer": parse_answer(final["final_text"]),
            "forced_stop": final["forced"], "steps": final["steps"], "usage": final["usage"]}


async def main(scenario_id: str) -> None:
    scenario = load_scenario(scenario_id)
    start, end = scenario["started_at"], scenario["ended_at"]
    print(f"Investigating {scenario_id} with the graph: window {start} to {end}  (model {config.MODEL})\n")
    llm_client = llm.make_client()
    async with Client(config.SERVER) as mcp:
        result = await investigate(llm_client, mcp, start, end)

    print("\n" + "=" * 70 + "\nFINAL ANSWER\n" + result["final_text"])
    u = result["usage"]
    print(f"\nmodel calls {u['model_calls']}, tokens: prompt {u['prompt_tokens']}, answer {u['answer_tokens']}, "
          f"thinking {u['thinking_tokens']}   tool calls {len(result['steps'])}"
          + ("   (stopped by a limit)" if result["forced_stop"] else ""))
    a = result["answer"]
    print(f"\nANSWER KEY (the model never saw this): {scenario['fault_type']} on {scenario['root_cause_service']}")
    print(f"service {'RIGHT' if a['service'] == scenario['root_cause_service'] else 'WRONG'}, "
          f"fault type {'RIGHT' if a['fault_type'] == scenario['fault_type'] else 'WRONG'} "
          "(one run is a sample, not a score)")

    config.RUNS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = config.RUNS_DIR / f"{scenario_id}-graph-{stamp}.json"
    path.write_text(json.dumps({"scenario_id": scenario_id, "model": config.MODEL, "window": [start, end],
                                **result, "key": {"service": scenario["root_cause_service"],
                                                  "fault_type": scenario["fault_type"]}}, indent=1, default=str))
    print(f"saved: {path.relative_to(config.ROOT)}")


def print_diagram() -> None:
    graph = build_graph(None, None, [])
    print(graph.get_graph().draw_mermaid())
    print("\nPaste the text above into https://mermaid.live to see the picture.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--diagram"]:
        print_diagram()
    elif len(sys.argv) == 2:
        asyncio.run(main(sys.argv[1]))
    else:
        sys.exit("Usage: python agent/graph_agent.py <scenario id>   or   --diagram")