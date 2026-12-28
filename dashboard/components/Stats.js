"use client";

import { stageOf } from "@/lib/services";

const formatNumber = (n) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : `${n}`);

// A strip of live counters that tick up while the investigation runs.
export default function Stats({ state, stages }) {
  const cards = state.cards;
  const finished = stages.filter((stage) => {
    const mine = cards.filter((card) => stageOf(card.step) === stage);
    return mine.length > 0 && mine.every((card) => card.status === "done");
  }).length;
  const percent = state.status === "done" ? 100 : Math.round((100 * finished) / stages.length);

  const tools = cards.reduce((sum, card) => sum + card.tools.length, 0);
  const modelCalls = cards.reduce((sum, card) => sum + card.modelCalls, 0);
  const tokens = cards.reduce((sum, card) => sum + card.tokens, 0);

  let verdict = { text: "—", cls: "" };
  if (state.done) verdict = state.done.correct.both ? { text: "✔ Correct", cls: "right" } : { text: "✘ Wrong", cls: "wrong" };
  else if (state.status === "running") verdict = { text: "Investigating…", cls: "busy" };

  return (
    <div className="stats">
      <div className="stat wide">
        <span className="stat-label">Progress · {finished}/{stages.length} agents done</span>
        <div className="bar"><div className="bar-fill" style={{ width: `${percent}%` }} /></div>
      </div>
      <div className="stat"><span className="stat-label">Tool calls</span><span className="stat-value">{tools}</span></div>
      <div className="stat"><span className="stat-label">Model calls</span><span className="stat-value">{modelCalls}</span></div>
      <div className="stat"><span className="stat-label">Tokens</span><span className="stat-value">{formatNumber(tokens)}</span></div>
      <div className="stat"><span className="stat-label">Verdict</span><span className={`stat-value verdict-text ${verdict.cls}`}>{verdict.text}</span></div>
    </div>
  );
}
