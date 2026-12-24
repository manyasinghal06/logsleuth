"""6A: the plain investigation loop. The model asks for tools, we run them, we send the results back.

    python agent/loop.py s15

The model only receives the incident's time window. The answer key is printed at the end for YOU.
"""
import asyncio
import json
import re
import sys
from datetime import datetime, timezone

from fastmcp import Client
from fastmcp.exceptions import ToolError
from google.genai import types

import config
import llm

SYSTEM_PROMPT = """You are an on-call engineer investigating an incident in a small online shop made of four \
services: api-gateway (the entry point), order-service, payment-service and inventory-service.
Exactly one service has a fault. Find which service is the ROOT CAUSE and what kind of fault it is.

The fault is exactly one of:
- latency: a service answers slowly
- errors: a service returns server errors (5xx)
- memory_leak: a service's memory keeps growing
- pool_exhaustion: a service runs out of database connections

You have read-only tools for metrics, traces, logs and the call graph. Use them to gather evidence instead of \
guessing, and call a tool only when you need its result. A failing service makes the services that call it look \
unhealthy too, so always check whether a symptom starts in a service or was passed along from one it calls. \
Stop investigating as soon as the evidence is clear.

Finish with exactly this format and nothing after it:
ROOT_CAUSE_SERVICE: <api-gateway|order-service|payment-service|inventory-service>
FAULT_TYPE: <latency|errors|memory_leak|pool_exhaustion>
CONFIDENCE: <low|medium|high>
EVIDENCE:
- <a fact with a number from a tool>
- <a fact with a number from a tool>"""

FORCE_ANSWER = ("You must stop investigating now. Give your final answer in the required format, "
                "using only the evidence you have already seen.")
DROP_KEYS = {"title", "default", "additionalProperties", "$schema"}


def load_scenario(scenario_id: str) -> dict:
    found = None
    for line in open(config.ROOT / "evals" / "ground_truth.jsonl"):
        record = json.loads(line)
        if record["scenario_id"] == scenario_id:
            found = record
    if found is None:
        sys.exit(f"No scenario called {scenario_id} in evals/ground_truth.jsonl")
    return found


