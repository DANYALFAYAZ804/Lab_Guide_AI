"use client";
import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { api } from "../../lib/api";

function Inner() {
  const params = useSearchParams();
  const [items, setItems] = useState([]);
  const [q, setQ] = useState(""); const [cat, setCat] = useState(""); const [err, setErr] = useState("");
  const lab = params.get("lab") || "";
  async function load() {
    try {
      const qs = new URLSearchParams({ q, category: cat, laboratory_code: lab });
      setItems(await api(`/api/equipment?${qs}`));
    } catch (e) { setErr(e.message); }
  }
  useEffect(() => { load(); /* eslint-disable-next-line */ }, []);
  const cats = [...new Set(items.map((i) => i.category).filter(Boolean))];
  return (
    <>
      <h1 className="page">Equipment library</h1>
      <p className="muted">All items below are <strong>Published</strong> in the approved database.{lab && <> Showing lab: <span className="sourcechip">{lab}</span></>}</p>
      {err && <div className="err">{err}</div>}
      <form className="toolbar" onSubmit={(e) => { e.preventDefault(); load(); }}>
        <div className="grow"><label htmlFor="q">Search name / alias / code</label><input id="q" value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. centrifuge, khurdabeen, EQ-PHY-003" /></div>
        <div><label htmlFor="cat">Category</label><select id="cat" value={cat} onChange={(e) => setCat(e.target.value)}>
          <option value="">All categories</option>{cats.map((c) => <option key={c} value={c}>{c}</option>)}</select></div>
        <button className="btn" type="submit">Search</button>
      </form>
      <div className="grid">{items.map((e) => (
        <Link className="card" key={e.id} href={`/equipment/${e.code}`} style={{ color: "inherit" }}>
          <h3>{e.name_en}</h3><p>{e.description}</p>
          <div className="row" style={{ marginTop: 8 }}><span className={`chip ${e.safety_level}`}>{e.safety_level} risk</span><span className="chip">{e.category}</span><span className="sourcechip">{e.code} v{e.version}</span></div>
        </Link>))}
      </div>
      {items.length === 0 && <p className="muted">No published equipment matches. Try a different search — the assistant can also suggest the closest approved alternatives.</p>}
    </>
  );
}
export default function EquipmentPage() { return <Suspense><Inner /></Suspense>; }
