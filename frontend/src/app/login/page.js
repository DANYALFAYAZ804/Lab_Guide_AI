"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { post, setSession } from "../../lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("student@labguide.local");
  const [password, setPassword] = useState("student1234");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e) {
    e.preventDefault(); setBusy(true); setErr("");
    try {
      const r = await post("/api/auth/login", { email, password });
      setSession(r.access_token, r.user, r.refresh_token);
      router.push("/dashboard");
    } catch (e2) { setErr(e2.message); } finally { setBusy(false); }
  }
  return (
    <div className="authwrap">
      <h1 className="page">Log in</h1>
      <p className="muted">Demo student is pre-filled — just press Log in.</p>
      {err && <div className="err" role="alert">{err}</div>}
      <form onSubmit={submit} className="card">
        <label htmlFor="email">Email</label>
        <input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <label htmlFor="password">Password</label>
        <input id="password" type="password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        <div style={{ marginTop: 18 }}><button className="btn" disabled={busy}>{busy ? "Logging in…" : "Log in"}</button></div>
      </form>
      <p className="muted">No account? <Link href="/register">Register</Link></p>
    </div>
  );
}
