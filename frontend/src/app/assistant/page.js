"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api, getToken, post } from "../../lib/api";
import SafetyCard from "../../components/SafetyCard";
import SpeakButton from "../../components/SpeakButton";

const LANGS = [
  ["en", "English"], ["ur", "اردو"], ["roman-ur", "Roman Urdu"],
];

export default function AssistantPage() {
  const router = useRouter();
  const [cid, setCid] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [lang, setLang] = useState("en");
  const [pickedExp, setPickedExp] = useState(null);
  const bottomRef = useRef(null);

  useEffect(() => {
    if (!getToken()) { router.push("/login"); return; }
    (async () => {
      try {
        const c = await post("/api/conversations", {});
        setCid(c.id);
        await send({ text: "" }, c.id, true);
      } catch (e) { setErr(e.message); }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages, busy]);

  async function send(body, useCid, isInit = false) {
    const id = useCid || cid;
    if (!id) return;
    setBusy(true); setErr("");
    if (body.text) setMessages((m) => [...m, { role: "student", content: body.text, payload: {} }]);
    // Provisional assistant bubble filled by SSE tokens, replaced by the done payload.
    setMessages((m) => [...m, { role: "assistant", content: "", payload: {}, streaming: true }]);
    const appendToken = (txt) => setMessages((m) => {
      const copy = [...m]; const last = copy[copy.length - 1];
      copy[copy.length - 1] = { ...last, content: last.content + txt };
      return copy;
    });
    const replaceLast = (msg) => setMessages((m) => {
      const copy = [...m]; copy[copy.length - 1] = msg; return copy;
    });
    try {
      const res = await fetch(`/api/conversations/${id}/messages/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${getToken()}` },
        body: JSON.stringify(body),
      });
      if (!res.ok || !res.body) throw new Error("stream unavailable");
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = ""; let doneMsg = null;
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let idx;
        while ((idx = buffer.indexOf("\n\n")) >= 0) {
          const block = buffer.slice(0, idx); buffer = buffer.slice(idx + 2);
          const ev = (/^event: (.+)$/m.exec(block) || [])[1];
          const dataLine = (/^data: (.+)$/m.exec(block) || [])[1];
          if (!dataLine) continue;
          const data = JSON.parse(dataLine);
          if (ev === "token") appendToken(data.text || "");
          if (ev === "done") doneMsg = data.message;
        }
      }
      if (!doneMsg) throw new Error("stream ended early");
      replaceLast(doneMsg);
      if (doneMsg.language) setLang(doneMsg.language);
      setPickedExp(null);
    } catch (e) {
      // Fallback: normal JSON endpoint (student text already shown locally; server stores its own copy).
      try {
        const r = await post(`/api/conversations/${id}/messages`, body);
        replaceLast(r.message);
        if (r.message.language) setLang(r.message.language);
        setPickedExp(null);
      } catch (e2) {
        setMessages((m) => m.slice(0, -1));
        setErr(e2.message);
      }
    } finally { setBusy(false); }
  }

  const [listening, setListening] = useState(false);
  function toggleMic() {
    const SR = typeof window !== "undefined" && (window.SpeechRecognition || window.webkitSpeechRecognition);
    if (!SR) { setErr("Voice input is not supported in this browser (try Chrome)."); return; }
    if (listening) { setListening(false); return; }
    const rec = new SR();
    rec.lang = lang === "ur" ? "ur-PK" : "en-US";
    rec.interimResults = false;
    rec.onresult = (ev) => { const t = ev.results[0][0].transcript; setInput(t); setListening(false); };
    rec.onerror = () => setListening(false);
    rec.onend = () => setListening(false);
    rec.start();
    setListening(true);
  }

  function onSubmit(e) {
    e.preventDefault();
    if (!input.trim()) return;
    const t = input; setInput("");
    send({ text: t });
  }

  function confirmVideo(equipmentCode, experimentCode) {
    send({ action: "confirm_video", equipment_code: equipmentCode, experiment_code: experimentCode, language: lang, version_type: "standard" });
  }

  return (
    <div className="chat">
      <h1 className="page">🤖 Lab Assistant</h1>
      <p className="muted">Answers come from the approved lab database first. Try:
        “centrifuge ka working principle batao”, “tell me about the microscope”, or ask me to bypass a safety step (I’ll refuse, safely).</p>
      <p className="muted">Grounded in the approved database with streamed answers (SSE). An external LLM is used for general concepts only when configured &amp; pilot-verified — otherwise the local rule-based engine answers and says so.</p>
      {err && <div className="err">{err}</div>}
      <div aria-live="polite">
        {messages.map((m, i) => (
          <div key={i} className={`msg ${m.role} ${m.payload?.type || ""}`}>
            <p style={{ margin: 0, whiteSpace: "pre-wrap" }}>{m.content}</p>
            {m.role === "assistant" && m.content && !m.streaming && (
              <div style={{ marginTop: 8 }}><SpeakButton text={m.content} language={m.language || lang} /></div>)}
            <Payload
              payload={m.payload || {}}
              onAction={(body) => send(body)}
              pickedExp={pickedExp} setPickedExp={setPickedExp}
              lang={lang} setLang={setLang}
              onConfirm={confirmVideo}
            />
          </div>
        ))}
        {busy && <p className="muted">Assistant is thinking…</p>}
        <div ref={bottomRef} />
      </div>
      <form onSubmit={onSubmit} className="card" style={{ position: "sticky", bottom: 12 }}>
        <label htmlFor="chat-input">Your message (English, Urdu, or Roman Urdu)</label>
        <div className="row">
          <input id="chat-input" style={{ flex: 1 }} value={input} onChange={(e) => setInput(e.target.value)}
            placeholder="e.g. centrifuge ka working principle batao, video chahiye" />
          <button type="button" className="btn secondary" onClick={toggleMic} aria-pressed={listening}>
            {listening ? "⏹ Listening…" : "🎤 Speak"}
          </button>
          <button className="btn" disabled={busy || !cid}>Send</button>
        </div>
      </form>
    </div>
  );
}

