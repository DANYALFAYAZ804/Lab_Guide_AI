"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "../../lib/api";

export default function LabsPage() {
  const [labs, setLabs] = useState([]); const [err, setErr] = useState("");
  useEffect(() => { api("/api/laboratories").then(setLabs).catch((e) => setErr(e.message)); }, []);
  return (
    <>
      <h1 className="page">Laboratories</h1>
      <p className="muted">Pick a lab to browse its approved equipment and experiments.</p>
      {err && <div className="err">{err}</div>}
      <div className="grid">{labs.map((l) => (
        <div className="card" key={l.id}>
          <h3>{l.name}</h3><p>{l.room}</p>
          <p style={{ marginTop: 8 }}>{l.equipment_count} equipment · {l.experiment_count} experiments</p>
          <div className="row" style={{ marginTop: 10 }}>
            <Link className="btn secondary" href={`/equipment?lab=${l.code}`}>Equipment</Link>
            <Link className="btn secondary" href={`/experiments?lab=${l.code}`}>Experiments</Link>
          </div>
        </div>))}
      </div>
    </>
  );
}
