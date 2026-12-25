"use client";
import { use, useEffect, useState } from "react";
import Link from "next/link";
import { api, post } from "../../../lib/api";
import SafetyCard from "../../../components/SafetyCard";
import Quiz from "../../../components/Quiz";

export default function EquipmentDetail({ params }) {
  const { code } = use(params);
  const [d, setD] = useState(null); const [err, setErr] = useState(""); const [saved, setSaved] = useState(false);
  useEffect(() => { api(`/api/equipment/${code}`).then(setD).catch((e) => setErr(e.message)); }, [code]);
  if (err) return <div className="err">{err}</div>;
  if (!d) return <p className="muted">Loading approved record…</p>;
  const specs = Object.entries(d.specifications || {});
  return (
    <>
      <p style={{ marginTop: 22 }}><Link href="/equipment">← Equipment library</Link></p>
      <h1 className="page">{d.name_en}</h1>
      <div className="row"><span className="sourcechip">{d.code} · v{d.version}</span><span className="chip">{d.category}</span>
        {d.name_ur && <span className="chip" lang="ur">{d.name_ur}</span>}
        <button className="btn secondary" onClick={async () => { await post("/api/saved", { target_type: "equipment", target_code: d.code }); setSaved(true); }}>
          {saved ? "✓ Saved" : "🔖 Save"}</button>
        <Link className="btn" href="/assistant">Ask about this</Link>
      </div>
      <SafetyCard safety={d.safety} equipmentCode={d.code} />
      <h2 className="sec">Purpose</h2><p>{d.description}</p>
      <h2 className="sec">Main parts and what each one does</h2>
      {d.components.length ? <table><thead><tr><th>Part</th><th>Function</th><th>Why it matters</th></tr></thead>
        <tbody>{d.components.map((c, i) => <tr key={i}><td><strong>{c.name}</strong></td><td>{c.function}</td><td>{c.why_it_matters}</td></tr>)}</tbody></table>
        : <p className="muted">Parts are not recorded in the approved database yet.</p>}
      <h2 className="sec">Working principle</h2>
      {d.working_principle ? <p>{d.working_principle}</p> : <div className="disclose">Working principle is not recorded yet — ask your instructor/lab technician. I won&apos;t invent it.</div>}
      <h2 className="sec">Specifications</h2>
      {specs.length ? <table><tbody>{specs.map(([k, v]) => <tr key={k}><td><strong>{k}</strong></td><td>{String(v)}</td></tr>)}</tbody></table>
        : <div className="disclose">Specifications are not recorded in the approved database yet for this equipment. Ask your instructor/lab technician — disclosed rather than guessed.</div>}
      <h2 className="sec">Known as</h2><p>{(d.aliases || []).join(", ") || "—"}</p>
      <Quiz fetchPath={`/api/equipment/${d.code}/questions`} title="Practice questions — check yourself" />
      <h2 className="sec">Related experiments</h2>
      {d.experiments && d.experiments.length ? <div className="grid">{d.experiments.map((x) => (
        <Link className="card" key={x.code} href={`/experiments/${x.code}`} style={{ color: "inherit" }}><h3>{x.name}</h3><p className="sourcechip">{x.code} v{x.version}</p></Link>))}
      </div> : <p className="muted">No published experiments are linked yet.</p>}
    </>
  );
}
