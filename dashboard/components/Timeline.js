"use client";

import { STAGE_INFO, stageOf } from "@/lib/services";

// Arguments of a tool call in a short form. The time window is the same for every call, so it is left out.
function formatArgs(args) {
  const parts = Object.entries(args || {})
    .filter(([key]) => key !== "start" && key !== "end")
    .map(([key, value]) => `${key}=${typeof value === "object" ? JSON.stringify(value) : value}`);
  return parts.length ? parts.join("  ") : "whole incident window";
}

const ICONS = {
  investigator: "🕵️", triage: "🧭", metrics_agent: "📊", trace_agent: "🔗", conclude: "🧠", reconsider: "🔁", verify: "🛡️",
};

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
    <article className={`card ${card.status}`} data-step={card.step}>
      <header>
        <span className="icon">{ICONS[card.step] || "•"}</span>
        <h3>{card.label}</h3>
        <span className="status">
          {card.status === "running" ? <><span className="pulse" />working…</> : "✔ done"}
        </span>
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

export default function Timeline({ cards, status, selectedStep, onShowAll, mode = "replay" }) {
  if (cards.length === 0) {
    if (status === "running" && mode === "live") {
      return (
        <section className="panel waiting">
          <div className="waiting-icon">📡</div>
          <h2>The shop is broken and customers are using it</h2>
          <p className="muted">Metrics, logs and traces are piling up. When the failure is removed, the agents start. They will be told only the time window, never what you broke.</p>
        </section>
      );
    }
    if (status === "running") return <section className="panel empty">Starting…</section>;
    if (mode === "live") {
      return (
        <section className="panel welcome">
          <h2>Break a real shop, then watch the agents find out why</h2>
          <p className="muted">Everything here is real: the failure is switched on in the running services, and the agents read the monitoring data like an on-call engineer would.</p>
          <div className="welcome-steps">
            <div className="welcome-step"><b>1 · Choose a failure</b>from the list. You see what it is. The agent does not.</div>
            <div className="welcome-step"><b>2 · Press Break now</b>and wait about 2 minutes while data piles up.</div>
            <div className="welcome-step"><b>3 · Watch it solve it</b>and see the answer key (what you broke) at the end.</div>
          </div>
        </section>
      );
    }
    return (
      <section className="panel welcome">
        <h2>Watch an AI agent debug a broken system</h2>
        <p className="muted">Every incident in the list on the left is a real failure that was injected into a running shop made of four services.</p>
        <div className="welcome-steps">
          <div className="welcome-step"><b>1 · Pick an incident</b>from the list, and the agent you want to watch.</div>
          <div className="welcome-step"><b>2 · Press replay</b>to see every tool it calls and every suspect it names.</div>
          <div className="welcome-step"><b>3 · See the verdict</b>and compare with the hidden answer key.</div>
        </div>
      </section>
    );
  }
  const shown = selectedStep ? cards.filter((card) => stageOf(card.step) === selectedStep) : cards;
  return (
    <section className="timeline">
      {selectedStep && (
        <div className="filterbar">
          <span>Showing only: <b>{STAGE_INFO[selectedStep].title}</b></span>
          <button className="linkbutton" onClick={onShowAll}>Show all stages</button>
        </div>
      )}
      {shown.length === 0 && <section className="panel empty">This agent has not started yet.</section>}
      {shown.map((card) => <Card key={card.id} card={card} />)}
    </section>
  );
}
