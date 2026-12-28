"use client";

const VERSIONS = [
  ["single", "Single agent"],
  ["multi", "Agent team"],
  ["verified", "Team + checker"],
];

const STEPS = ["Shop healthy", "Failure injected", "Collecting evidence", "Agents investigating", "Cause identified"];

// Which step of the five is happening now? Returns { current, shopOk }.
// Steps before "current" are shown as done. current = 5 means everything is done.
function whereWeAre(state, ready) {
  if (state.status === "idle" || state.status === "stopped") return { current: -1, shopOk: ready };
  if (state.answer || state.done) return { current: 5 };
  const phase = state.live && state.live.phase;
  if (phase === "investigating" || state.run) return { current: 3 };
  if (phase === "collecting" || phase === "settling") return { current: 2 };
  if (phase === "injecting") return { current: 1 };
  return { current: 0 };
}

function Stepper({ state, ready }) {
  const { current, shopOk } = whereWeAre(state, ready);
  return (
    <ol className="stepper">
      {STEPS.map((label, i) => {
        const done = i < current || (i === 0 && current === -1 && shopOk);
        const active = i === current;
        return (
          <li key={label} className={`step ${done ? "done" : ""} ${active ? "active" : ""}`}>
            <span className="step-dot">{done ? "✓" : i + 1}</span>
            <span className="step-label">{label}</span>
          </li>
        );
      })}
    </ol>
  );
}

// The top card of the "Break the shop" tab.
// The user chooses a failure and SEES what it is. The agent is never told: it only gets the time window.
export default function LivePanel({ failures, status, choice, onChange, state, onBreak, onRestore }) {
  const running = state.status === "running";
  const failure = failures.find((f) => f.id === choice.failure);
  const shop = (status && status.shop) || {};
  const anyBroken = Object.values(shop).some((s) => s.fault && s.fault !== "none");
  const recovering = status && status.recovering && status.recovering.length > 0;
  const ready = Boolean(status && status.ready);
  const live = state.live;
  const showBar = running && live && (live.phase === "collecting" || live.phase === "settling") && live.total > 0;

  const services = [...new Set(failures.map((f) => f.service))];

  let message = "Pick a failure and press Break now.";
  if (running && live) message = live.message;
  else if (state.status === "done") message = "Done. The shop is being restored. You can break something else now.";
  else if (state.status === "stopped") message = "Stopped. The shop is being restored.";
  else if (state.status === "error") message = "The run stopped with an error (see below). The shop is being restored.";
  else if (status && status.problem) message = status.problem;

  return (
    <section className="panel live-card">
      <div className="live-top">
        <div className="live-left">
          <div className="select-row">
            <span className="live-badge"><i /> LIVE</span>
          <select className="failure-select" value={choice.failure} disabled={running}
            onChange={(e) => onChange({ ...choice, failure: e.target.value })}>
            {services.map((service) => (
              <optgroup key={service} label={service}>
                {failures.filter((f) => f.service === service).map((f) => (
                  <option key={f.id} value={f.id}>{f.title}</option>
                ))}
              </optgroup>
            ))}
          </select>
          </div>
          {failure && (
            <>
              <p className="muted live-story">{failure.story}</p>
              <p className="you-break">
                <span className="you-tag">💥 You will break</span> <b>{failure.service}</b> · {failure.fault_type}
                <span className="secret">🔒 the agent is never told this</span>
              </p>
            </>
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
          <div className="live-buttons">
            <button className="button danger" onClick={onBreak} disabled={running || !ready || !failure}>
              {running ? "Running…" : "💥 Break now"}
            </button>
            <button className="button secondary" onClick={onRestore} disabled={!(running || anyBroken || recovering)}>
              ↺ Restore
            </button>
          </div>
          {status && (
            <p className="hint">
              ~{status.budget.runs_left} free runs left today · a run takes about {Math.round((status.hold_seconds + 20 + 45) / 60)} min
            </p>
          )}
        </div>
      </div>

      <Stepper state={state} ready={ready} />
      <div className="live-msg">
        <span className={status && status.problem && !running ? "warn" : ""}>{message}</span>
        {showBar && <div className="bar slim"><div className="bar-fill" style={{ width: `${Math.min(100, (100 * live.elapsed) / live.total)}%` }} /></div>}
      </div>
    </section>
  );
}
