"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api, getToken, getUser } from "../../lib/api";

export default function Dashboard() {
  const router = useRouter();
  const [labs, setLabs] = useState([]); const [eq, setEq] = useState([]);
  const [exps, setExps] = useState([]); const [hist, setHist] = useState([]);
  const [notes, setNotes] = useState([]);
  const [err, setErr] = useState("");
  useEffect(() => {
    if (!getToken()) { router.push("/login"); return; }
    (async () => {
      try {
        setLabs(await api("/api/laboratories"));
        setEq(await api("/api/equipment"));
        setExps(await api("/api/experiments"));
        setHist(await api("/api/history"));
        setNotes(await api("/api/notifications"));
      } catch (e) { setErr(e.message); }
    })();
  }, [router]);
  const user = getUser();
  return (
    <>
      <h1 className="page">Welcome{user ? `, ${user.full_name || user.email}` : ""} 👋</h1>
      <p className="muted">Continue learning, or ask the assistant about any equipment or experiment.</p>
      {err && <div className="err">{err}</div>}
      <div className="row" style={{ margin: "14px 0" }}>
        <Link className="btn" href="/assistant">🤖 Ask the Lab Assistant</Link>
        <Link className="btn secondary" href="/videos">🎬 Video Library</Link>
        <Link className="btn secondary" href="/saved">🔖 Saved</Link>
        <Link className="btn secondary" href="/history">🕘 History</Link>
        <Link className="btn secondary" href="/knowledge">📚 Knowledge search</Link>
        <Link className="btn secondary" href="/notifications">🔔 Notifications{notes.some((n) => !n.is_read) ? ` (${notes.filter((n) => !n.is_read).length})` : ""}</Link>
      </div>
      <h2 className="sec">Your laboratories</h2>
      <div className="grid">{labs.map((l) => (
        <Link className="card" key={l.id} href={`/equipment?lab=${l.code}`} style={{ color: "inherit" }}>
          <h3>{l.name}</h3><p>{l.room} · {l.equipment_count} equipment · {l.experiment_count} experiments</p>
        </Link>))}
      </div>
      <h2 className="sec">Equipment in the approved catalogue</h2>
      <div className="grid">{eq.map((e) => (
        <Link className="card" key={e.id} href={`/equipment/${e.code}`} style={{ color: "inherit" }}>
          <h3>{e.name_en}</h3><p>{e.description}</p>
          <div className="row" style={{ marginTop: 8 }}><span className={`chip ${e.safety_level}`}>{e.safety_level} risk</span><span className="sourcechip">{e.code} v{e.version}</span></div>
        </Link>))}
      </div>
      <h2 className="sec">Experiments</h2>
      <div className="grid">{exps.map((e) => (
        <Link className="card" key={e.id} href={`/experiments/${e.code}`} style={{ color: "inherit" }}>
          <h3>{e.name}</h3><p>{e.objective}</p>
          <div className="row" style={{ marginTop: 8 }}><span className="sourcechip">{e.code} v{e.version}</span>{e.estimated_duration_minutes && <span className="chip">~{e.estimated_duration_minutes} min</span>}</div>
        </Link>))}
      </div>
      {notes.length > 0 && <>
        <h2 className="sec">Latest notifications</h2>
        {notes.slice(0, 3).map((n) => (
          <div className="card" key={n.id} style={{ marginBottom: 8 }}>
            <strong>{n.title}</strong> <span className="muted">{n.body}</span>
            {n.link && <> <Link href={n.link}>Open →</Link></>}
          </div>))}
      </>}
      <h2 className="sec">Recently viewed</h2>
      {hist.length === 0 ? <p className="muted">Nothing yet — open an equipment or experiment page and it will appear here.</p> :
        <table><thead><tr><th>Item</th><th>Type</th><th>When</th></tr></thead>
          <tbody>{hist.slice(0, 8).map((h) => <tr key={h.id}><td>{h.label}</td><td>{h.target_type}</td><td>{h.created_at ? new Date(h.created_at).toLocaleString() : ""}</td></tr>)}</tbody></table>}
    </>
  );
}
