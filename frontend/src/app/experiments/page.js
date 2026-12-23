"use client";
import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { api } from "../../lib/api";

function Inner() {
  const params = useSearchParams();
  const lab = params.get("lab") || "";
  const [items, setItems] = useState([]); const [q, setQ] = useState(""); const [err, setErr] = useState("");
  async function load() {
    try { setItems(await api(`/api/experiments?q=${encodeURIComponent(q)}&laboratory_code=${lab}`)); }
    catch (e) { setErr(e.message); }
  }
  useEffect(() => { load(); /* eslint-disable-next-line */ }, []);
  return (
    <>
      <h1 className="page">Experiments</h1>
      {lab && <p className="muted">Showing lab: <span className="sourcechip">{lab}</span></p>}
      {err && <div className="err">{err}</div>}
      <form className="toolbar" onSubmit={(e) => { e.preventDefault(); load(); }}>
        <div className="grow"><label htmlFor="q">Search experiments</label><input id="q" value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. pH, centrifuge separation" /></div>
        <button className="btn" type="submit">Search</button>
      </form>
      <div className="grid">{items.map((e) => (
        <Link className="card" key={e.id} href={`/experiments/${e.code}`} style={{ color: "inherit" }}>
          <h3>{e.name}</h3><p>{e.objective}</p>
          <div className="row" style={{ marginTop: 8 }}><span className="sourcechip">{e.code} v{e.version}</span>{e.estimated_duration_minutes && <span className="chip">~{e.estimated_duration_minutes} min</span>}</div>
        </Link>))}
      </div>
      {items.length === 0 && <p className="muted">No published experiments match.</p>}
    </>
  );
}
export default function ExperimentsPage() { return <Suspense><Inner /></Suspense>; }
