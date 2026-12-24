"""A specialist is a small tool-using investigator with its own instructions and its own tool menu.

It is the 6A loop again, but limited: only the tools it is allowed, and a hard cap of a few model calls.
The last call is always made without tools, so a specialist can never run on and always ends with a report.
"""
import asyncio

from google.genai import types

import llm
from loop import FORCE_ANSWER, gemini_tools, run_tool, tidy_args


def usage_record(node: str, response) -> dict:
    meta = response.usage_metadata
    return {"node": node, "prompt_tokens": meta.prompt_token_count or 0,
            "answer_tokens": meta.candidates_token_count or 0, "thinking_tokens": meta.thoughts_token_count or 0}


async def run_specialist(name: str, llm_client, mcp, mcp_tools, allowed: set, system_prompt: str,
                         task: str, max_calls: int = 3) -> dict:
    tools = gemini_tools([t for t in mcp_tools if t.name in allowed])
    with_tools = types.GenerateContentConfig(
        system_instruction=system_prompt, tools=tools,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
    without_tools = types.GenerateContentConfig(
        system_instruction=system_prompt, tools=tools,
        tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(
            mode=types.FunctionCallingConfigMode.NONE)),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))

    contents = [types.Content(role="user", parts=[types.Part(text=task)])]
    steps, usage_log, report = [], [], ""
    for call_number in range(1, max_calls + 1):
        last_chance = call_number == max_calls
        send = contents
        if last_chance and call_number > 1:        # tell it to stop and report, next to the last tool results
            last = contents[-1]
            send = contents[:-1] + [types.Content(
                role="user", parts=list(last.parts) + [types.Part(text=FORCE_ANSWER)])]
        response = await asyncio.to_thread(llm.generate, llm_client, send,
                                           without_tools if last_chance else with_tools)
        usage_log.append(usage_record(name, response))
        if not response.candidates:
            break
        calls = list(response.function_calls or [])
        if not calls or last_chance:
            report = response.text or ""
            break
        contents.append(response.candidates[0].content)
        parts = []
        for call in calls:
            args = tidy_args(dict(call.args or {}))
            if call.name not in allowed:
                payload, size = {"error": f"The tool {call.name} is not available to you."}, 0
            else:
                payload, size = await run_tool(mcp, call.name, args)
            print(f"  [{name}] {call.name}({', '.join(f'{k}={v}' for k, v in args.items())})  -> {size} chars"
                  + ("  ERROR: " + payload["error"][:100] if "error" in payload else ""))
            steps.append({"agent": name, "tool": call.name, "args": args, "chars": size, "payload": payload})
            parts.append(types.Part.from_function_response(name=call.name, response=payload))
        contents.append(types.Content(role="user", parts=parts))
    return {"report": report, "steps": steps, "usage_log": usage_log}