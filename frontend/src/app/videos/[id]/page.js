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
  const [pb, setPb] = useState(null); const [pbErr, setPbErr] = useState("");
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
  useEffect(() => {
    if (!d || d.kind !== "video") return;
    api(`/api/videos/${d.id}/playback-url`)
      .then(setPb)
      .catch((e) => setPbErr(e.message));
  }, [d]);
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
      {String(d.provider || "").includes("llm-draft") && (
        <div className="disclose" style={{ marginTop: 14 }}>
          ⚠ <strong>AI-drafted general lesson.</strong> This topic was not in the approved lab database when it was generated,
          so this lesson is a labelled draft — <strong>not</strong> an approved record. Always follow your official lab SOP
          and your instructor&apos;s guidance, and ask staff before using any equipment. Staff can review and promote it in Admin.
        </div>)}
      {d.kind === "script_only" && (
        <div className="disclose" style={{ marginTop: 14 }}>
          This is a complete <strong>script + storyboard</strong> lesson record, not a video. A narrated MP4 is only
          rendered when the server has ffmpeg + Pillow + a pilot-verified TTS voice enabled
          (<code>ENABLE_EDGE_TTS=1</code>, see Admin → Provider status and docs/11–12) — the system does not pretend
          otherwise. Use <strong>Listen to narration</strong> below for now; once an admin enables rendering,
          generating this topic again <strong>automatically upgrades this same lesson to MP4</strong>.
          {d.render_reason && (<> Renderer unavailable reason: <strong>{d.render_reason}</strong></>)}
        </div>)}
      {d.kind === "video" && (
        <div style={{ marginTop: 16 }}>
          {pb ? (
            <video controls playsInline preload="metadata"
              style={{ width: "100%", maxWidth: 880, borderRadius: 12, background: "#000", display: "block" }}
              src={pb.url}>
              {(d.subtitles || []).map((s, i) => (
                <track key={s.language} kind="subtitles" label={s.language} srcLang={s.language.split("-")[0]}
                  src={`/api/videos/${d.id}/subtitles.vtt?token=${pb.token}`} default={i === 0} />
              ))}
              Your browser does not support HTML5 video. Download the MP4 below instead.
            </video>
          ) : pbErr ? (
            <div className="err">Could not load the video player: {pbErr}</div>
          ) : <p className="muted">Loading video player…</p>}
          <p className="muted" style={{ marginTop: 6 }}>
            Narrated lesson video{d.duration_seconds ? ` · ${Math.floor(d.duration_seconds / 60)}:${String(d.duration_seconds % 60).padStart(2, "0")}` : ""}
            {d.provider ? ` · rendered by ${d.provider}` : ""}. Subtitles are timed to the narration audio.
          </p>
        </div>)}
      {d.kind === "video" && (
        <div className="row" style={{ marginTop: 8 }}>
          <button className="btn secondary" onClick={() => downloadFile(`/api/videos/${d.id}/file`, `labguide-${d.equipment_code}-lesson.mp4`)}>⬇ Download MP4</button>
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
