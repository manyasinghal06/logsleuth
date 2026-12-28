"use client";

import { useEffect, useRef, useState } from "react";
import { API_URL, fetchFailures, fetchHealth, fetchLiveStatus, fetchReplays, fetchScenarios, keepTrying, restoreShop } from "@/lib/api";
import { useInvestigation } from "@/lib/useInvestigation";
import { STAGES } from "@/lib/services";
import AgentFlow from "./AgentFlow";
import AnswerCard from "./AnswerCard";
import BenchmarkCharts from "./BenchmarkCharts";
import IncidentBrief from "./IncidentBrief";
import IncidentList from "./IncidentList";
import LivePanel from "./LivePanel";
import ServiceMap from "./ServiceMap";
import ShopPanel from "./ShopPanel";
import Stats from "./Stats";
import Timeline from "./Timeline";

export default function Dashboard() {
  const { state, start, startLive, stop, clear } = useInvestigation();
  const [scenarios, setScenarios] = useState([]);
  const [replays, setReplays] = useState({});
  const [results, setResults] = useState({}); // "s06:verified" -> true (agent right) or false (agent wrong)
  const [spoilers, setSpoilers] = useState(false); // show the real causes in the list?
  const [online, setOnline] = useState(null); // is the backend answering?
  const [demo, setDemo] = useState(false); // a public demo server: saved runs only, no live shop
  const everOnline = useRef(false); // false while a sleeping free server is still waking up
  const [loadError, setLoadError] = useState(null);
  const [selectedStep, setSelectedStep] = useState(null); // the agent box that was clicked
  const [view, setView] = useState("investigation"); // which tab is showing
  const [choice, setChoice] = useState({ scenario: "", version: "verified", speed: "3" });
  const [failures, setFailures] = useState([]); // the failures the user can break the shop with
  const [liveStatus, setLiveStatus] = useState(null); // is the shop up, what is broken, free runs left
  const [liveChoice, setLiveChoice] = useState({ failure: "", version: "verified" });

  // The incident list. Asked again when the spoilers box is ticked, because then the backend adds the real causes.
  useEffect(() => {
    keepTrying(() => fetchScenarios(spoilers))
      .then((list) => { setScenarios(list); setLoadError(null); })
      .catch(() => setLoadError(`Could not reach the backend at ${API_URL}. Start it with: python -m uvicorn backend.main:app --reload --reload-dir backend --port 8100`));
  }, [spoilers]);

  useEffect(() => { keepTrying(fetchReplays).then(setReplays).catch(() => {}); }, []);

  // Once both lists are here, start on the first incident that has a saved run.
  useEffect(() => {
    if (choice.scenario || scenarios.length === 0) return;
    const first = scenarios.find((s) => replays[s.id]) || scenarios[0];
    setChoice((old) => ({ ...old, scenario: first.id }));
  }, [scenarios, replays, choice.scenario]);

  // The failures for the "Break the shop" tab; the first one is chosen to start with.
  useEffect(() => {
    fetchFailures()
      .then((list) => {
        setFailures(list);
        setLiveChoice((old) => (old.failure ? old : { ...old, failure: list[0] ? list[0].id : "" }));
      })
      .catch(() => {});
  }, []);

  // While the "Break the shop" tab is open, look at the shop every 3 seconds (what is broken, can a run start).
  const refreshLive = () => fetchLiveStatus().then(setLiveStatus).catch(() => setLiveStatus(null));
  useEffect(() => {
    if (view !== "live") return undefined;
    refreshLive();
    const timer = setInterval(refreshLive, 3000);
    return () => clearInterval(timer);
  }, [view]);

  // Is the backend alive? Asked every 5 seconds, for the small light in the top bar.
  useEffect(() => {
    const check = () => fetchHealth()
      .then((health) => { everOnline.current = true; setDemo(Boolean(health.demo)); setOnline(true); })
      .catch(() => setOnline(false));
    check();
    const timer = setInterval(check, 5000);
    return () => clearInterval(timer);
  }, []);

  // Remember how the agent did on each incident, so the list can show a tick or a cross.
  useEffect(() => {
    if (state.done && state.run && state.run.mode === "replay") {
      setResults((old) => ({ ...old, [`${state.run.scenario_id}:${state.run.agent}`]: state.done.correct.both }));
    }
  }, [state.done, state.run]);

  const running = state.status === "running";
  const incident = scenarios.find((s) => s.id === choice.scenario);
  const isLive = view === "live";
  const stages = state.run ? state.run.stages : STAGES[isLive ? liveChoice.version : choice.version];
  const brokenService = isLive && state.live && state.live.failure ? state.live.failure.service : null;

  // Changing tab: a live run that is still going is stopped and the shop restored, and the screen is cleared.
  const switchView = (next) => {
    if (next === view) return;
    if (isLive && running) restoreShop().catch(() => {});
    clear();
    setSelectedStep(null);
    setView(next);
  };

  const breakNow = () => {
    setSelectedStep(null);
    startLive(liveChoice.failure, liveChoice.version);
    setTimeout(refreshLive, 1500);
  };

  const restore = () => {
    stop(); // closing the stream also makes the server restore the shop; this call makes sure
    restoreShop().catch(() => {}).finally(() => setTimeout(refreshLive, 500));
  };

  return (
    <div className="shell">
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <div className="logo">🔍</div>
            <div>
              <h1>LogSleuth</h1>
              <p className="tagline">AI agents that find the root cause of failures in a microservice system</p>
            </div>
          </div>
          <nav className="tabs">
            <button className={`tab ${view === "investigation" ? "active" : ""}`} onClick={() => switchView("investigation")}>Investigation</button>
            {!demo && <button className={`tab ${view === "live" ? "active" : ""}`} onClick={() => switchView("live")}>💥 Break the shop</button>}
            <button className={`tab ${view === "benchmark" ? "active" : ""}`} onClick={() => switchView("benchmark")}>Benchmark</button>
          </nav>
          <div className={`health ${online === null ? "" : online ? "up" : "down"}`}>
            <span className="dot" />
            {online === null ? "Checking…" : online ? (demo ? "API online · demo" : "API online")
              : everOnline.current ? "API offline" : "Waking the free server… up to 1 min"}
          </div>
        </div>
      </header>

      {view === "benchmark" ? (
        <main className="wide"><BenchmarkCharts /></main>
      ) : (
        <div className="workspace">
          <div className="sidebar">
            {isLive ? <ShopPanel status={liveStatus} /> : <IncidentList
              scenarios={scenarios}
              replays={replays}
              results={results}
              version={choice.version}
              selected={choice.scenario}
              onSelect={(id) => setChoice((old) => ({ ...old, scenario: id }))}
              disabled={running}
              spoilers={spoilers}
              onSpoilers={setSpoilers}
            />}
          </div>

          <main className="main">
            {loadError && <section className="panel error-box">{loadError}</section>}

            {isLive ? (
              <LivePanel
                failures={failures}
                status={liveStatus}
                choice={liveChoice}
                onChange={setLiveChoice}
                state={state}
                onBreak={breakNow}
                onRestore={restore}
              />
            ) : (
              <IncidentBrief
                incident={incident}
                saved={replays[choice.scenario] || []}
                choice={choice}
                onChange={setChoice}
                running={running}
                onStart={() => { setSelectedStep(null); start(choice.scenario, choice.version, choice.speed); }}
                onStop={stop}
                spoilers={spoilers}
              />
            )}

            <Stats state={state} stages={stages} />

            <div className="visuals">
              <AgentFlow
                stages={stages}
                cards={state.cards}
                selected={selectedStep}
                onSelect={(stage) => setSelectedStep((old) => (old === stage ? null : stage))}
              />
              <ServiceMap state={state} broken={brokenService} />
            </div>

            <div className="lower">
              <Timeline cards={state.cards} status={state.status} selectedStep={selectedStep} onShowAll={() => setSelectedStep(null)} mode={isLive ? "live" : "replay"} />
              <div className="lower-side">
                <AnswerCard answer={state.answer} done={state.done} status={state.status} error={state.error} live={isLive} />
              </div>
            </div>
          </main>
        </div>
      )}
    </div>
  );
}
