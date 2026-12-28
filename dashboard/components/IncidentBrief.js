"use client";

import { formatClock, formatDay, KINDS } from "@/lib/format";

const VERSIONS = [
  ["single", "Single agent"],
  ["multi", "Agent team"],
  ["verified", "Team + checker"],
];
const SPEEDS = [["1", "1×"], ["3", "3×"], ["10", "10×"], ["0", "Instant"]];

// The top card: which incident, what it looks like from outside, and the controls to start the replay.
export default function IncidentBrief({ incident, saved, choice, onChange, running, onStart, onStop, spoilers }) {
  if (!incident) return <section className="panel brief"><p className="muted">Loading incidents…</p></section>;
  const hasRun = saved.includes(choice.version);
  const kind = KINDS[incident.kind] || KINDS.other;

  return (
    <section className="panel brief">
      <div className="brief-left">
        <div className="brief-tags">
          <span className="tag strong">Incident #{String(incident.number).padStart(2, "0")}</span>
          <span className="tag">{kind.icon} {kind.label}</span>
          <span className="tag">{formatDay(incident.start)}, {formatClock(incident.start)}–{formatClock(incident.end)} UTC</span>
        </div>
        <h2 className="brief-title">{incident.title}</h2>
        <p className="muted">{incident.blurb} Which service is behind it, and why?</p>
        {spoilers && incident.cause && (
          <p className="spoiler-line">Spoiler: {incident.cause.service} · {incident.cause.fault_type}</p>
        )}
      </div>

      <div className="brief-right">
        <div className="control">
          <span className="control-label">Agent</span>
          <div className="seg">
            {VERSIONS.map(([id, name]) => (
              <button key={id} className={choice.version === id ? "on" : ""} disabled={running}
                onClick={() => onChange({ ...choice, version: id })}>{name}</button>
            ))}
          </div>
        </div>
        <div className="control">
          <span className="control-label">Speed</span>
          <div className="seg">
            {SPEEDS.map(([id, name]) => (
              <button key={id} className={choice.speed === id ? "on" : ""} disabled={running}
                onClick={() => onChange({ ...choice, speed: id })}>{name}</button>
            ))}
          </div>
        </div>
        {running ? (
          <button className="button secondary" onClick={onStop}>■ Stop</button>
        ) : (
          <button className="button" onClick={onStart} disabled={!hasRun}>▶ Replay investigation</button>
        )}
        {!running && !hasRun && (
          <p className="hint">No saved {choice.version} run for this incident. Create one: <code>python agent/batch.py {choice.version} --ids {incident.id}</code></p>
        )}
      </div>
    </section>
  );
}
