"use client";

const VERSION_NAMES = {
  single: "Single agent",
  multi: "Team of agents",
  verified: "Team + checker",
};

export default function Controls({ scenarios, replays, choice, onChange, running, onStart, onStop }) {
  const saved = replays[choice.scenario] || [];
  const hasRun = saved.includes(choice.version);

  return (
    <section className="panel controls">
      <label>
        Incident
        <select value={choice.scenario} onChange={(e) => onChange({ ...choice, scenario: e.target.value })} disabled={running}>
          {scenarios.map((s) => (
            <option key={s.id} value={s.id}>
              {s.id} · {s.start.slice(0, 16).replace("T", " ")} UTC{replays[s.id] ? "" : " · no saved run"}
            </option>
          ))}
        </select>
      </label>

      <label>
        Agent
        <select value={choice.version} onChange={(e) => onChange({ ...choice, version: e.target.value })} disabled={running}>
          {Object.entries(VERSION_NAMES).map(([id, name]) => (
            <option key={id} value={id}>
              {name}
              {saved.includes(id) ? "" : " (no saved run)"}
            </option>
          ))}
        </select>
      </label>

      <label>
        Speed
        <select value={choice.speed} onChange={(e) => onChange({ ...choice, speed: e.target.value })} disabled={running}>
          <option value="1">Normal</option>
          <option value="3">3× faster</option>
          <option value="10">10× faster</option>
          <option value="0">Instant</option>
        </select>
      </label>

      {running ? (
        <button className="button secondary" onClick={onStop}>Stop</button>
      ) : (
        <button className="button" onClick={onStart} disabled={!hasRun}>Replay investigation</button>
      )}

      {!running && !hasRun && choice.scenario && (
        <p className="hint">
          No saved {choice.version} run for {choice.scenario}. Create one with:{" "}
          <code>python agent/batch.py {choice.version} --ids {choice.scenario}</code>
        </p>
      )}
    </section>
  );
}