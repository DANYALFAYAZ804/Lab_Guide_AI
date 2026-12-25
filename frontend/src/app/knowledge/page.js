"use client";
import { useState } from "react";
import Link from "next/link";
import { api } from "../../lib/api";

export default function KnowledgePage() {
  const [q, setQ] = useState("");
  const [results, setResults] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  async function search(e) {
    e.preventDefault(); setBusy(true); setErr("");
    try { setResults((await api(`/api/knowledge/search?q=${encodeURIComponent(q)}`)).results); }
    catch (e2) { setErr(e2.message); } finally { setBusy(false); }
  }
  return (
    <>
      <h1 className="page">📚 Approved knowledge search</h1>
      <p className="muted">Searches only staff-approved records and documents (hybrid keyword + semantic-style ranking, with citations). Nothing here is invented — if it isn't approved, it won't be found.</p>
      {err && <div className="err">{err}</div>}
      <form className="toolbar" onSubmit={search}>
        <div className="grow"><label htmlFor="kq">Search approved content</label>
          <input id="kq" value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. centrifuge balance tubes, pH calibration buffer" /></div>
        <button className="btn" disabled={busy || q.trim().length < 2}>{busy ? "Searching…" : "Search"}</button>
      </form>
      {results && results.length === 0 && <p className="muted">No approved content matched. Try different words, or ask the assistant.</p>}
      {(results || []).map((r) => (
        <article className="card" key={r.chunk_id} style={{ marginBottom: 12 }}>
          <div className="row">
            <span className="sourcechip">{r.source_code}</span>
            <span className="chip">{r.source_type} · v{r.content_version}</span>
            <span className="chip">{r.language}</span>
            <span className="muted">relevance {r.fusion_score}</span>
          </div>
          <p style={{ marginTop: 8 }}>{r.text}</p>
          <p className="muted">{r.retrieval}</p>
          {r.source_type === "equipment" && <Link className="btn secondary" href={`/equipment/${r.source_code}`}>Open equipment →</Link>}
          {r.source_type === "experiment" && <Link className="btn secondary" href={`/experiments/${r.source_code}`}>Open experiment →</Link>}
        </article>
      ))}
    </>
  );
}