function Payload({ payload, onAction, pickedExp, setPickedExp, lang, setLang, onConfirm }) {
  if (!payload || !payload.type) return null;
  const t = payload.type;
  if (t === "intent_options") {
    return <div className="optchips">{(payload.options || []).map((o) => (
      <button key={o.key} className="opt" onClick={() => onAction({ action: o.key })}>{o.label_en}<br /><small>{o.label_roman}</small></button>))}
    </div>;
  }
  if (t === "equipment_list") {
    return <div className="optchips">{(payload.equipment || []).map((e) => (
      <button key={e.code} className="opt" onClick={() => onAction({ action: "learn_equipment", equipment_code: e.code })}>{e.name_en} <span className={`chip ${e.safety_level}`}>{e.safety_level}</span></button>))}
    </div>;
  }
  if (t === "experiment_list") {
    return <div className="optchips">{(payload.experiments || []).map((e) => (
      <button key={e.code} className="opt" onClick={() => onAction({ action: "ask_experiment", experiment_code: e.code })}>{e.name}</button>))}
    </div>;
  }
  if (t === "clarify_equipment") {
    return <div className="optchips">{(payload.options || []).map((e) => (
      <button key={e.code} className="opt" onClick={() => onAction({ action: "learn_equipment", equipment_code: e.code })}>{e.name_en} — {e.code} <span className={`chip ${e.safety_level}`}>{e.safety_level} risk</span></button>))}
    </div>;
  }
  if (t === "general" && payload.suggestions) {
    return <div className="optchips">{payload.suggestions.map((e) => (
      <button key={e.code} className="opt" onClick={() => onAction({ action: "learn_equipment", equipment_code: e.code })}>{e.name_en}</button>))}
    </div>;
  }
  if (t === "explanation" || t === "confirm_video_selection") {
    const eq = payload.equipment || {};
    const exps = payload.linked_experiments || [];
    return (
      <div>
        <SafetyCard safety={payload.safety} equipmentCode={eq.code} />
        {(payload.sections || []).map((s, i) => (
          <div key={i} style={{ marginTop: 10 }}>
            <strong>{s.title}</strong>
            {s.body && <p style={{ margin: "4px 0 0" }}>{s.body}</p>}
            {s.items && <ul style={{ margin: "6px 0", paddingLeft: 20 }}>{s.items.map((it, j) => (
              <li key={j}>{typeof it === "string" ? it : it.name ? `${it.name}${it.function ? ` — ${it.function}` : ""}${it.why ? ` Why: ${it.why}` : ""}` : it.formula ? `${it.formula}${it.note ? ` (${it.note})` : ""}` : it.mistake ? `${it.mistake}: ${it.cause} → ${it.prevention}` : JSON.stringify(it)}</li>))}
            </ul>}
          </div>))}
        <p className="muted" style={{ marginTop: 8 }}>Sources: {(payload.citations || []).map((c) => <span className="sourcechip" key={c.code}>{c.code} v{c.version}</span>)}</p>
        {t === "confirm_video_selection" && (
          <div style={{ marginTop: 12 }}>
            <strong>Confirm lesson choice</strong>
            <div style={{ margin: "8px 0" }}>
              <label htmlFor={`lang-${eq.code}`}>Lesson language</label>
              <select id={`lang-${eq.code}`} value={lang} onChange={(e) => setLang(e.target.value)} style={{ maxWidth: 220 }}>
                {LANGS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </div>
            {exps.length > 0 && <>
              <div className="optchips">{exps.map((e) => (
                <button key={e.code} className={`opt ${pickedExp === e.code ? "selected" : ""}`} onClick={() => setPickedExp(e.code)}>{e.name}</button>))}
              </div>
              <div style={{ marginTop: 10 }}>
                <button className="btn" disabled={!pickedExp} onClick={() => onConfirm(eq.code, pickedExp)}>
                  Confirm &amp; check Video Library{pickedExp ? "" : " (pick an experiment first)"}
                </button>
              </div></>}
            {exps.length === 0 && <button className="btn" onClick={() => onConfirm(eq.code, null)}>Confirm &amp; check Video Library</button>}
          </div>
        )}
      </div>
    );
  }
  if (t === "video_decision") {
    if (payload.decision === "serve") {
      const v = payload.video || {};
      return <div style={{ marginTop: 10 }}>
        <div className="okbox">📚 Existing approved lesson found — served from the Video Library, nothing generated. ({v.language}, {v.version_type}, {v.kind})</div>
        <Link className="btn" href={`/videos/${v.id}`}>Open lesson →</Link>
      </div>;
    }
    if (payload.decision === "offer_similar") {
      return <div style={{ marginTop: 10 }}>
        {(payload.options || []).map((v) => (
          <div className="row" key={v.id} style={{ marginBottom: 8 }}>
            <span className="chip">Existing: {v.language} · {v.version_type}</span>
            <Link className="btn secondary" href={`/videos/${v.id}`}>Watch existing</Link>
          </div>))}
        <p className="muted">Or generate a new version in your language — only if needed:</p>
        <GenerateButtons payload={payload} lang={lang} />
      </div>;
    }
    if (payload.decision === "created") {
      const v = payload.video || {};
      return <div style={{ marginTop: 10 }}>
        <div className="okbox">🎬 Lesson script + storyboard prepared and saved to the Video Library ({v.kind}). Video rendering is not enabled here, so this is honestly a script/storyboard record, not a rendered MP4.</div>
        <Link className="btn" href={`/videos/${v.id}`}>Open script/storyboard →</Link>
      </div>;
    }
    if (payload.decision === "blocked_missing_safety") {
      return <div className="disclose" style={{ marginTop: 10 }}>Generation blocked: safety information is incomplete in the approved database. {payload.reason}</div>;
    }
    return <p className="muted" style={{ marginTop: 8 }}>Decision: {JSON.stringify(payload.decision_path || payload)}</p>;
  }
  return null;
}

function GenerateButtons({ payload, lang }) {
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);
  const [err, setErr] = useState("");
  async function generate() {
    setBusy(true); setErr("");
    try {
      const r = await post("/api/videos/generate", {
        equipment_code: payload.equipment_code,
        experiment_code: payload.experiment_code || null,
        language: payload.language || lang || "en",
        version_type: "standard",
      });
      setDone(r);
    } catch (e) { setErr(e.message); } finally { setBusy(false); }
  }
  if (!payload.equipment_code) return <Link className="btn secondary" href="/videos">Browse Video Library</Link>;
  if (done?.video) return <Link className="btn" href={`/videos/${done.video.id}`}>Open prepared lesson →</Link>;
  return (
    <div>
      <button className="btn" disabled={busy} onClick={generate}>{busy ? "Preparing…" : "Generate new version"}</button>
      {err && <div className="err">{err}</div>}
    </div>
  );
}
