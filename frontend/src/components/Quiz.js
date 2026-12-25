"use client";
import { useEffect, useState } from "react";
import { api } from "../lib/api";

/** Practice questions generated ONLY from approved DB fields (backend /questions endpoints). */
export default function Quiz({ fetchPath, title = "Practice questions" }) {
  const [qs, setQs] = useState(null);
  const [picked, setPicked] = useState({});
  const [checked, setChecked] = useState({});
  const [err, setErr] = useState("");

  useEffect(() => {
    api(fetchPath).then((d) => setQs(d.questions || [])).catch((e) => setErr(e.message));
  }, [fetchPath]);

  if (err) return null;
  if (qs === null) return <p className="muted">Preparing practice questions…</p>;
  if (!qs.length) return <p className="muted">No practice questions available for this record yet.</p>;
  const total = qs.filter((q) => q.answer).length;
  const correct = qs.filter((q) => checked[q.id] && picked[q.id] === q.answer).length;
  return (
    <section aria-label={title}>
      <h2 className="sec">{title} {total > 0 && <span className="chip">{correct}/{total} correct</span>}</h2>
      <p className="muted">Generated from the approved record — pick an answer, then check.</p>
      {qs.map((q, qi) => (
        <div className="card" key={q.id + qi} style={{ marginBottom: 12 }}>
          <p><strong>Q{qi + 1}. {q.question}</strong></p>
          {q.options.map((opt, oi) => {
            const isPicked = picked[q.id] === opt;
            const isAnswer = opt === q.answer;
            let cls = "opt";
            if (checked[q.id] && isAnswer) cls += " selected";
            else if (checked[q.id] && isPicked) cls += " selected";
            return (
              <button key={oi} className={cls} style={{ display: "block", margin: "6px 0", textAlign: "left" }}
                disabled={checked[q.id] || !q.answer}
                onClick={() => setPicked({ ...picked, [q.id]: opt })}>
                {opt}{checked[q.id] && isAnswer ? " ✓" : ""}{checked[q.id] && isPicked && !isAnswer ? " ✗" : ""}
              </button>
            );
          })}
          {!q.answer && <div className="disclose">{q.explanation}</div>}
          {q.answer && !checked[q.id] && (
            <button className="btn secondary" disabled={!picked[q.id]}
              onClick={() => setChecked({ ...checked, [q.id]: true })}>Check answer</button>)}
          {q.answer && checked[q.id] && (
            <div className={picked[q.id] === q.answer ? "okbox" : "err"}>
              {picked[q.id] === q.answer ? "Correct! " : "Not quite. "}{q.explanation}
              {q.source?.equipment_code && <span className="sourcechip"> {q.source.equipment_code} v{q.source.equipment_version}</span>}
            </div>)}
        </div>
      ))}
    </section>
  );
}
