"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { api, post } from "../../lib/api";

export default function VideosPage() {
  const [items, setItems] = useState([]);
  const [status, setStatus] = useState("active");
  const [lang, setLang] = useState("");
  const [err, setErr] = useState("");
  const [topic, setTopic] = useState("");
  const [tLang, setTLang] = useState("en");
  const [tVer, setTVer] = useState("standard");
  const [tBusy, setTBusy] = useState(false);
  const [tMsg, setTMsg] = useState("");
  const [tErr, setTErr] = useState("");
  const [tLink, setTLink] = useState(null);
  useEffect(() => {
    const qs = new URLSearchParams({ status, language: lang });
    api(`/api/videos?${qs}`).then(setItems).catch((e) => setErr(e.message));
  }, [status, lang]);
  async function genTopic(e) {
    e.preventDefault(); setTBusy(true); setTErr(""); setTMsg(""); setTLink(null);
    try {
      const r = await post("/api/videos/topic", { topic: topic.trim(), language: tLang, version_type: tVer });
      if (r.decision === "clarify") {
        setTErr("This topic matches several approved items: " + (r.options || []).map((o) => o.code).join(", ") + " — open one from the catalogue instead.");
      } else {
        const v = r.video || {};
        setTMsg(r.decision === "serve"
          ? `Lesson already exists — served from the library.`
          : `${r.source === "llm_draft" ? "AI-drafted general lesson created (labelled unreviewed)." : "Approved lesson prepared."} ${r.render?.ok ? "MP4 rendered." : "Script/storyboard record created."}`);
        if (v.id) setTLink({ id: v.id, label: v.kind === "video" ? "▶ Open video lesson" : "Open lesson" });
        const qs = new URLSearchParams({ status, language: lang });
        setItems(await api(`/api/videos?${qs}`));
      }
    } catch (e2) { setTErr(e2.message); } finally { setTBusy(false); }
  }
  return (
    <>
      <h1 className="page">🎬 Video Library</h1>
      <p className="muted">Lessons are matched by Equipment + Experiment + Language + Length. An exact Active match is always served first — duplicates are never generated.</p>
      {err && <div className="err">{err}</div>}
      <form onSubmit={genTopic} className="card" style={{ marginBottom: 16 }}>
        <h3 style={{ marginTop: 0 }}>Any topic lesson</h3>
        <p className="muted">Type any equipment or experiment — even one not in the catalogue yet. Approved matches serve the official record;
          new topics become clearly-labelled AI-draft general lessons (needs an LLM key configured by an admin — see Admin → Provider status).</p>
        <div className="row">
          <input style={{ flex: 1, minWidth: 220 }} placeholder="e.g. Centrifuge, Titration, Vernier caliper…" value={topic} onChange={(e) => setTopic(e.target.value)} required />
          <select value={tLang} onChange={(e) => setTLang(e.target.value)} aria-label="Language">
            <option value="en">English</option><option value="ur">اردو</option><option value="roman-ur">Roman Urdu</option></select>
          <select value={tVer} onChange={(e) => setTVer(e.target.value)} aria-label="Length">
            <option value="standard">Standard</option><option value="short">Short</option><option value="long">Long</option></select>
          <button className="btn" disabled={tBusy || topic.trim().length < 2}>{tBusy ? "Working…" : "Generate lesson"}</button>
        </div>
        {tMsg && <div className="okbox">{tMsg} {tLink && <Link href={`/videos/${tLink.id}`}>{tLink.label}</Link>}</div>}
        {tErr && <div className="err" role="alert">{tErr}</div>}
      </form>
      <div className="toolbar">
        <div><label htmlFor="st">Status</label><select id="st" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="active">Active (servable)</option><option value="outdated">Outdated</option><option value="flagged">Flagged</option><option value="">All</option></select></div>
        <div><label htmlFor="lg">Language</label><select id="lg" value={lang} onChange={(e) => setLang(e.target.value)}>
          <option value="">All languages</option><option value="en">English</option><option value="ur">اردو</option><option value="roman-ur">Roman Urdu</option></select></div>
      </div>
      <table><thead><tr><th>Lesson</th><th>Language / length</th><th>Kind</th><th>Status</th><th>Versions used</th><th>Served</th><th></th></tr></thead>
        <tbody>{items.map((v) => (
          <tr key={v.id}><td><span className="sourcechip">{v.equipment_code}</span> {v.experiment_code ? <>→ <span className="sourcechip">{v.experiment_code}</span></> : "(equipment only)"}</td>
            <td>{v.language} · {v.version_type}</td><td>{v.kind === "script_only" ? "Script/Storyboard" : "Video"}{String(v.provider || "").includes("llm-draft") && <span className="chip" style={{ marginLeft: 6 }}>AI draft</span>}</td>
            <td><span className={`chip ${v.status}`}>{v.status}</span></td>
            <td className="muted">eq v{v.content_versions_used?.equipment ?? "—"}{v.content_versions_used?.experiment ? ` · exp v${v.content_versions_used.experiment}` : ""}</td>
            <td>{v.times_served}</td>
            <td><Link className="btn secondary" href={`/videos/${v.id}`}>Open</Link></td></tr>))}
        </tbody></table>
      {items.length === 0 && <p className="muted">No lessons with these filters. Ask the assistant — it will check the library first, then offer the script/storyboard fallback if needed.</p>}
    </>
  );
}
