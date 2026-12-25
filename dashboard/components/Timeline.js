"use client";

// Arguments of a tool call in a short form. The time window is the same for every call, so it is left out.
function formatArgs(args) {
  const parts = Object.entries(args || {})
    .filter(([key]) => key !== "start" && key !== "end")
    .map(([key, value]) => `${key}=${typeof value === "object" ? JSON.stringify(value) : value}`);
  return parts.length ? parts.join("  ") : "whole incident window";
}

const formatSize = (chars) => (chars >= 1000 ? `${(chars / 1000).toFixed(1)}k chars` : `${chars} chars`);

function Suspect({ item }) {
  const detail = [item.fault_type, item.confidence].filter(Boolean).join(" · ");
  return (
    <span className="chip">
      suspect #{item.rank}: <strong>{item.service}</strong>
      {detail && ` · ${detail}`}
    </span>
  );
}

function Evidence({ items }) {
  if (!items || items.length === 0) return null;
  return (
    <ul className="evidence">
      {items.map((line, i) => <li key={i}>{line}</li>)}
    </ul>
  );
}

// What a finished stage has to say. The shape of "summary" depends on the stage (see backend/events.py).
function Summary({ card }) {
  const s = card.summary;
  if (!s) return null;

  if (card.step === "triage") {
    return (
      <div className="summary">
        <ol className="suspect-list">
          {(s.suspects || []).map((x, i) => (
            <li key={i}><strong>{x.service}</strong>: {x.reason}</li>
          ))}
        </ol>
        {s.symptoms && s.symptoms.length > 0 && <p className="muted">Symptoms noticed: {s.symptoms.join("; ")}</p>}
      </div>
    );
  }

  if (card.step === "conclude" || card.step === "reconsider") {
    return (
      <div className="summary">
        <p>
          Answer: <strong>{s.answer.service}</strong> · {s.answer.fault_type} · confidence {s.answer.confidence}
        </p>
        <Evidence items={s.evidence} />
      </div>
    );
  }

  if (card.step === "verify") {
    if (s.passed) return <div className="summary"><p className="good">✔ Passed: the checker found nothing to object to.</p></div>;
    return (
      <div className="summary">
        <p className="warn">✘ The checker objected:</p>
        <ul className="evidence">
          {s.objections.map((o, i) => <li key={i}><code>{o.rule}</code> {o.text}</li>)}
        </ul>
      </div>
    );
  }

  // metrics_agent, trace_agent and investigator: a written report
  return (
    <details className="summary">
      <summary>Show the report</summary>
      <pre className="report">{s.report}</pre>
    </details>
  );
}

function Card({ card }) {
  return (
    <article className={`card ${card.status}`}>
      <header>
        <h3>{card.label}</h3>
        <span className="status">{card.status === "running" ? "working…" : "done"}</span>
      </header>

      {card.tools.length > 0 && (
        <ul className="tools">
          {card.tools.map((tool, i) => (
            <li key={i} className={tool.ok ? "" : "failed"}>
              <code>{tool.tool}</code>
              <span className="args">{formatArgs(tool.args)}</span>
              <span className="size">{tool.ok ? formatSize(tool.chars) : `failed: ${tool.error}`}</span>
            </li>
          ))}
        </ul>
      )}

      {card.suspects.length > 0 && (
        <div className="chips">{card.suspects.map((item, i) => <Suspect key={i} item={item} />)}</div>
      )}

      <Summary card={card} />

      {card.status === "done" && card.modelCalls > 0 && (
        <p className="muted small">{card.modelCalls} model call{card.modelCalls === 1 ? "" : "s"} · {card.tokens.toLocaleString()} tokens</p>
      )}
    </article>
  );
}

export default function Timeline({ cards, status }) {
  if (cards.length === 0) {
    return (
      <section className="panel empty">
        {status === "running" ? "Starting…" : "Pick an incident and press “Replay investigation” to watch the agent work."}
      </section>
    );
  }
  return (
    <section className="timeline">
      {cards.map((card) => <Card key={card.id} card={card} />)}
    </section>
  );
}