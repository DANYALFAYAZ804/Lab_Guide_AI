"use client";
import { useEffect, useState } from "react";
import { api } from "../../lib/api";

export default function HistoryPage() {
  const [rows, setRows] = useState([]); const [err, setErr] = useState("");
  useEffect(() => { api("/api/history").then(setRows).catch((e) => setErr(e.message)); }, []);
  return (
    <>
      <h1 className="page">🕘 Learning history</h1>
      {err && <div className="err">{err}</div>}
      {rows.length === 0 ? <p className="muted">Nothing here yet. Open an equipment, experiment or lesson page.</p> :
        <table><thead><tr><th>Item</th><th>Type</th><th>Viewed</th></tr></thead>
          <tbody>{rows.map((h) => <tr key={h.id}><td>{h.label}</td><td>{h.target_type}</td><td>{h.created_at ? new Date(h.created_at).toLocaleString() : ""}</td></tr>)}</tbody></table>}
    </>
  );
}
