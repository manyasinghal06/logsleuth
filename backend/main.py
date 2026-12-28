"""7A: the LogSleuth backend. A small web server that the dashboard (7C) will talk to.

Run it from the project root:
    python -m uvicorn backend.main:app --reload --reload-dir backend --port 8100

What it offers now:
    GET /api/health        is the server alive?
    GET /api/scenarios     the incidents you can investigate: id, plain-words name and time window. The real cause is
                           only included with ?spoilers=true
    GET /api/replays       which saved investigations can be replayed (scenario id -> agent versions)
    GET /api/benchmark     accuracy of every system on the 50 scenarios (numbers for the benchmark charts)
    GET /api/live/failures   the failures you can break the shop with (names, story, service, fault type)
    GET /api/live/status     is the shop up, can a live run start, how many free runs are left
    GET /api/live/stream?failure=payment-slow&version=verified
                           BREAKS the shop for real, then streams the investigation live (see backend/live.py)
    POST /api/live/restore   clears every fault and restarts a service that leaked memory
    GET /api/investigate/{scenario_id}/stream?mode=replay&version=verified&speed=1
                           plays back a saved investigation as live events (the contract is in backend/events.py)
    GET /api/demo-stream   a toy live stream that sends one message a second, to prove that live streaming works
    GET /demo              a tiny test page that listens to that stream in your browser
    GET /replay            a test page that plays a saved investigation and prints every event it receives
    GET /docs              FastAPI's automatic page for trying the endpoints
"""
import asyncio
import os
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Path as PathParam, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse

from . import benchmark, failures, live, replay
from .labels import describe
from .events import make

ROOT = Path(__file__).resolve().parents[1]
# Which web pages may talk to this server. On a public server add your dashboard's address (no trailing slash) in the
# CORS_ORIGINS setting, for example https://logsleuth.vercel.app (several addresses: separate them with commas).
ALLOWED_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"] + [
    origin.strip().rstrip("/") for origin in os.environ.get("CORS_ORIGINS", "").split(",") if origin.strip()]
# Demo mode (LOGSLEUTH_DEMO=1) is for the public server: saved runs and benchmark only. Break the shop is switched off,
# because there is no shop there, and nobody on the internet may spend the Gemini key.
DEMO = os.environ.get("LOGSLEUTH_DEMO") == "1"
GROUND_TRUTH = ROOT / "evals" / "ground_truth.jsonl"

app = FastAPI(title="LogSleuth backend")

# The dashboard will run at http://localhost:3000 and this server at http://localhost:8100. A browser refuses to let a
# page call a different address unless that server says it is allowed. This is called CORS.
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS,
                   allow_methods=["GET", "POST"], allow_headers=["*"])


def sse(event: str, data: dict) -> str:
    """One Server-Sent Event as it travels over the wire: an event name, a data line, and an empty line to finish it."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def stream(generator) -> StreamingResponse:
    """Wrap a generator of sse(...) strings into a response that the browser's EventSource understands."""
    return StreamingResponse(generator, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "demo": DEMO}


@app.get("/api/scenarios")
def scenarios(spoilers: bool = False) -> list:
    """Every incident with a plain-words name. The real cause is added only when spoilers=true."""
    if not GROUND_TRUTH.exists():
        raise HTTPException(status_code=500, detail="evals/ground_truth.jsonl was not found")
    rows = []
    for line in open(GROUND_TRUTH):
        if line.strip():
            record = json.loads(line)
            row = {"id": record["scenario_id"], "start": record["started_at"], "end": record["ended_at"],
                   **describe(record["scenario_id"], record["fault_type"])}
            if spoilers:
                row["cause"] = {"service": record["root_cause_service"], "fault_type": record["fault_type"]}
            rows.append(row)
    return sorted(rows, key=lambda row: row["number"])


@app.get("/api/replays")
def replays() -> dict:
    return replay.available()


@app.get("/api/benchmark")
def benchmark_summary() -> dict:
    return benchmark.summary()


