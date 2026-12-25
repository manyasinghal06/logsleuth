"""7A: the LogSleuth backend. A small web server that the dashboard (7C) will talk to.

Run it from the project root:
    python -m uvicorn backend.main:app --reload --reload-dir backend --port 8000

What it offers now:
    GET /api/health        is the server alive?
    GET /api/scenarios     the incidents you can investigate: id and time window only. The answer key is NOT included.
    GET /api/demo-stream   a toy live stream that sends one message a second, to prove that live streaming works
    GET /demo              a tiny test page that listens to that stream in your browser
    GET /docs              FastAPI's automatic page for trying the endpoints
In 7B this file grows the real investigation stream (the same mechanism as the toy one).
"""
import asyncio
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse

ROOT = Path(__file__).resolve().parents[1]
GROUND_TRUTH = ROOT / "evals" / "ground_truth.jsonl"

app = FastAPI(title="LogSleuth backend")

# The dashboard will run at http://localhost:3000 and this server at http://localhost:8000. A browser refuses to let a
# page call a different address unless that server says it is allowed. This is called CORS.
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
                   allow_methods=["GET"], allow_headers=["*"])


def sse(event: str, data: dict) -> str:
    """One Server-Sent Event as it travels over the wire: an event name, a data line, and an empty line to finish it."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def stream(generator) -> StreamingResponse:
    """Wrap a generator of sse(...) strings into a response that the browser's EventSource understands."""
    return StreamingResponse(generator, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/scenarios")
def scenarios() -> list:
    if not GROUND_TRUTH.exists():
        raise HTTPException(status_code=500, detail="evals/ground_truth.jsonl was not found")
    rows = []
    for line in open(GROUND_TRUTH):
        if line.strip():
            record = json.loads(line)
            rows.append({"id": record["scenario_id"], "start": record["started_at"], "end": record["ended_at"]})
    return sorted(rows, key=lambda row: row["id"])


@app.get("/api/demo-stream")
async def demo_stream(count: int = Query(5, ge=1, le=30)):
    async def events():
        yield sse("hello", {"message": "stream opened"})
        for number in range(1, count + 1):
            await asyncio.sleep(1)
            yield sse("tick", {"n": number, "of": count})
        yield sse("done", {"message": "stream finished"})
    return stream(events())


DEMO_PAGE = """<!doctype html>
<html><body style="font-family: sans-serif; max-width: 40rem; margin: 2rem auto">
<h2>LogSleuth live stream test</h2>
<p>Each line below arrives from the server on its own, without reloading the page.</p>
<button id="start">Start stream</button>
<pre id="log"></pre>
<script>
  const log = document.getElementById("log");
  const write = (text) => { log.textContent += text + "\\n"; };
  document.getElementById("start").onclick = () => {
    log.textContent = "";
    const source = new EventSource("/api/demo-stream?count=5");
    source.addEventListener("hello", (e) => write("hello: " + e.data));
    source.addEventListener("tick", (e) => write("tick:  " + e.data));
    source.addEventListener("done", (e) => {
      write("done:  " + e.data);
      source.close();   // without this the browser reconnects by itself and the stream starts over
    });
    source.onerror = () => write("(connection problem)");
  };
</script></body></html>"""


@app.get("/demo", response_class=HTMLResponse)
def demo_page() -> str:
    return DEMO_PAGE