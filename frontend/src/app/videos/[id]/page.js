"use client";
import { use, useEffect, useState } from "react";
import Link from "next/link";
import { api, downloadFile, post } from "../../../lib/api";
import SafetyCard from "../../../components/SafetyCard";
import SpeakButton from "../../../components/SpeakButton";
import Quiz from "../../../components/Quiz";

export default function VideoDetail({ params }) {
  const { id } = use(params);
  const [d, setD] = useState(null); const [err, setErr] = useState("");
  const [flagged, setFlagged] = useState(false); const [saved, setSaved] = useState(false);
  useEffect(() => {
    (async () => {
      try {
        setD(await api(`/api/videos/${id}`));
        if (d?.status) return;
        await post(`/api/videos/${id}/access`, {}).catch(() => {});
      } catch (e) { setErr(e.message); }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);
  if (err) return <div className="err">{err}</div>;
  if (!d) return <p className="muted">Loading lesson…</p>;
  const exp = d.explanation || {};
  return (
    <>
      <p style={{ marginTop: 22 }}><Link href="/videos">← Video Library</Link></p>
      <h1 className="page">{d.equipment_code}{d.experiment_code ? ` → ${d.experiment_code}` : ""}</h1>
      <div className="row">
        <span className={`chip ${d.status}`}>{d.status}</span><span className="chip">{d.language} · {d.version_type}</span>
        <span className="chip">{d.kind === "script_only" ? "Script / storyboard lesson" : "Video"}</span>
        <span className="chip">served {d.times_served}×</span>
        <button className="btn secondary" onClick={async () => { await post("/api/saved", { target_type: "video", target_code: d.id }); setSaved(true); }}>{saved ? "✓ Saved" : "🔖 Save"}</button>
        {!flagged && d.status === "active" && (
          <button className="btn secondary" onClick={async () => { await post("/api/feedback", { target_type: "video", target_id: d.id, reason: "Reported by student from lesson page" }); setFlagged(true); }}>
            ⚑ Report a problem</button>)}
      </div>
      {flagged && <div className="okbox">Thank you — this lesson is now flagged and removed from serving until staff review it.</div>}
      {d.kind === "script_only" && (
        <div className="disclose" style={{ marginTop: 14 }}>
          This is a complete <strong>script + storyboard</strong> lesson record. Rendered video (MP4) is not enabled in this
          environment, and the system does not pretend otherwise. In production, verified rendering fills this same record.
        </div>)}
      <div className="row" style={{ marginTop: 14 }}>
        <SpeakButton text={(d.scenes || []).map((s) => `${s.title}. ${s.narration}`).join(" ")} language={d.language} label="🔊 Listen to narration" />
        <button className="btn secondary" onClick={() => downloadFile(`/api/videos/${d.id}/script.json`, `labguide-${d.equipment_code}-script.json`)}>⬇ Script JSON</button>
        {(d.subtitles || []).map((s) => (
          <button key={s.language} className="btn secondary" onClick={() => downloadFile(`/api/videos/${d.id}/subtitles.vtt?lang=${s.language}`, `subtitles-${s.language}.vtt`)}>⬇ Subtitles {s.language}</button>
        ))}
      </div>
      {exp.safety && <SafetyCard safety={exp.safety} equipmentCode={d.equipment_code} />}
      <h2 className="sec">Storyboard &amp; narration script</h2>
      {(d.scenes || []).map((s) => (
        <article className="scene" key={s.scene}>
          <h4>Scene {s.scene}: {s.title} <span className="muted">({s.duration})</span></h4>
          <p><strong>Visual:</strong> {s.visual}</p>
          <p><strong>Narration:</strong> {s.narration}</p>
          <p className="muted"><strong>On-screen text:</strong> {s.on_screen_text}</p>
          {s.safety_callout && <div className="disclose">⚠ Safety: {s.safety_callout}</div>}
          <p className="muted"><strong>Transition:</strong> {s.transition} · <strong>Production:</strong> {s.production_notes}</p>
        </article>))}
      {(d.subtitles || []).map((s) => (
        <details key={s.language}><summary><strong>Subtitles / transcript — {s.language}</strong> (WebVTT)</summary>
          <pre className="vtt">{s.vtt}</pre></details>))}
      {d.experiment_code && <Quiz fetchPath={`/api/experiments/${d.experiment_code}/questions`} title="Review questions for this lesson" />}
      {exp.equipment && <><h2 className="sec">About the equipment</h2><p>{exp.equipment.description}</p>
        {exp.equipment.working_principle && <p><strong>Working principle:</strong> {exp.equipment.working_principle}</p>}</>}
    </>
  );
}