@app.get("/api/investigate/{scenario_id}/stream")
async def investigate_stream(
        scenario_id: str = PathParam(pattern=r"^s\d{1,3}$"),          # only ids like s06: it is used to find files
        mode: str = Query("replay", pattern="^(replay|live)$"),
        version: str = Query("verified", pattern="^(single|multi|verified)$"),
        speed: float = Query(1.0, ge=0, le=20)):                        # 0 = no pauses at all, 2 = twice as fast
    if mode == "live":
        raise HTTPException(status_code=501, detail="the live shop has its own stream: /api/live/stream")
    path = replay.find_run(scenario_id, version)

    async def events():
        if path is None:
            yield sse(*make("error", message=f"No saved '{version}' run for {scenario_id}. "
                                             f"Run: python agent/batch.py {version} --ids {scenario_id}"))
            return
        try:
            timeline = replay.events_from_run(json.loads(path.read_text()), version, scenario_id)
        except Exception as problem:                                    # a damaged or unexpected file
            yield sse(*make("error", message=f"Could not read {path.name}: {type(problem).__name__}: {problem}"))
            return
        for (name, data), pause in timeline:
            if speed > 0 and pause > 0:
                await asyncio.sleep(pause / speed)
            yield sse(name, data)
    return stream(events())


def same_site(request: Request) -> bool:
    """Breaking the shop changes things, so only our own dashboard may ask for it (not some other web page)."""
    origin = request.headers.get("origin")
    return origin is None or origin in ALLOWED_ORIGINS


@app.get("/api/live/failures")
def live_failures() -> list:
    if DEMO:
        raise HTTPException(status_code=404, detail="Break the shop is switched off on this server")
    return failures.public()


@app.get("/api/live/status")
async def live_status() -> dict:
    if DEMO:
        raise HTTPException(status_code=404, detail="Break the shop is switched off on this server")
    return await live.status()


@app.post("/api/live/restore")
async def live_restore(request: Request) -> dict:
    if DEMO:
        raise HTTPException(status_code=404, detail="Break the shop is switched off on this server")
    if not same_site(request):
        raise HTTPException(status_code=403, detail="not allowed from this page")
    try:
        return await asyncio.to_thread(live.restore_all)
    except RuntimeError as problem:
        raise HTTPException(status_code=500, detail=str(problem))


@app.get("/api/live/stream")
async def live_stream(request: Request,
                      failure: str = Query(pattern=r"^[a-z0-9-]{1,40}$"),
                      version: str = Query("verified", pattern="^(single|multi|verified)$"),
                      hold: int = Query(live.HOLD_SECONDS, ge=live.MIN_HOLD, le=300)):
    if DEMO:
        raise HTTPException(status_code=404, detail="Break the shop is switched off on this server")
    if not same_site(request):
        raise HTTPException(status_code=403, detail="not allowed from this page")

    async def events():
        async for name, data in live.run_live(failure, version, hold):
            yield sse(name, data)
    return stream(events())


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


REPLAY_PAGE = """<!doctype html>
<html><body style="font-family: sans-serif; max-width: 60rem; margin: 2rem auto">
<h2>LogSleuth replay test</h2>
<p>Scenario <input id="scenario" value="s06" size="5">
 agent <select id="version"><option>verified</option><option>multi</option><option>single</option></select>
 speed <select id="speed"><option>1</option><option>3</option><option>10</option><option>0</option></select>
 <button id="start">Play</button></p>
<pre id="log" style="background:#f4f4f4; padding:1rem; white-space:pre-wrap"></pre>
<script>
  const log = document.getElementById("log");
  const names = ["run_started","step_started","tool_call","suspect_update","step_finished","final_answer","done","error"];
  document.getElementById("start").onclick = () => {
    log.textContent = "";
    const id = document.getElementById("scenario").value.trim();
    const version = document.getElementById("version").value;
    const speed = document.getElementById("speed").value;
    const source = new EventSource(`/api/investigate/${id}/stream?mode=replay&version=${version}&speed=${speed}`);
    names.forEach((name) => source.addEventListener(name, (e) => {
      log.textContent += name.padEnd(15) + e.data.slice(0, 230) + "\\n";
      if (name === "done" || name === "error") source.close();
    }));
    source.onerror = () => source.close();
  };
</script></body></html>"""


@app.get("/replay", response_class=HTMLResponse)
def replay_page() -> str:
    return REPLAY_PAGE
