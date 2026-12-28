"use client";

function Mark({ ok }) {
  return ok ? <span className="good">✔ correct</span> : <span className="warn">✘ wrong</span>;
}

export default function AnswerCard({ answer, done, status, error, live }) {
  if (status === "error") {
    return (
      <section className="panel error-box">
        <h2>Something went wrong</h2>
        <p>{error}</p>
      </section>
    );
  }

  if (!answer) {
    return (
      <section className="panel">
        <h2>Answer</h2>
        <p className="muted">{status === "running" ? (live ? "Waiting for the agents. They start after the failure has been removed." : "The agent is still investigating…") : status === "stopped" ? "Stopped before an answer." : "No investigation yet."}</p>
      </section>
    );
  }

  const first = answer.first_answer;
  return (
    <section className="panel">
      {done && (
        <div className={`verdict ${done.correct.both ? "right" : "wrong"}`}>
          {done.correct.both ? "✔ The agent found the real cause" : "✘ The agent got it wrong"}
          <small>{live ? "You broke" : "Real cause"}: {done.key.service} · {done.key.fault_type}</small>
        </div>
      )}

      <h2>Answer</h2>
      <p className="big">{answer.service}</p>
      <div className="pills">
        <span className="pill">{answer.fault_type}</span>
        <span className={`pill ${answer.confidence}`}>confidence: {answer.confidence}</span>
      </div>

      {answer.evidence.length > 0 && (
        <>
          <h3>Evidence</h3>
          <ul className="evidence">{answer.evidence.map((line, i) => <li key={i}>{line}</li>)}</ul>
        </>
      )}

      {answer.revised && first && (
        <p className="note">
          The checker objected to the first answer ({first.service}, {first.fault_type}), so the lead engineer reconsidered.
        </p>
      )}
      {answer.unresolved.length > 0 && (
        <p className="note">Objections still open at the end: {answer.unresolved.join(", ")}</p>
      )}

      {done && (
        <div className="key">
          <h3>{live ? "What you broke (the agent was never told)" : "Answer key (hidden until now)"}</h3>
          <p>Service <Mark ok={done.correct.service} /> · Fault type <Mark ok={done.correct.fault_type} /></p>
          {done.usage && done.usage.model_calls > 0 && (
            <p className="muted small">
              {done.usage.model_calls} model calls ·{" "}
              {((done.usage.prompt_tokens || 0) + (done.usage.answer_tokens || 0) + (done.usage.thinking_tokens || 0)).toLocaleString()} tokens
            </p>
          )}
        </div>
      )}
    </section>
  );
}
