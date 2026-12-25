"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { post, setSession } from "../../lib/api";

export default function RegisterPage() {
  const router = useRouter();
  const [form, setForm] = useState({ email: "", full_name: "", password: "", preferred_language: "en" });
  const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  async function submit(e) {
    e.preventDefault(); setBusy(true); setErr("");
    try {
      const r = await post("/api/auth/register", form);
      setSession(r.access_token, r.user, r.refresh_token);
      router.push("/labs");
    } catch (e2) { setErr(e2.message); } finally { setBusy(false); }
  }
  return (
    <div className="authwrap">
      <h1 className="page">Create your student account</h1>
      {err && <div className="err" role="alert">{err}</div>}
      <form onSubmit={submit} className="card">
        <label htmlFor="name">Full name</label>
        <input id="name" value={form.full_name} onChange={set("full_name")} />
        <label htmlFor="email">Email</label>
        <input id="email" type="email" required value={form.email} onChange={set("email")} />
        <label htmlFor="password">Password (min. 8 characters)</label>
        <input id="password" type="password" required minLength={8} value={form.password} onChange={set("password")} />
        <label htmlFor="lang">Preferred language</label>
        <select id="lang" value={form.preferred_language} onChange={set("preferred_language")}>
          <option value="en">English</option>
          <option value="ur">اردو (Urdu)</option>
          <option value="roman-ur">Roman Urdu</option>
        </select>
        <div style={{ marginTop: 18 }}><button className="btn" disabled={busy}>{busy ? "Creating…" : "Create account"}</button></div>
      </form>
      <p className="muted">Already registered? <Link href="/login">Log in</Link></p>
    </div>
  );
}
