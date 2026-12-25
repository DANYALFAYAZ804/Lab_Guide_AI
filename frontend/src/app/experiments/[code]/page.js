"use client";
import { use, useEffect, useState } from "react";
import Link from "next/link";
import { api, post } from "../../../lib/api";
import SafetyCard from "../../../components/SafetyCard";
import Quiz from "../../../components/Quiz";

export default function ExperimentDetail({ params }) {
  const { code } = use(params);
  const [d, setD] = useState(null); const [err, setErr] = useState(""); const [saved, setSaved] = useState(false);
  useEffect(() => { api(`/api/experiments/${code}`).then(setD).catch((e) => setErr(e.message)); }, [code]);
  if (err) return <div className="err">{err}</div>;
  if (!d) return <p className="muted">Loading approved record…</p>;
  return (
    <>
      <p style={{ marginTop: 22 }}><Link href="/experiments">← Experiments</Link></p>
      <h1 className="page">{d.name}</h1>
      <div className="row"><span className="sourcechip">{d.code} · v{d.version}</span>
        {d.estimated_duration_minutes && <span className="chip">~{d.estimated_duration_minutes} minutes</span>}
        <button className="btn secondary" onClick={async () => { await post("/api/saved", { target_type: "experiment", target_code: d.code }); setSaved(true); }}>{saved ? "✓ Saved" : "🔖 Save"}</button>
        <Link className="btn" href="/assistant">Ask about this experiment</Link></div>
      {(d.safety_blocks || []).map((s) => <SafetyCard key={s.equipment_code} safety={s} equipmentCode={s.equipment_code} />)}
      <h2 className="sec">Objective</h2><p>{d.objective}</p>
      <h2 className="sec">Required materials &amp; apparatus</h2>
      {d.materials && d.materials.length ? <ul>{d.materials.map((m, i) => <li key={i}>{typeof m === "string" ? m : m.name}</li>)}</ul>
        : <div className="disclose">Materials are not recorded yet — ask your instructor/lab technician.</div>}
      <h2 className="sec">Procedure (approved steps)</h2>
      {d.steps && d.steps.length ? d.steps.map((s) => (
        <div className="step" key={s.order}>
          <h4>Step {s.order}: {s.title}</h4><p style={{ margin: 0 }}>{s.detail}</p>
          {s.why && <div className="why"><strong>Why:</strong> {s.why}</div>}
          {s.safety_note && <div className="disclose">⚠ {s.safety_note}</div>}
        </div>)) : <div className="disclose">The approved procedure is not recorded yet, so no operating steps are shown. Ask your instructor/lab technician.</div>}
      {d.safety_notes && <><h2 className="sec">Safety notes</h2><p>{d.safety_notes}</p></>}
      <h2 className="sec">Expected results / observations</h2><p>{d.expected_results || "Not recorded yet."}</p>
      {d.formulas && d.formulas.length > 0 && <><h2 className="sec">Formulas</h2><ul>{d.formulas.map((f, i) => <li key={i}><code>{f.formula}</code>{f.note ? ` — ${f.note}` : ""}</li>)}</ul></>}
      {d.calculations && <><h2 className="sec">Calculations</h2><p>{d.calculations}</p></>}
      {d.common_mistakes && d.common_mistakes.length > 0 && <><h2 className="sec">Common mistakes</h2>
        <table><thead><tr><th>Mistake</th><th>Cause</th><th>Prevention</th></tr></thead>
        <tbody>{d.common_mistakes.map((m, i) => <tr key={i}><td>{m.mistake}</td><td>{m.cause}</td><td>{m.prevention}</td></tr>)}</tbody></table></>}
      <Quiz fetchPath={`/api/experiments/${d.code}/questions`} title="Practice questions — check yourself" />
      <h2 className="sec">Equipment used</h2>
      <div className="grid">{(d.equipment || []).map((e) => (
        <Link className="card" key={e.code} href={`/equipment/${e.code}`} style={{ color: "inherit" }}><h3>{e.name_en}</h3><p>{e.role} · {e.quantity_note}</p></Link>))}
      </div>
    </>
  );
}
