<div align="center">

# 🔍 LogSleuth

**Multi-agent root-cause analysis for microservice incidents, with a benchmark that measures how well it works.**

[![Live demo](https://img.shields.io/badge/live%20demo-logsleuth--kappa.vercel.app-2563eb?style=flat-square)](https://logsleuth-kappa.vercel.app)
![Python](https://img.shields.io/badge/Python-3.12+-3776ab?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-agents-1c3c3c?style=flat-square)
![MCP](https://img.shields.io/badge/MCP-FastMCP-6d28d9?style=flat-square)
![Next.js](https://img.shields.io/badge/Next.js-000000?style=flat-square&logo=nextdotjs&logoColor=white)

[Live demo](https://logsleuth-kappa.vercel.app) · [Demo video](https://drive.google.com/file/d/1b8OBvazIxSi2213qIGnyyN6VUJ1qnMFM/view?usp=sharing) · [Architecture](#architecture) · [Results](#results) · [Run locally](#getting-started) · [Deployment](DEPLOY.md)

</div>

<!-- Add a screenshot of the dashboard: ![LogSleuth dashboard](docs/dashboard.png) -->
**▶ [Watch the demo video](https://drive.google.com/file/d/1b8OBvazIxSi2213qIGnyyN6VUJ1qnMFM/view?usp=sharing)** (77 seconds): a full live run, from breaking the shop to the agent's verified answer.

---

## Contents

- [Overview](#overview)
- [Highlights](#highlights)
- [Demo video](#demo-video)
- [Features](#features)
- [Architecture](#architecture)
- [How an investigation works](#how-an-investigation-works)
- [Design decisions](#design-decisions)
- [Fault types](#fault-types)
- [Evaluation method](#evaluation-method)
- [Results](#results)
- [Findings and limitations](#findings-and-limitations)
- [Getting started](#getting-started)
- [Command reference](#command-reference)
- [Safety and cost controls](#safety-and-cost-controls)
- [Error handling and limits](#error-handling-and-limits)
- [Real-world use and scaling](#real-world-use-and-scaling)
- [Project structure](#project-structure)
- [Roadmap](#roadmap)
- [Credits](#credits)

## Overview

When a service fails in production, an on-call engineer has to decide *which* service is at fault and *what kind* of fault it is, working from metrics, traces and logs. LogSleuth automates that first diagnosis with LLM agents and measures how reliable it is.

The system has four parts:

1. **A test bed.** A four-service online shop with a database and a load generator that behaves like customers.
2. **A fault injector.** It breaks one service in a controlled way and records the truth in an answer key that the agents never see.
3. **Investigating agents.** They receive only the incident time window and a read-only toolbox of monitoring queries, and must name the failing service and the fault type.
4. **A benchmark and a dashboard.** The benchmark scores each system against the answer key over 50 scenarios. The dashboard shows an investigation as it happens.

## Highlights

| | |
|---|---|
| **96%** | accuracy of the agent team over 50 injected incidents (rule-based baseline: 72%) |
| **5** | read-only tools exposed to the agents through an MCP server |
| **3** | agent designs compared: single agent, specialist team, team with a verifying checker |
| **4** | fault types: latency, errors, memory leak, connection-pool exhaustion |
| **0** | secrets in the public demo, which replays saved runs only |

## Demo video

**[Watch the demo video](https://drive.google.com/file/d/1b8OBvazIxSi2213qIGnyyN6VUJ1qnMFM/view?usp=sharing)** (77 seconds, narrated).

It shows one complete run of the **Break the shop (live)** feature on the full system, running on a local machine:

1. A failure is chosen: *a bad release that makes payment requests fail*. The label says what will be broken, but the agent is never told.
2. The shop runs broken for two minutes under customer traffic while metrics, traces and logs build up. This waiting part is **sped up** in the video.
3. The failure is removed and the **team + checker** agent investigates with only that time window: triage, then a metrics analyst and a trace analyst in parallel, then the lead engineer, then the checker.
4. The agent answers *payment-service, errors, high confidence*. The dashboard then reveals what was actually broken. Service and fault type are both correct (6 tool calls, 8 model calls).

Notes on the video:
- It is a single run. It illustrates how the system works and is not evidence of accuracy. The 50-scenario benchmark in [Results](#results) is the evidence.
- The recording starts with the result of an earlier run still on screen, which the agent got wrong. Not every run succeeds.
- The narration was generated with a text-to-speech voice.
- The **Break the shop** feature needs the real shop and a model API key, so it is not part of the hosted demo. See [Getting started](#getting-started) to run it locally.

## Features

- **Live investigations.** Watch the agents work: which agent is active, which tools it calls, and how the suspected service changes on the service map as evidence arrives.
- **Break the shop.** Choose a failure yourself and press *Break now*. The agent is never told what you broke. The shop is restored automatically afterwards.
- **Replays.** Every benchmark scenario can be replayed at several speeds, with the real cause hidden until you reveal it.
- **Benchmark view.** Accuracy per system with confidence ranges, computed by the same scorer used on the command line.
- **Incident reports.** A finished investigation can be turned into a readable report. The suggested next steps come from a fixed checklist per fault type, not from the model.
- **Tracing.** Every model and tool call can be traced in Langfuse.

## Architecture

```mermaid
flowchart LR
    subgraph Shop["Test bed (Docker Compose)"]
        GW[api-gateway] --> ORD[order-service]
        ORD --> PAY[payment-service]
        ORD --> INV[inventory-service]
        PG[(Postgres database)]
        LOC[Locust traffic] --> GW
    end
    CH[Fault injector] -. injects one fault .-> Shop
    CH --> KEY[(Answer key)]
    Shop --> PROM[Prometheus metrics]
    Shop --> OTEL[OpenTelemetry traces] --> CLK[(ClickHouse)]
    Shop --> LOGS[Service logs]
    PROM --> MCP[MCP server: 5 tools]
    CLK --> MCP
    LOGS --> MCP
    MCP --> AG[LangGraph agents]
    AG --> LF[Langfuse]
    AG --> API[FastAPI + SSE backend]
    API --> UI[Next.js dashboard]
    KEY --> SCORE[Benchmark scorer]
    AG --> SCORE
```

| Component | Role |
|---|---|
| `api-gateway`, `order-service`, `payment-service`, `inventory-service` | The shop under test (FastAPI) |
| Postgres | Shared database. Its connection pool can be exhausted on purpose |
| Locust | Generates customer traffic. Without traffic the monitoring data is empty |
| Prometheus, OpenTelemetry, ClickHouse | Metrics and distributed traces |
| MCP server (FastMCP) | `query_metrics`, `find_traces`, `get_trace_waterfall`, `get_logs`, `get_dependency_graph` |
| LangGraph agents | The investigators |
| FastAPI backend | Streams investigation events to the browser with Server-Sent Events |
| Next.js dashboard | Incident list, agent flow, service map, benchmark charts |

## How an investigation works

The agent receives a time window and nothing else. Three designs are compared:

| Design | Description |
|---|---|
| **Single agent** | One model with the five tools. |
| **Agent team** | A triage step, then a metrics analyst and a trace analyst working in parallel, then a lead engineer who weighs both reports and decides. |
| **Team + checker** | The team, then a rule-based checker that tests the lead's answer against the numbers. If it objects, the lead reconsiders once. |

```mermaid
flowchart LR
    S((Start)) --> T[Triage]
    T --> M[Metrics analyst]
    T --> R[Trace analyst]
    M --> L[Lead engineer]
    R --> L
    L --> V{Checker}
    V -- agrees --> E((Answer))
    V -- objects, one retry --> L
```

A **rule-based baseline** (fixed thresholds, no AI) is scored on the same data as a reference point.

## Design decisions

- **The agents see only the incident window.** The answer key lives in a separate file that only the scorer, and the dashboard after a run ends, can read. Nothing in a prompt or a tool result can leak it.
- **Tools are built for a model, not for a human.** Each of the five tools returns a short, summarised answer instead of raw data: a window is limited to one hour, a log search returns at most 50 lines of at most 300 characters, and any tool answer over 12,000 characters is cut before the model sees it. This keeps every investigation cheap and keeps the model focused.
- **Specialists work in parallel.** The metrics analyst and the trace analyst each get their own tools and their own context, and neither sees the other's reasoning until the lead engineer combines both reports.
- **The checker is plain code, not another model.** It tests claims in the answer against the numbers the tools returned. It costs no model call, always behaves the same way, and may send the answer back only once.
- **Agents get read-only access.** The monitoring database is queried through a dedicated read-only user (`infra/clickhouse/agent-readonly.xml`).
- **One event stream for live runs and replays.** Both produce the same events (`backend/events.py`), so the dashboard has a single code path and a replay looks exactly like a live run.
- **Incident reports use a fixed checklist.** The suggested next steps come from a playbook per fault type, so the report cannot invent remedies.

## Integrations

| Integration | Used for |
|---|---|
| Gemini (`google-genai`, free tier) | The language model behind every agent |
| MCP (FastMCP) | Exposes the five monitoring tools to the agents in a standard way |
| LangGraph | The agent graphs: parallel specialists, lead engineer, checker loop |
| Prometheus | Request, error, latency and memory metrics |
| OpenTelemetry + ClickHouse | Distributed traces, queried with SQL |
| Docker container logs | Application logs of each service, read for a time window |
| Langfuse | Optional tracing of every model call and tool call |
| Docker Compose, Locust | The shop, its database and the simulated customers |
| FastAPI + Server-Sent Events | Streams investigation events to the browser |
| Next.js, React Flow, Recharts | The dashboard, agent flow, service map and charts |

## Fault types

| Fault | What it looks like in the data |
|---|---|
| `latency` | A service answers slowly; its calls dominate trace durations |
| `errors` | A share of requests to one service fail |
| `memory_leak` | A service's memory grows steadily until it restarts |
| `pool_exhaustion` | Database connections run out (pool size 5), so requests queue |

Faults can be injected into different services, and several symptoms are shared. A slow service makes its callers hold more requests in memory, so the caller's memory grows and *looks like* a leak. Separating the real cause from such side effects is the core of the task.

## Evaluation method

- **50 scenarios.** Each injects one fault and records the true service and fault type in `evals/ground_truth.jsonl`.
- **Correct** means the service **and** the fault type are both right.
- **Same exam for every system.** Only scenarios that every system has a result for are compared.
- **Agent team and team + checker share one set of runs.** The team's result is the lead engineer's first answer from the checker runs, taken before the checker looked at it. The checker did not change a single answer, so the two rows are identical.
- **One run per scenario.** Run-to-run variation was not measured.
- **Confidence ranges** are 95% Wilson intervals.

## Results

| System | Correct | 95% range |
|---|---|---|
| Rule-based baseline (no AI) | **72%** | 58–83% |
| Single agent | **88%** | 76–94% |
| Agent team | **96%** | 87–99% |
| Agent team + checker | **96%** | 87–99% |

![Accuracy by system](evals/charts/agent_accuracy.png)

### By fault type

| Fault | Scenarios | Baseline | Single agent | Agent team | Team + checker |
|---|---|---|---|---|---|
| `errors` | 16 | 62% | **100%** | **100%** | **100%** |
| `latency` | 16 | 75% | **100%** | 88% | 88% |
| `memory_leak` | 12 | 67% | **100%** | **100%** | **100%** |
| `pool_exhaustion` | 6 | **100%** | 0% | **100%** | **100%** |

## Findings and limitations

- **The team's lead comes from one fault type.** The single agent was right in all 44 scenarios that are not `pool_exhaustion`. The team was right in 42 of them (both misses were `latency`). On `pool_exhaustion` the single agent got 0 of 6 and the team got 6 of 6. Overall the team wins (48 of 50 against 44 of 50), but only because of those six scenarios.
- **The evidence is moderate.** The ranges for baseline, single agent and team overlap. With 50 scenarios, the result supports "better than the baseline", not "proven better than the single agent".
- **The simple baseline is strong where the signal is clear.** Fixed thresholds reached 72% overall and handled `pool_exhaustion` perfectly, but were the weakest system on `errors`, `latency` and `memory_leak`.
- **The single agent failed completely on `pool_exhaustion`.** This is the largest gap between the systems. These runs show the failure, not its cause.
- **The checker had no measurable effect.** It objected in none of the 50 runs. Its rules were also written while looking at these same scenarios, so a good score would not show that it generalises.
- **Scope.** The test bed is small and synthetic, faults are injected one at a time, and results will not transfer directly to a real production system.

## Getting started

### Option A: demo only (no Docker, no API key)

Shows the saved investigations and the benchmark.

```bash
python -m venv .venv
source .venv/bin/activate              # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
LOGSLEUTH_DEMO=1 uvicorn backend.main:app --port 8100
```

In a second terminal:

```bash
cd dashboard
npm install
npm run dev                            # http://localhost:3000
```

### Option B: full system (real shop, real model)

Requirements: Docker, Python 3.12 or newer, Node.js, and a free [Gemini API key](https://aistudio.google.com/).

```bash
python -m venv .venv && source .venv/bin/activate   # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                              # then open .env and add your Gemini key
```

The `.env` file is git-ignored and must never be committed. Then start everything:

```bash
docker compose up -d --wait                       # shop and monitoring stack
docker compose --profile traffic up -d locust     # customer traffic
python -m backend.live                            # prints READY when shop and model budget are fine
uvicorn backend.main:app --port 8100              # backend (inside the virtual environment)
cd dashboard && npm run dev                       # dashboard on http://localhost:3000
```

Open **Break the shop (live)**, choose a failure and an agent, and click **Break now**. Afterwards, stop the traffic with `docker compose --profile traffic stop locust`.

> ⚠️ Never run `docker compose down -v`. It deletes the database and the monitoring data.

## Command reference

| Command | Purpose |
|---|---|
| `python agent/verified_agent.py s06` | Investigate one scenario from the terminal |
| `python agent/report.py s06` | Write an incident report from a finished investigation |
| `python agent/batch.py verified --all` | Run one agent version over all scenarios (`--quick`, `--ids`, `--runs`, `--trace` available) |
| `python evals/score_agents.py` | Print the scoring tables and save the accuracy chart |
| `python -m backend.live` | Check that the shop and the model budget are ready |
| `python -m backend.export_replays` | Save runs for the public demo |

## Safety and cost controls

- **The agent never sees the answer key.** Only the scorer and the dashboard (after the run ends) read it.
- **Read-only tools.** The agents query monitoring data through a read-only database user.
- **One live run at a time.** The shop is restored automatically when a run ends, even if the browser disconnects.
- **Budget guard.** Live runs check the remaining daily model calls and refuse to start without enough.
- **Traffic check.** A live run stops before spending model calls if the shop has no customer traffic.
- **Public demo holds no secrets.** The hosted backend runs in demo mode: live endpoints return 404, and it contains no API keys and no shop.

## Error handling and limits

- **Model API.** Rate-limit and temporary server errors (HTTP 429, 500, 503) are retried a few times with pauses. When the free daily limit is reached, the run stops with a plain message that says when it resets.
- **Investigation limits.** One investigation may make at most 10 model calls and use at most 150,000 tokens. Longer tool answers are cut.
- **Tool limits.** A time window longer than one hour is refused with a clear message. Log scans and results are capped, and calls to the monitoring backends have timeouts.
- **The checker.** It can send an answer back for reconsideration once. A second round is not allowed, so a disagreement cannot loop.
- **Batch runs.** A failure in one scenario is recorded and the batch continues with the next one, so one error does not lose a day of work.
- **Live runs.** Before spending any model calls, the system checks that the shop has customer traffic and that enough daily calls remain. Only one live run can happen at a time. The shop is restored in a `finally` step, so a crash or a closed browser tab does not leave it broken.

## Project structure

```
agent/              agents, checker, batch runner, incident reports
mcp_server/         the five monitoring tools
baselines/          the rule-based baseline
backend/            FastAPI + SSE server, replays, live runs, benchmark numbers
dashboard/          Next.js + React Flow dashboard
evals/              answer key, results, scorer, charts
sandbox/            the shop (four services), fault injector (chaos/), customer traffic (traffic/)
infra/              monitoring and database configuration, including the read-only agent user
docker-compose.yml  starts the shop and the monitoring stack
requirements.txt    Python packages for the agents, tools and benchmark
render.yaml         backend hosting config (Render)
DEPLOY.md           how the public demo is deployed
```

Hosted on free tiers: backend on Render, dashboard on Vercel. The backend sleeps after 15 minutes without visitors, so the first load can take about a minute.

## Real-world use and scaling

**Where it would help.** The first minutes of an incident: turning "something is slow" into a ranked suspect and the evidence for it. The output is a hypothesis for an engineer to check, not an automatic fix.

**What carries over.** The agents only talk to five tools. Those tools read standard sources (Prometheus metrics, OpenTelemetry traces, container logs). To use LogSleuth on another system, the backends in `mcp_server/backends.py` are replaced and the agents stay unchanged.

**What was measured.** A four-service shop and 50 incidents. A verified investigation takes about 6 to 8 model calls. The run shown in the demo video used 8 model calls and about 25,700 tokens.

**What was not tested, and would need work:**
- Larger service graphs, where the call graph would need summarising per service before the agents read it.
- Several incidents at once. The live feature handles one run at a time; production would need a queue of alerts and a pool of workers.
- Noisy real traffic, where many things are unusual at the same time and the correct cause is less clear than in an injected fault.
- Cost at scale. The free tier allows about 500 model calls a day, so a production setup would need a paid model, caching of tool results, and a cheaper model for the triage step.

## Roadmap

Not implemented, left out to keep the scope finishable: alert-triggered investigations, human approval of suggested fixes, memory of past incidents, network-level fault injection, and reinforcement-learning-based training of the agent.

## Credits

LogSleuth is built on open-source software and public services. All of them belong to their authors.

- **Models and agents:** Google Gemini (`google-genai`), LangGraph, FastMCP, Pydantic, Langfuse.
- **Monitoring stack:** Prometheus, OpenTelemetry, ClickHouse, PostgreSQL.
- **Shop and load:** FastAPI, Uvicorn, Locust, Docker.
- **Dashboard:** Next.js, React, React Flow (`@xyflow/react`), Recharts.
- **Analysis:** pandas, matplotlib.
- **Hosting:** Render (backend) and Vercel (dashboard), free tiers.
- **Demo video:** the narration was generated with the open-source Kokoro text-to-speech model.
- **Development:** the author used Claude (Anthropic) as an AI assistant while building and documenting the project.

---

<div align="center">

Built by [Manya Singhal](https://github.com/manyasinghal06) · IIT Roorkee

</div>
