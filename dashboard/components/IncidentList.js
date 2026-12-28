"use client";

import { useState } from "react";
import { formatClock, formatDay, KINDS } from "@/lib/format";

// The left column: every incident with a plain-words name, a filter, and a mark for how the agent did.
export default function IncidentList({ scenarios, replays, results, version, selected, onSelect, disabled, spoilers, onSpoilers }) {
  const [filter, setFilter] = useState("all");

  const counts = {};
  scenarios.forEach((s) => { counts[s.kind] = (counts[s.kind] || 0) + 1; });
  const shown = filter === "all" ? scenarios : scenarios.filter((s) => s.kind === filter);

  return (
    <section className="incident-panel">
      <div className="incident-head">
        <h2>Incidents</h2>
        <span className="muted small">{scenarios.length} in total</span>
      </div>

      <div className="filters">
        <button className={`filter ${filter === "all" ? "on" : ""}`} onClick={() => setFilter("all")}>All</button>
        {Object.keys(counts).map((kind) => (
          <button key={kind} className={`filter ${filter === kind ? "on" : ""}`} onClick={() => setFilter(kind)}>
            {KINDS[kind].icon} {KINDS[kind].label} <span className="count">{counts[kind]}</span>
          </button>
        ))}
      </div>

      <div className="incident-list">
        {shown.map((s) => {
          const hasRun = (replays[s.id] || []).includes(version);
          const result = results[`${s.id}:${version}`];
          return (
            <button
              key={s.id}
              className={`incident ${selected === s.id ? "selected" : ""} ${hasRun ? "" : "norun"}`}
              onClick={() => onSelect(s.id)}
              disabled={disabled}
              title={hasRun ? "Replay this incident" : "No saved run for this agent yet"}
            >
              <span className={`incident-icon kind-${s.kind}`}>{KINDS[s.kind].icon}</span>
              <span className="incident-text">
                <span className="incident-title">
                  <span className="incident-no">#{String(s.number).padStart(2, "0")}</span> {s.title}
                </span>
                <span className="incident-meta">
                  {formatDay(s.start)} · {formatClock(s.start)} UTC
                  {spoilers && s.cause && <span className="spoiler"> · {s.cause.service}, {s.cause.fault_type}</span>}
                </span>
              </span>
              {result === true && <span className="result right" title="The agent found the real cause">✔</span>}
              {result === false && <span className="result wrong" title="The agent got it wrong">✘</span>}
            </button>
          );
        })}
      </div>

      <label className="spoiler-toggle">
        <input type="checkbox" checked={spoilers} onChange={(e) => onSpoilers(e.target.checked)} disabled={disabled} />
        Show the real causes (spoilers)
      </label>
    </section>
  );
}
