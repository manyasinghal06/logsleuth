"""6E: optional tracing with Langfuse. Every investigation becomes a tree you can open in a web page:

    investigation s06 (verified)
      triage            -> tool: query_metrics, tool: get_dependency_graph, gemini call
      metrics_agent     -> gemini call, tool: get_logs, gemini call, ...
      trace_agent       -> ...
      conclude          -> gemini call
      verify

If the Langfuse keys are not in .env (or the package is not installed) everything here does nothing, so the
agent behaves exactly as before. Tracing is switched on only by runner.py and report.py (init), never by
scripts like check_verifier.py.

What goes into a trace: the prompts, the tool results and the answers (all from your local sandbox). Never the
Gemini key. The answer key is added only AFTER the run finishes, as a score.
"""
import functools
import json
import os
from contextlib import contextmanager

import config  # noqa: F401  (loading it reads the .env file, so the LANGFUSE_ settings are available)

_client = None
MAX_TEXT = 8000     # longest piece of text stored per message or tool result


def init(**client_options) -> bool:
    """Switch tracing on if the keys are set. Returns True when tracing is active."""
    global _client
    if _client is not None:
        return True
    if not (os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")):
        return False
    try:
        from langfuse import Langfuse
    except ImportError:
        print("tracing: the langfuse package is not installed (pip install langfuse); continuing without tracing")
        return False
    _client = Langfuse(**client_options)
    return True


def active() -> bool:
    return _client is not None


def _clip(text, limit=MAX_TEXT) -> str:
    text = text if isinstance(text, str) else json.dumps(text, default=str)
    return text if len(text) <= limit else text[:limit] + f"... [{len(text) - limit} more characters]"


def _render_contents(system, contents) -> list:
    """The conversation sent to the model, as plain text messages."""
    messages = []
    if system:
        messages.append({"role": "system", "content": _clip(str(system))})
    for item in contents or []:
        pieces = []
        for part in getattr(item, "parts", None) or []:
            if getattr(part, "text", None):
                pieces.append(part.text)
            elif getattr(part, "function_call", None):
                call = part.function_call
                pieces.append(f"CALL {call.name}({json.dumps(dict(call.args or {}), default=str)})")
            elif getattr(part, "function_response", None):
                reply = part.function_response
                pieces.append(f"RESULT of {reply.name}: {json.dumps(reply.response, default=str)}")
        messages.append({"role": getattr(item, "role", "user"), "content": _clip("\n".join(pieces))})
    return messages


def _render_response(response) -> str:
    pieces = []
    for candidate in response.candidates or []:
        for part in getattr(candidate.content, "parts", None) or []:
            if getattr(part, "text", None):
                pieces.append(part.text)
            elif getattr(part, "function_call", None):
                call = part.function_call
                pieces.append(f"CALL {call.name}({json.dumps(dict(call.args or {}), default=str)})")
    return _clip("\n".join(pieces))


def _digest(update) -> dict:
    """A short summary of what a graph step returned (the full state is too large to store per step)."""
    out = {}
    for key, value in (update or {}).items():
        if isinstance(value, str):
            out[key] = _clip(value, 400)
        elif isinstance(value, list):
            out[key] = f"{len(value)} item(s)"
        elif isinstance(value, dict):
            out[key] = _clip(value, 400) if key in ("conclusion", "triage") else f"keys: {', '.join(value)}"
        else:
            out[key] = value
    return out


# ------------------------------------------------------------------ one investigation = one trace

@contextmanager
def run(name: str, input=None, tags=None, metadata=None):
    """Wrap one whole investigation. Everything started inside it becomes part of the same trace."""
    if _client is None:
        yield None
        return
    from langfuse import propagate_attributes
    with _client.start_as_current_observation(name=name, as_type="span", input=input) as root:
        with propagate_attributes(trace_name=name, tags=tags or [],
                                  metadata={k: str(v)[:190] for k, v in (metadata or {}).items()}):
            yield root


def score(name: str, value: float, comment: str = "") -> None:
    """Attach a score (for example 1 = right, 0 = wrong) to the trace that is currently open."""
    if _client is None:
        return
    try:
        _client.score_current_trace(name=name, value=float(value), data_type="BOOLEAN", comment=comment or None)
    except Exception as error:                      # a scoring problem must never break an investigation
        print(f"tracing: could not record score {name}: {error}")


def trace_url():
    if _client is None:
        return None
    try:
        return _client.get_trace_url(trace_id=_client.get_current_trace_id())
    except Exception:
        return None


def flush() -> None:
    if _client is not None:
        try:
            _client.flush()
        except Exception as error:
            print(f"tracing: could not send everything to Langfuse: {error}")


# ------------------------------------------------------------------ steps of the graph

def node(name: str, function):
    """Wrap a LangGraph step so it appears as its own span in the trace."""
    @functools.wraps(function)
    async def wrapper(state, *args, **kwargs):
        if _client is None:
            return await function(state, *args, **kwargs)
        with _client.start_as_current_observation(name=name, as_type="agent") as span:
            try:
                result = await function(state, *args, **kwargs)
            except Exception as error:
                span.update(level="ERROR", status_message=str(error)[:300])
                raise
            span.update(output=_digest(result))
            return result
    return wrapper


def nodes(functions: dict) -> dict:
    return {name: node(name, function) for name, function in functions.items()}


# ------------------------------------------------------------------ model calls and tool calls

class _Models:
    def __init__(self, inner):
        self._inner = inner

    def generate_content(self, *, model, contents, config, **kwargs):
        if _client is None:
            return self._inner.generate_content(model=model, contents=contents, config=config, **kwargs)
        note = {"tools_offered": str(sum(len(t.function_declarations or []) for t in (config.tools or []))),
                "structured_output": getattr(config.response_schema, "__name__", "no")}
        with _client.start_as_current_observation(
                name="gemini call", as_type="generation", model=model, metadata=note,
                input=_render_contents(config.system_instruction, contents)) as generation:
            try:
                response = self._inner.generate_content(model=model, contents=contents, config=config, **kwargs)
            except Exception as error:
                generation.update(level="ERROR", status_message=str(error)[:300])
                raise
            usage = response.usage_metadata
            generation.update(output=_render_response(response), usage_details={
                "input": usage.prompt_token_count or 0, "output": usage.candidates_token_count or 0,
                "thinking": usage.thoughts_token_count or 0})
            return response


class _TracedGenai:
    """Looks like the Gemini client, but records every model call."""
    def __init__(self, inner):
        self._inner = inner
        self.models = _Models(inner.models)

    def __getattr__(self, item):
        return getattr(self._inner, item)


class _TracedMcp:
    """Looks like the MCP client, but records every tool call."""
    def __init__(self, inner):
        self._inner = inner

    async def call_tool(self, name, arguments=None, *args, **kwargs):
        if _client is None:
            return await self._inner.call_tool(name, arguments, *args, **kwargs)
        with _client.start_as_current_observation(name=f"tool: {name}", as_type="tool", input=arguments) as span:
            try:
                result = await self._inner.call_tool(name, arguments, *args, **kwargs)
            except Exception as error:
                span.update(level="ERROR", status_message=str(error)[:300])
                raise
            span.update(output=_clip(getattr(result, "data", None)))
            return result

    def __getattr__(self, item):
        return getattr(self._inner, item)


def wrap_genai(client):
    return _TracedGenai(client) if _client is not None else client


def wrap_mcp(client):
    return _TracedMcp(client) if _client is not None else client