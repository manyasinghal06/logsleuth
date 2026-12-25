"use client";

import { useEffect, useState } from "react";
import { API_URL, fetchReplays, fetchScenarios } from "@/lib/api";
import { useInvestigation } from "@/lib/useInvestigation";
import AnswerCard from "./AnswerCard";
import BenchmarkCharts from "./BenchmarkCharts";
import Controls from "./Controls";
import ServiceMap from "./ServiceMap";
import Timeline from "./Timeline";

export default function Dashboard() {
  const { state, start, stop } = useInvestigation();
  const [scenarios, setScenarios] = useState([]);
  const [replays, setReplays] = useState({});
  const [loadError, setLoadError] = useState(null);
  const [view, setView] = useState("investigation"); // which tab is showing
  const [choice, setChoice] = useState({ scenario: "", version: "verified", speed: "3" });

  // Once, when the page opens: ask the backend which incidents exist and which have a saved run.
  useEffect(() => {
    Promise.all([fetchScenarios(), fetchReplays()])
      .then(([scenarioList, replayList]) => {
        setScenarios(scenarioList);
        setReplays(replayList);
        // start on the first incident that has a saved run
        const firstSaved = scenarioList.find((s) => replayList[s.id]) || scenarioList[0];
        if (firstSaved) setChoice((old) => ({ ...old, scenario: firstSaved.id }));
      })
      .catch(() => setLoadError(`Could not reach the backend at ${API_URL}. Start it with: python -m uvicorn backend.main:app --reload --reload-dir backend --port 8100`));
  }, []);

  const running = state.status === "running";

  return (
    <main>
      <header className="top">
        <h1>LogSleuth</h1>
        <p className="muted">An AI agent investigates a failing microservice system. Replay of saved investigations.</p>
      </header>

      <nav className="tabs">
        <button className={`tab ${view === "investigation" ? "active" : ""}`} onClick={() => setView("investigation")}>Investigation</button>
        <button className={`tab ${view === "benchmark" ? "active" : ""}`} onClick={() => setView("benchmark")}>Benchmark</button>
      </nav>

      {view === "benchmark" ? (
        <BenchmarkCharts />
      ) : (
        <>
          {loadError ? (
            <section className="panel error-box">{loadError}</section>
          ) : (
            <Controls
              scenarios={scenarios}
              replays={replays}
              choice={choice}
              onChange={setChoice}
              running={running}
              onStart={() => start(choice.scenario, choice.version, choice.speed)}
              onStop={stop}
            />
          )}

          <div className="columns">
            <Timeline cards={state.cards} status={state.status} />
            <aside>
              <ServiceMap state={state} />
              <AnswerCard answer={state.answer} done={state.done} status={state.status} error={state.error} />
            </aside>
          </div>
        </>
      )}
    </main>
  );
}