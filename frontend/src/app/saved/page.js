"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "../../lib/api";

export default function SavedPage() {
  const [rows, setRows] = useState([]); const [err, setErr] = useState("");
  useEffect(() => { api("/api/saved").then(setRows).catch((e) => setErr(e.message)); }, []);
  return (
    <>
      <h1 className="page">🔖 Saved resources</h1>
      {err && <div className="err">{err}</div>}
      {rows.length === 0 ? <p className="muted">No saved items yet — use “Save” on equipment, experiment or lesson pages.</p> :
        <div className="grid">{rows.map((r) => {
          const it = r.item || {};
          const href = r.target_type === "equipment" ? `/equipment/${it.code}` : r.target_type === "experiment" ? `/experiments/${it.code}` : `/videos/${it.id}`;
          return <Link className="card" key={r.id} href={href} style={{ color: "inherit" }}>
            <h3>{it.name_en || it.name || it.id}</h3><p>{r.target_type}{it.description ? ` · ${it.description}` : ""}</p></Link>;
        })}</div>}
    </>
  );
}
