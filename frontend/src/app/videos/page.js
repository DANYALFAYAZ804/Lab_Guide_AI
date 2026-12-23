"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "../../lib/api";

export default function VideosPage() {
  const [items, setItems] = useState([]);
  const [status, setStatus] = useState("active");
  const [lang, setLang] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => {
    const qs = new URLSearchParams({ status, language: lang });
    api(`/api/videos?${qs}`).then(setItems).catch((e) => setErr(e.message));
  }, [status, lang]);
  return (
    <>
      <h1 className="page">🎬 Video Library</h1>
      <p className="muted">Lessons are matched by Equipment + Experiment + Language + Length. An exact Active match is always served first — duplicates are never generated.</p>
      {err && <div className="err">{err}</div>}
      <div className="toolbar">
        <div><label htmlFor="st">Status</label><select id="st" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="active">Active (servable)</option><option value="outdated">Outdated</option><option value="flagged">Flagged</option><option value="">All</option></select></div>
        <div><label htmlFor="lg">Language</label><select id="lg" value={lang} onChange={(e) => setLang(e.target.value)}>
          <option value="">All languages</option><option value="en">English</option><option value="ur">اردو</option><option value="roman-ur">Roman Urdu</option></select></div>
      </div>
      <table><thead><tr><th>Lesson</th><th>Language / length</th><th>Kind</th><th>Status</th><th>Versions used</th><th>Served</th><th></th></tr></thead>
        <tbody>{items.map((v) => (
          <tr key={v.id}><td><span className="sourcechip">{v.equipment_code}</span> {v.experiment_code ? <>→ <span className="sourcechip">{v.experiment_code}</span></> : "(equipment only)"}</td>
            <td>{v.language} · {v.version_type}</td><td>{v.kind === "script_only" ? "Script/Storyboard" : "Video"}</td>
            <td><span className={`chip ${v.status}`}>{v.status}</span></td>
            <td className="muted">eq v{v.content_versions_used?.equipment ?? "—"}{v.content_versions_used?.experiment ? ` · exp v${v.content_versions_used.experiment}` : ""}</td>
            <td>{v.times_served}</td>
            <td><Link className="btn secondary" href={`/videos/${v.id}`}>Open</Link></td></tr>))}
        </tbody></table>
      {items.length === 0 && <p className="muted">No lessons with these filters. Ask the assistant — it will check the library first, then offer the script/storyboard fallback if needed.</p>}
    </>
  );
}
