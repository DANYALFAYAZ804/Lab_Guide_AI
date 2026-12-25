"use client";
import { useState } from "react";
import Link from "next/link";
import { post } from "../../lib/api";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [done, setDone] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e) {
    e.preventDefault(); setBusy(true); setErr("");
    try {
      const r = await post("/api/auth/forgot-password", { email });
      setDone(true);
      if (r?.message) setErr(r.message);
    } catch (e2) { setErr(e2.message); } finally { setBusy(false); }
  }
  return (
    <div className="authwrap">
      <h1 className="page">Forgot your password?</h1>
      <p className="muted">Enter your account email and we will send a single-use reset link (valid 30 minutes).
        For your security the response is the same whether or not the account exists.</p>
      {done && <div className="okbox">If an account exists for this email, a reset link is on its way. Check your inbox (and spam folder).</div>}
      {err && !done && <div className="err" role="alert">{err}</div>}
      <form onSubmit={submit} className="card">
        <label htmlFor="email">Email</label>
        <input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <div style={{ marginTop: 18 }}><button className="btn" disabled={busy}>{busy ? "Sending…" : "Send reset link"}</button></div>
      </form>
      <p className="muted"><Link href="/login">Back to log in</Link></p>
    </div>
  );
}
