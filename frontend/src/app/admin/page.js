"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api, getToken, patch, post } from "../../lib/api";

const ROLES = ["student", "instructor", "technician", "content_admin", "platform_admin"];

export default function AdminPage() {
  const [ov, setOv] = useState(null);
  const [videos, setVideos] = useState([]);
  const [feed, setFeed] = useState([]);
  const [eq, setEq] = useState([]);
  const [allEq, setAllEq] = useState([]);
  const [users, setUsers] = useState([]);
  const [report, setReport] = useState(null);
  const [settings, setSettings] = useState({});
  const [providers, setProviders] = useState(null);
  const [llmTest, setLlmTest] = useState("");
  const [jobs, setJobs] = useState([]);
  const [sources, setSources] = useState([]);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [form, setForm] = useState({ code: "EQ-PHY-001", description: "", reason: "", safety_changed: false });
  const [newEq, setNewEq] = useState({ code: "", name_en: "", laboratory_code: "LAB-PHYS", safety_level: "low", ppe: "", description: "", working_principle: "", hazards: "", emergency_notes: "" });
  const [newExp, setNewExp] = useState({ code: "", name: "", laboratory_code: "LAB-PHYS", objective: "", materials: "", equipment_codes: "", steps_text: "", duration: "" });
  const [settingsForm, setSettingsForm] = useState({ institution_name: "", monthly_generation_budget_usd: "", lesson_generation_enabled: true });
  const [uploadTitle, setUploadTitle] = useState("");
  const [uploadFile, setUploadFile] = useState(null);

  const load = useCallback(async () => {
    try {
      setOv(await api("/api/admin/overview"));
      setVideos(await api("/api/admin/videos"));
      setFeed(await api("/api/admin/feedback"));
      setEq(await api("/api/equipment"));
      setAllEq(await api("/api/admin/equipment/all"));
      setJobs(await api("/api/admin/jobs").catch(() => []));
      setSources(await api("/api/admin/knowledge/sources").catch(() => []));
      setProviders(await api("/api/providers/status").catch(() => null));
      setReport(await api("/api/admin/reports").catch(() => null));
      const s = await api("/api/admin/settings").catch(() => null);
      if (s) {
        setSettings(s.settings || {});
        setSettingsForm({
          institution_name: s.settings?.institution_name || "",
          monthly_generation_budget_usd: s.settings?.monthly_generation_budget_usd ?? "",
          lesson_generation_enabled: s.settings?.lesson_generation_enabled !== false,
        });
      }
      setUsers(await api("/api/admin/users").catch(() => []));
    } catch (e) { setErr(e.message); }
  }, []);
  useEffect(() => { load(); }, [load]);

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

  async function createEquipment(e) {
    e.preventDefault(); setErr(""); setMsg("");
    try {
      const r = await post("/api/admin/equipment", {
        code: newEq.code, name_en: newEq.name_en, laboratory_code: newEq.laboratory_code,
        safety_level: newEq.safety_level, description: newEq.description,
        working_principle: newEq.working_principle,
        ppe: newEq.ppe.split(",").map((x) => x.trim()).filter(Boolean),
        hazards: newEq.hazards, emergency_notes: newEq.emergency_notes,
      });
      setMsg(`Draft created: ${r.code} (${r.status}). Submit for review, then a second staff member publishes it.`);
      load();
    } catch (e2) { setErr(e2.message); }
  }

  async function createExperiment(e) {
    e.preventDefault(); setErr(""); setMsg("");
    try {
      const steps = newExp.steps_text.split("\n").filter((l) => l.trim()).map((l) => {
        const [title, detail = "", why = "", safety_note = ""] = l.split("|").map((x) => x.trim());
        return { title, detail, why, safety_note };
      });
      const r = await post("/api/admin/experiments", {
        code: newExp.code, name: newExp.name, laboratory_code: newExp.laboratory_code,
        objective: newExp.objective,
        materials: newExp.materials.split(",").map((x) => x.trim()).filter(Boolean),
        equipment_codes: newExp.equipment_codes.split(",").map((x) => x.trim()).filter(Boolean),
        steps, estimated_duration_minutes: newExp.duration ? Number(newExp.duration) : null,
      });
      setMsg(`Draft experiment created: ${r.code} (${r.status}).`);
      load();
    } catch (e2) { setErr(e2.message); }
  }

  async function eqAction(code, action) {
    setErr(""); setMsg("");
    try {
      const r = await post(`/api/admin/equipment/${code}/${action}`, {});
      setMsg(`${code} → ${r.status}`);
      load();
    } catch (e2) { setErr(e2.message); }
  }

  async function saveSettings(e) {
    e.preventDefault(); setErr(""); setMsg("");
    try {
      const body = { institution_name: settingsForm.institution_name, lesson_generation_enabled: settingsForm.lesson_generation_enabled };
      if (settingsForm.monthly_generation_budget_usd !== "") body.monthly_generation_budget_usd = Number(settingsForm.monthly_generation_budget_usd);
      await patch("/api/admin/settings", body);
      setMsg("Settings saved.");
      load();
    } catch (e2) { setErr(e2.message); }
  }

  async function patchUser(u, body) {
    setErr(""); setMsg("");
    try { await patch(`/api/admin/users/${u.id}`, body); setMsg(`Updated ${u.email}.`); load(); }
    catch (e2) { setErr(e2.message); }
  }

  async function uploadDoc(e) {
    e.preventDefault(); setErr(""); setMsg("");
    if (!uploadFile) { setErr("Choose a .txt/.md/.json file first."); return; }
    try {
      const fd = new FormData();
      fd.append("file", uploadFile);
      if (uploadTitle) fd.append("title", uploadTitle);
      const res = await fetch("/api/admin/knowledge/upload", {
        method: "POST", headers: { Authorization: `Bearer ${getToken()}` }, body: fd,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `Upload failed (${res.status})`);
      setMsg(`Indexed “${data.title}” — ${data.chunks_indexed} chunk(s) now searchable.`);
      setUploadFile(null); load();
    } catch (e2) { setErr(e2.message); }
  }

  if (!ov && !err) return <p className="muted">Loading admin…</p>;
  return (
    <>
      <h1 className="page">Admin dashboard</h1>
      <p className="muted">Content versions, publishing workflow, videos, users, settings, reports, jobs and knowledge — all actions are audit-logged.</p>
      {err && <div className="err">{err}</div>}
      {msg && <div className="okbox">{msg}</div>}
      {ov && <div className="grid">
        {[["Published equipment", ov.equipment_published], ["Published experiments", ov.experiments_published],
          ["Active videos", ov.videos_active], ["Outdated videos", ov.videos_outdated],
          ["Flagged videos", ov.videos_flagged], ["Times served (total)", ov.total_times_served],
          ["Open flags", ov.open_flags], ["Users", ov.users]].map(([k, v]) => (
          <div className="card" key={k}><div className="stat">{v}</div><p>{k}</p></div>))}
      </div>}

      <h2 className="sec">Usage & cost report (estimates labelled as such)</h2>
      {report ? <div className="card">
        <p><strong>Generation jobs:</strong> {report.generation_jobs.completed}/{report.generation_jobs.total} completed ·{" "}
          <strong>Exact library serves:</strong> {report.reuse.exact_serves} · <strong>Total times served:</strong> {report.reuse.total_times_served}</p>
        <p><strong>Estimated generation cost:</strong> US${report.estimated_generation_cost_usd} — {report.budget_status}. <span className="muted">{report.cost_model}</span></p>
      </div> : <p className="muted">Report unavailable for your role.</p>}

      <h2 className="sec">Provider status (verified-only)</h2>
      {providers ? <div className="grid">
        <div className="card"><h3>LLM</h3><p>{providers.llm.usable ? `Usable (${providers.llm.model})` : "Not usable"}</p><p className="muted">{providers.llm.reason}</p>
          <p className="muted">API key: {providers.llm.key_configured ? "set (from env/.env)" : "not set — put LLM_API_KEY in backend/.env"}</p>
          <button className="btn secondary" onClick={async (e) => { e.preventDefault(); try { const r = await post("/api/admin/providers/llm-test", {}); setLlmTest(r.ok ? `✓ LLM OK — ${r.model} (${r.latency_ms} ms, replied “${r.sample}”)` : `✗ ${r.reason}`); } catch (err) { setLlmTest(`✗ ${err.message}`); } }}>Test LLM connection</button>
          {llmTest && <p className="muted">{llmTest}</p>}</div>
        <div className="card"><h3>Text-to-speech</h3><p>{providers.tts.usable ? "Edge TTS usable" : "Browser voice used"}</p><p className="muted">{providers.tts.reason}</p></div>
        <div className="card"><h3>Video rendering</h3><p>{providers.render.mp4_render_usable ? "MP4 render usable" : "Script/storyboard delivery"}</p><p className="muted">{providers.render.reason}</p></div>
        <div className="card"><h3>Storage</h3><p>{providers.storage.backend}</p><p className="muted">S3 configured: {String(providers.storage.s3_configured)}</p></div>
      </div> : <p className="muted">Provider status unavailable.</p>}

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

      <h2 className="sec">Create content (draft → review → publish)</h2>
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit,minmax(320px,1fr))" }}>
        <form className="card" onSubmit={createEquipment}>
          <h3>New equipment (draft)</h3>
          <label>Code</label><input required value={newEq.code} onChange={(e) => setNewEq({ ...newEq, code: e.target.value })} placeholder="EQ-PHY-099" />
          <label>Name</label><input required value={newEq.name_en} onChange={(e) => setNewEq({ ...newEq, name_en: e.target.value })} />
          <label>Laboratory code</label><input value={newEq.laboratory_code} onChange={(e) => setNewEq({ ...newEq, laboratory_code: e.target.value })} />
          <label>Safety level</label>
          <select value={newEq.safety_level} onChange={(e) => setNewEq({ ...newEq, safety_level: e.target.value })}>
            <option>low</option><option>medium</option><option>high</option></select>
          <label>PPE (comma separated)</label><input value={newEq.ppe} onChange={(e) => setNewEq({ ...newEq, ppe: e.target.value })} placeholder="Lab coat, Safety glasses" />
          <label>Description</label><textarea rows={2} value={newEq.description} onChange={(e) => setNewEq({ ...newEq, description: e.target.value })} />
          <label>Working principle</label><textarea rows={2} value={newEq.working_principle} onChange={(e) => setNewEq({ ...newEq, working_principle: e.target.value })} />
          <label>Hazards</label><input value={newEq.hazards} onChange={(e) => setNewEq({ ...newEq, hazards: e.target.value })} />
          <label>Emergency notes</label><input value={newEq.emergency_notes} onChange={(e) => setNewEq({ ...newEq, emergency_notes: e.target.value })} />
          <div style={{ marginTop: 12 }}><button className="btn">Create draft</button></div>
        </form>
        <form className="card" onSubmit={createExperiment}>
          <h3>New experiment (draft)</h3>
          <label>Code</label><input required value={newExp.code} onChange={(e) => setNewExp({ ...newExp, code: e.target.value })} placeholder="EXP-PHY-099" />
          <label>Name</label><input required value={newExp.name} onChange={(e) => setNewExp({ ...newExp, name: e.target.value })} />
          <label>Laboratory code</label><input value={newExp.laboratory_code} onChange={(e) => setNewExp({ ...newExp, laboratory_code: e.target.value })} />
          <label>Objective</label><textarea rows={2} value={newExp.objective} onChange={(e) => setNewExp({ ...newExp, objective: e.target.value })} />
          <label>Materials (comma separated)</label><input value={newExp.materials} onChange={(e) => setNewExp({ ...newExp, materials: e.target.value })} />
          <label>Equipment codes (comma separated)</label><input value={newExp.equipment_codes} onChange={(e) => setNewExp({ ...newExp, equipment_codes: e.target.value })} placeholder="EQ-PHY-003" />
          <label>Steps — one per line: title | detail | why | safety note</label>
          <textarea rows={3} value={newExp.steps_text} onChange={(e) => setNewExp({ ...newExp, steps_text: e.target.value })} />
          <label>Duration minutes</label><input inputMode="numeric" value={newExp.duration} onChange={(e) => setNewExp({ ...newExp, duration: e.target.value })} />
          <div style={{ marginTop: 12 }}><button className="btn">Create draft</button></div>
        </form>
      </div>
      <h3 style={{ marginTop: 18 }}>All equipment (workflow)</h3>
      <table><thead><tr><th>Code</th><th>Name</th><th>Status</th><th>Version</th><th>Workflow</th></tr></thead>
        <tbody>{allEq.map((x) => (
          <tr key={x.code}><td><span className="sourcechip">{x.code}</span></td><td>{x.name_en}</td>
            <td><span className="chip">{x.status}</span></td><td>v{x.version}</td>
            <td><div className="row">
              {x.status === "draft" && <button className="btn secondary" onClick={() => eqAction(x.code, "submit-review")}>Submit for review</button>}
              {x.status !== "published" && <button className="btn secondary" onClick={() => eqAction(x.code, "publish")}>Publish (2nd person)</button>}
            </div></td></tr>))}
        </tbody></table>

      <h2 className="sec">Knowledge documents</h2>
      <form className="card" onSubmit={uploadDoc}>
        <p className="muted">Upload an approved <code>.txt / .md / .json / .pdf</code> document (max 1 MB). It is chunked and becomes searchable in Knowledge + the assistant. Scanned-image PDFs without a text layer are rejected (OCR not supported).</p>
        <label>Title (optional)</label>
        <input value={uploadTitle} onChange={(e) => setUploadTitle(e.target.value)} placeholder="SOP title" />
        <label>File</label>
        <input type="file" accept=".txt,.md,.json" onChange={(e) => setUploadFile(e.target.files?.[0] || null)} />
        <div style={{ marginTop: 12 }}><button className="btn" disabled={!uploadFile}>Upload & index</button></div>
      </form>
      {sources.length > 0 && <table style={{ marginTop: 12 }}><thead><tr><th>Title</th><th>Language</th><th>Status</th></tr></thead>
        <tbody>{sources.map((s) => <tr key={s.id}><td>{s.title}</td><td>{s.language}</td><td>{s.status}</td></tr>)}</tbody></table>}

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

      <h2 className="sec">Generation jobs</h2>
      {jobs.length === 0 ? <p className="muted">No background jobs yet.</p> :
        <table><thead><tr><th>Job</th><th>Equipment</th><th>Language</th><th>Status</th><th>Video</th></tr></thead>
          <tbody>{jobs.slice(0, 10).map((j) => (
            <tr key={j.job_id}><td><span className="sourcechip">{String(j.job_id).slice(0, 8)}…</span></td>
              <td>{j.equipment_id?.slice(0, 8)}…</td><td>{j.language}</td><td><span className="chip">{j.status}</span><br /><span className="muted">{j.error}</span></td>
              <td>{j.video_id && <Link href={`/videos/${j.video_id}`}>Open</Link>}</td></tr>))}
          </tbody></table>}

      <h2 className="sec">Student flags</h2>
      {feed.length === 0 ? <p className="muted">No flags yet.</p> :
        <table><thead><tr><th>Type</th><th>Reason</th><th>Status</th><th>When</th></tr></thead>
          <tbody>{feed.map((f) => <tr key={f.id}><td>{f.target_type}<br /><span className="sourcechip">{f.target_id.slice(0, 8)}…</span></td><td>{f.reason}</td><td>{f.status}</td><td>{f.created_at ? new Date(f.created_at).toLocaleString() : ""}</td></tr>)}</tbody></table>}

      <h2 className="sec">Users & roles <span className="muted">(platform admin)</span></h2>
      {users.length === 0 ? <p className="muted">User list unavailable for your role (platform admins only).</p> :
        <table><thead><tr><th>Email</th><th>Name</th><th>Roles</th><th>Active</th><th>Actions</th></tr></thead>
          <tbody>{users.map((u) => (
            <tr key={u.id}><td>{u.email}</td><td>{u.full_name}</td>
              <td>{(u.roles || []).join(", ") || "—"}</td>
              <td>{String(u.is_active)}</td>
              <td><div className="row">
                <select aria-label={`Roles for ${u.email}`} style={{ width: 190 }} defaultValue={(u.roles || []).join(",")}
                  onChange={(e) => patchUser(u, { roles: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) })}>
                  {ROLES.map((r) => <option key={r} value={(u.roles || []).includes(r) ? [...(u.roles || [])].join(",") : r}>{r}</option>)}
                </select>
                <button className="btn secondary" onClick={() => patchUser(u, { is_active: !u.is_active })}>{u.is_active ? "Deactivate" : "Activate"}</button>
              </div><span className="muted">Role dropdown sets a single primary role; reassign via API for multiple.</span></td></tr>))}
          </tbody></table>}

      <h2 className="sec">Settings <span className="muted">(platform admin)</span></h2>
      <form className="card" onSubmit={saveSettings}>
        <label>Institution name</label>
        <input value={settingsForm.institution_name} onChange={(e) => setSettingsForm({ ...settingsForm, institution_name: e.target.value })} />
        <label>Monthly generation budget (USD, estimate tracking)</label>
        <input inputMode="decimal" value={settingsForm.monthly_generation_budget_usd} onChange={(e) => setSettingsForm({ ...settingsForm, monthly_generation_budget_usd: e.target.value })} placeholder="e.g. 50" />
        <div className="row" style={{ marginTop: 12 }}>
          <input type="checkbox" id="gen" style={{ width: "auto", minHeight: "auto" }} checked={settingsForm.lesson_generation_enabled}
            onChange={(e) => setSettingsForm({ ...settingsForm, lesson_generation_enabled: e.target.checked })} />
          <label htmlFor="gen" style={{ margin: 0 }}>Lesson generation enabled (kill-switch)</label>
        </div>
        <div style={{ marginTop: 14 }}><button className="btn">Save settings</button></div>
        <p className="muted">Current stored: {JSON.stringify(settings)}</p>
      </form>
      <p><Link className="btn secondary" href="/qa">🌐 Open Website QA dashboard →</Link></p>
    </>
  );
}
