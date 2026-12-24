"""Shared by the agent versions: run one scenario, print the answer next to the key, save the record."""
import json
from datetime import datetime, timezone

from fastmcp import Client

import config
import llm
import tracing
from loop import load_scenario


async def run_scenario(scenario_id: str, investigate, tag: str) -> dict:
    scenario = load_scenario(scenario_id)
    start, end = scenario["started_at"], scenario["ended_at"]
    print(f"Investigating {scenario_id} ({tag}): window {start} to {end}  (model {config.MODEL})")
    print("tracing:", "on (Langfuse)" if tracing.init() else "off (no Langfuse keys in .env)", "\n")
    llm_client = tracing.wrap_genai(llm.make_client())
    async with Client(config.SERVER) as raw_mcp:
        mcp = tracing.wrap_mcp(raw_mcp)
        with tracing.run(f"investigation {scenario_id} ({tag})", input={"window": [start, end]},
                         tags=["logsleuth", tag, scenario_id],
                         metadata={"scenario": scenario_id, "agent": tag, "model": config.MODEL}) as root:
            result = await investigate(llm_client, mcp, start, end)
            a = result["answer"]
            service_ok = a["service"] == scenario["root_cause_service"]
            type_ok = a["fault_type"] == scenario["fault_type"]
            if root is not None:                       # the answer key is added AFTER the run, as scores
                root.update(output=result["final_text"])
                key = f"key: {scenario['fault_type']} on {scenario['root_cause_service']}"
                tracing.score("service_correct", service_ok, key)
                tracing.score("fault_type_correct", type_ok, key)
                tracing.score("both_correct", service_ok and type_ok, key)
                result["trace_url"] = tracing.trace_url()
    tracing.flush()

    print("\n" + "=" * 70 + "\nFINAL ANSWER\n" + result["final_text"])
    for line in result.get("notes", []):            # extra remarks from the agent version (6D: the verifier)
        print(line)
    u = result["usage"]
    print(f"\nmodel calls {u['model_calls']}, tokens: prompt {u['prompt_tokens']}, answer {u['answer_tokens']}, "
          f"thinking {u['thinking_tokens']}   tool calls {len(result['steps'])}")
    print(f"\nANSWER KEY (the model never saw this): {scenario['fault_type']} on {scenario['root_cause_service']}")
    print(f"service {'RIGHT' if service_ok else 'WRONG'}, fault type {'RIGHT' if type_ok else 'WRONG'} "
          "(one run is a sample, not a score)")
    if result.get("trace_url"):
        print("trace:", result["trace_url"])

    config.RUNS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = config.RUNS_DIR / f"{scenario_id}-{tag}-{stamp}.json"
    path.write_text(json.dumps({"scenario_id": scenario_id, "model": config.MODEL, "window": [start, end],
                                **result, "key": {"service": scenario["root_cause_service"],
                                                  "fault_type": scenario["fault_type"]}}, indent=1, default=str))
    print(f"saved: {path.relative_to(config.ROOT)}")
    return result