"use client";
import { useCallback, useEffect, useState } from "react";
import { api, post } from "../../lib/api";

const SEV = { critical: "flagged", high: "flagged", medium: "outdated", low: "active" };

export default function QaPage() {
  const [sessions, setSessions] = useState([]);
  const [detail, setDetail] = useState(null);
  const [baseUrl, setBaseUrl] = useState("http://127.0.0.1:3000");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const loadSessions = useCallback(async () => {
    try { setSessions(await api("/api/admin/qa/sessions")); } catch (e) { setErr(e.message); }
  }, []);
  useEffect(() => { loadSessions(); }, [loadSessions]);

  async function openSession(id) {
    setErr("");
    try { setDetail(await api(`/api/admin/qa/sessions/${id}`)); }
    catch (e) { setErr(e.message); }
  }
  async function runAudit() {
    setBusy(true); setErr(""); setMsg("");
    try {
      const s = await post("/api/admin/qa/run", { base_url: baseUrl });
      setMsg(`Audit complete: score ${s.score_total}/100 across ${Object.keys(s.scores?.scores || {}).length} categories.`);
      await loadSessions();
      await openSession(s.id);
    } catch (e) { setErr(`Audit failed: ${e.message} — is the frontend running on ${baseUrl}?`); }
    finally { setBusy(false); }
  }
  async function suggestFix(f) {
    await post(`/api/admin/qa/findings/${f.id}/fix-suggestion`, { suggestion: f.recommendation });
    setMsg("Fix suggestion recorded for: " + f.title);
    if (detail) openSession(detail.id);
  }
  async function verify(f) {
    const r = await post(`/api/admin/qa/findings/${f.id}/verify`, {});
    setMsg(r.passed ? `✓ Verified fixed: ${f.title}` : `✗ Not yet verified: ${r.notes}`);
    if (detail) openSession(detail.id);
  }

  const cats = detail?.scores?.scores ? Object.entries(detail.scores.scores) : [];
  return (
    <>
      <h1 className="page">🌐 Website Quality Audit</h1>
      <p className="muted">Phase 6 (docs/07): inspects the <strong>live</strong> site — page availability & timing, accessibility/SEO/responsive heuristics, and API health — then scores it out of 100 with evidence. Re-run after a fix and verify findings before they close. (Simulated/heuristic checks only; browser screenshots and real-user testing are separate.)</p>
      {err && <div className="err">{err}</div>}
      {msg && <div className="okbox">{msg}</div>}
      <div className="card">
        <div className="toolbar" style={{ margin: 0 }}>
          <div className="grow"><label htmlFor="qaurl">Site URL to audit</label>
            <input id="qaurl" value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} /></div>
          <button className="btn" disabled={busy} onClick={runAudit}>{busy ? "Auditing live site…" : "Run audit"}</button>
        </div>
        <p className="muted">On localhost this is your running frontend (`npm run dev`). The backend server fetches it directly.</p>
      </div>

      <h2 className="sec">Audit sessions</h2>
      {sessions.length === 0 ? <p className="muted">No audits yet — run your first audit above.</p> :
        <table><thead><tr><th>When</th><th>Base URL</th><th>Score</th><th>Status</th><th></th></tr></thead>
          <tbody>{sessions.map((s) => (
            <tr key={s.id}><td>{s.created_at ? new Date(s.created_at).toLocaleString() : ""}</td><td>{s.base_url}</td>
              <td><strong>{s.score_total ?? "—"}/100</strong></td><td>{s.status}</td>
              <td><button className="btn secondary" onClick={() => openSession(s.id)}>View</button></td></tr>))}
          </tbody></table>}

      {detail && (
        <>
          <h2 className="sec">Scorecard — {detail.score_total}/100 <span className="muted">({detail.base_url})</span></h2>
          <div className="grid">
            {cats.map(([name, c]) => (
              <div className="card" key={name}>
                <h3>{name} <span className="chip">{c.weight}%</span></h3>
                <div className="stat">{c.score}<span className="muted" style={{ fontSize: 16 }}>/100</span></div>
                <p>{c.assessment}</p><p className="muted">Confidence: {c.confidence} · Findings: {c.findings}</p>
              </div>))}
          </div>
          {detail.scores?.note && <p className="muted">{detail.scores.note}</p>}

          <h2 className="sec">Findings ({detail.findings.length})</h2>
          {detail.findings.length === 0 && <div className="okbox">✓ No findings — every automated check passed in this audit.</div>}
          {detail.findings.map((f) => (
            <article className="card" key={f.id} style={{ marginBottom: 10 }}>
              <div className="row">
                <span className={`chip ${SEV[f.severity] || "active"}`}>{f.severity}</span>
                <span className="chip">{f.category}</span>
                <strong>{f.title}</strong>
                <span className={`chip ${f.status === "resolved" ? "active" : "outdated"}`}>{f.status}</span>
              </div>
              <p>{f.description}</p>
              <p className="muted">Page: {f.page} · Confidence: {f.confidence}</p>
              <p><strong>Recommended fix:</strong> {f.recommendation}</p>
              {f.evidence?.length > 0 && <details><summary>Evidence ({f.evidence.length})</summary>
                {f.evidence.map((e, i) => <div key={i}><span className="sourcechip">{e.kind}</span> <span className="muted">{e.url}</span><pre className="vtt">{e.detail}</pre></div>)}
              </details>}
              {f.fix_suggestions?.length > 0 && <p className="muted">Fix suggestions: {f.fix_suggestions.map((x) => x.suggestion).join(" | ")}</p>}
              {f.verifications?.length > 0 && <p className="muted">Verifications: {f.verifications.map((v) => `${v.passed ? "✓ passed" : "✗ failed"} — ${v.notes}`).join(" | ")}</p>}
              <div className="row">
                <button className="btn secondary" onClick={() => suggestFix(f)}>Record fix suggestion</button>
                {f.status !== "resolved" && <button className="btn secondary" onClick={() => verify(f)}>Verify fix (needs newer audit without this finding)</button>}
              </div>
            </article>))}
        </>
      )}
    </>
  );
}
