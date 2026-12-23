"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { api, patch, post } from "../../lib/api";

export default function AdminPage() {
  const [ov, setOv] = useState(null); const [videos, setVideos] = useState([]);
  const [feed, setFeed] = useState([]); const [eq, setEq] = useState([]);
  const [err, setErr] = useState(""); const [msg, setMsg] = useState("");
  const [form, setForm] = useState({ code: "EQ-PHY-001", description: "", reason: "", safety_changed: false });

  async function load() {
    try {
      setOv(await api("/api/admin/overview"));
      setVideos(await api("/api/admin/videos"));
      setFeed(await api("/api/admin/feedback"));
      setEq(await api("/api/equipment"));
    } catch (e) { setErr(e.message); }
  }
  useEffect(() => { load(); }, []);

  async function bump(e) {
    e.preventDefault(); setErr(""); setMsg("");
    try {
      const body = { reason: form.reason, safety_changed: form.safety_changed };
      if (form.description) body.description = form.description;
      const r = await patch(`/api/admin/equipment/${form.code}`, body);
      setMsg(`Published ${r.code} v${r.version}. Safety changed: ${r.safety_changed ? "YES" : "no"}. Videos invalidated → Outdated: ${r.videos_invalidated}.`);
      load();
    } catch (e2) { setErr(e2.message); }
  }

  async function setStatus(v, status) {
    setErr(""); setMsg("");
    try {
      const r = await post(`/api/admin/videos/${v.id}/status`, { status, reason: `Admin set ${status} from dashboard` });
      setMsg(`Video ${r.equipment_code} (${r.language}) → ${status}.`);
      load();
    } catch (e2) { setErr(e2.message); }
  }

  if (!ov && !err) return <p className="muted">Loading admin…</p>;
  return (
    <>
      <h1 className="page">Admin dashboard</h1>
      <p className="muted">Content versions, video statuses and flags. Publishing a new version (especially a safety change) automatically marks affected lessons Outdated.</p>
      {err && <div className="err">{err}</div>}
      {msg && <div className="okbox">{msg}</div>}
      {ov && <div className="grid">
        {[["Published equipment", ov.equipment_published], ["Published experiments", ov.experiments_published],
          ["Active videos", ov.videos_active], ["Outdated videos", ov.videos_outdated],
          ["Flagged videos", ov.videos_flagged], ["Times served (total)", ov.total_times_served],
          ["Open flags", ov.open_flags], ["Users", ov.users]].map(([k, v]) => (
          <div className="card" key={k}><div className="stat">{v}</div><p>{k}</p></div>))}
      </div>}

      <h2 className="sec">Publish new equipment version</h2>
      <form className="card" onSubmit={bump}>
        <label htmlFor="eq">Equipment</label>
        <select id="eq" value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })}>
          {eq.map((x) => <option key={x.code} value={x.code}>{x.name_en} ({x.code} v{x.version})</option>)}
        </select>
        <label htmlFor="desc">New description (optional)</label>
        <textarea id="desc" rows={2} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
        <label htmlFor="reason">Reason for this version</label>
        <input id="reason" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} placeholder="e.g. corrected procedure on page 2" />
        <div className="row" style={{ marginTop: 12 }}>
          <input type="checkbox" id="safety" style={{ width: "auto", minHeight: "auto" }} checked={form.safety_changed}
            onChange={(e) => setForm({ ...form, safety_changed: e.target.checked })} />
          <label htmlFor="safety" style={{ margin: 0 }}>Safety-related change (hard-invalidates videos)</label>
        </div>
        <div style={{ marginTop: 14 }}><button className="btn">Publish new version</button></div>
      </form>

      <h2 className="sec">Video Library management</h2>
      <table><thead><tr><th>Key</th><th>Lang/len</th><th>Status</th><th>Served</th><th>Actions</th></tr></thead>
        <tbody>{videos.map((v) => (
          <tr key={v.id}><td><span className="sourcechip">{v.equipment_code}</span> → <span className="sourcechip">{v.experiment_code || "equipment-only"}</span><br /><span className="muted">{v.flag_reason}</span></td>
            <td>{v.language} · {v.version_type}</td><td><span className={`chip ${v.status}`}>{v.status}</span></td><td>{v.times_served}</td>
            <td><div className="row">
              <Link className="btn secondary" href={`/videos/${v.id}`}>Open</Link>
              {v.status !== "flagged" && <button className="btn secondary" onClick={() => setStatus(v, "flagged")}>Flag</button>}
              {v.status !== "active" && <button className="btn secondary" onClick={() => setStatus(v, "active")}>Reactivate</button>}
              {v.status === "active" && <button className="btn secondary" onClick={() => setStatus(v, "outdated")}>Mark outdated</button>}
            </div></td></tr>))}
        </tbody></table>

      <h2 className="sec">Student flags</h2>
      {feed.length === 0 ? <p className="muted">No flags yet.</p> :
        <table><thead><tr><th>Type</th><th>Reason</th><th>Status</th><th>When</th></tr></thead>
          <tbody>{feed.map((f) => <tr key={f.id}><td>{f.target_type}<br /><span className="sourcechip">{f.target_id.slice(0, 8)}…</span></td><td>{f.reason}</td><td>{f.status}</td><td>{f.created_at ? new Date(f.created_at).toLocaleString() : ""}</td></tr>)}</tbody></table>}
    </>
  );
}