def clean_schema(node):
    """Make an MCP tool's argument schema simple enough for Gemini: no titles or defaults, and
    'string or null' becomes 'string' (an optional argument is simply left out)."""
    if isinstance(node, list):
        return [clean_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    node = dict(node)
    options = node.get("anyOf")
    if options:
        real = [o for o in options if o.get("type") != "null"]
        if len(real) == 1:
            node.pop("anyOf")
            node.update(real[0])
    cleaned = {}
    for key, value in node.items():
        if key in DROP_KEYS:
            continue
        if key == "properties":
            cleaned[key] = {name: clean_schema(sub) for name, sub in value.items()}
        else:
            cleaned[key] = clean_schema(value)
    return cleaned


def gemini_tools(mcp_tools) -> list:
    """Turn the MCP server's tool list into the tool menu Gemini understands."""
    declarations = []
    for tool in mcp_tools:
        schema = getattr(tool, "input_schema", None) or tool.inputSchema
        declarations.append(types.FunctionDeclaration(
            name=tool.name, description=tool.description, parameters_json_schema=clean_schema(schema)))
    return [types.Tool(function_declarations=declarations)]


def tidy_args(args: dict) -> dict:
    """Gemini sends whole numbers as 10.0. Turn them back into 10."""
    return {k: int(v) if isinstance(v, float) and v.is_integer() else v for k, v in args.items()}


async def run_tool(mcp, name: str, args: dict):
    """Run one tool through the MCP server. Returns (what to tell the model, characters returned)."""
    try:
        data = (await mcp.call_tool(name, args)).data
    except ToolError as error:
        return {"error": str(error)[:500]}, 0
    text = json.dumps(data, default=str)
    if len(text) > config.MAX_TOOL_RESULT_CHARS:
        return {"result_cut_short": text[:config.MAX_TOOL_RESULT_CHARS]}, len(text)
    return {"result": data}, len(text)


def parse_answer(text: str) -> dict:
    def grab(label):
        match = re.search(rf"{label}:\s*([\w-]+)", text or "")
        return match.group(1) if match else None
    return {"service": grab("ROOT_CAUSE_SERVICE"), "fault_type": grab("FAULT_TYPE"),
            "confidence": grab("CONFIDENCE")}


async def investigate(llm_client, mcp, start: str, end: str) -> dict:
    tools = gemini_tools(await mcp.list_tools())
    task = (f"An incident happened between {start} and {end} (UTC). Investigate it with the tools and "
            "give your answer in the required format.")
    contents = [types.Content(role="user", parts=[types.Part(text=task)])]
    chat_config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT, tools=tools,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
    totals = {"model_calls": 0, "prompt_tokens": 0, "answer_tokens": 0, "thinking_tokens": 0}
    steps, final_text, forced = [], None, False

    def add_usage(response):
        usage = response.usage_metadata
        totals["model_calls"] += 1
        totals["prompt_tokens"] += usage.prompt_token_count or 0
        totals["answer_tokens"] += usage.candidates_token_count or 0
        totals["thinking_tokens"] += usage.thoughts_token_count or 0

    def spent():
        return totals["prompt_tokens"] + totals["answer_tokens"] + totals["thinking_tokens"]

    for step in range(1, config.MAX_STEPS + 1):
        if spent() >= config.MAX_TOTAL_TOKENS:
            break
        response = llm.generate(llm_client, contents, chat_config)
        add_usage(response)
        if not response.candidates:
            final_text = ""
            break
        calls = response.function_calls or []
        if not calls:
            final_text = response.text or ""
            break
        contents.append(response.candidates[0].content)   # keep the model's own turn exactly as it sent it
        result_parts = []
        for call in calls:
            args = tidy_args(dict(call.args or {}))
            payload, size = await run_tool(mcp, call.name, args)
            print(f"  step {step}: {call.name}({', '.join(f'{k}={v}' for k, v in args.items())})  "
                  f"-> {size} chars" + ("  ERROR: " + payload["error"][:100] if "error" in payload else ""))
            steps.append({"step": step, "tool": call.name, "args": args, "chars": size, "payload": payload})
            result_parts.append(types.Part.from_function_response(name=call.name, response=payload))
        contents.append(types.Content(role="user", parts=result_parts))

    if final_text is None:   # ran out of steps or tokens: make it answer without tools
        forced = True
        print("  (limit reached: asking for the final answer now)")
        contents[-1].parts.append(types.Part(text=FORCE_ANSWER))
        no_tools = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT, tools=tools,
            tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(
                mode=types.FunctionCallingConfigMode.NONE)),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
        response = llm.generate(llm_client, contents, no_tools)
        add_usage(response)
        final_text = response.text or ""
    return {"final_text": final_text, "answer": parse_answer(final_text), "forced_stop": forced,
            "steps": steps, "usage": totals}


async def main(scenario_id: str) -> None:
    scenario = load_scenario(scenario_id)
    start, end = scenario["started_at"], scenario["ended_at"]
    print(f"Investigating {scenario_id}: window {start} to {end}  (model {config.MODEL})\n")
    llm_client = llm.make_client()
    async with Client(config.SERVER) as mcp:
        result = await investigate(llm_client, mcp, start, end)

    print("\n" + "=" * 70 + "\nFINAL ANSWER\n" + result["final_text"])
    u = result["usage"]
    print(f"\nmodel calls {u['model_calls']}, tokens: prompt {u['prompt_tokens']}, answer {u['answer_tokens']}, "
          f"thinking {u['thinking_tokens']}   tool calls {len(result['steps'])}"
          + ("   (stopped by a limit)" if result["forced_stop"] else ""))
    a = result["answer"]
    right_service = a["service"] == scenario["root_cause_service"]
    right_type = a["fault_type"] == scenario["fault_type"]
    print(f"\nANSWER KEY (the model never saw this): {scenario['fault_type']} on {scenario['root_cause_service']}")
    print(f"service {'RIGHT' if right_service else 'WRONG'}, fault type {'RIGHT' if right_type else 'WRONG'} "
          "(one run is a sample, not a score)")

    config.RUNS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = config.RUNS_DIR / f"{scenario_id}-{stamp}.json"
    path.write_text(json.dumps({"scenario_id": scenario_id, "model": config.MODEL, "window": [start, end],
                                **result, "key": {"service": scenario["root_cause_service"],
                                                  "fault_type": scenario["fault_type"]}}, indent=1, default=str))
    print(f"saved: {path.relative_to(config.ROOT)}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python agent/loop.py <scenario id, e.g. s15>")
    asyncio.run(main(sys.argv[1]))