"use client";

function Mark({ ok }) {
  return ok ? <span className="good">✔ correct</span> : <span className="warn">✘ wrong</span>;
}

export default function AnswerCard({ answer, done, status, error }) {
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
        <p className="muted">{status === "running" ? "The agent is still investigating…" : status === "stopped" ? "Stopped before an answer." : "No investigation yet."}</p>
      </section>
    );
  }

  const first = answer.first_answer;
  return (
    <section className="panel">
      <h2>Answer</h2>
      <p className="big">{answer.service}</p>
      <p>
        Fault: <strong>{answer.fault_type}</strong> · confidence <strong>{answer.confidence}</strong>
      </p>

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
          <h3>Answer key (hidden until now)</h3>
          <p>
            Real cause: <strong>{done.key.service}</strong> · <strong>{done.key.fault_type}</strong>
          </p>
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