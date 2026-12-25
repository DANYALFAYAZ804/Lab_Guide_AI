"use client";
import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { post } from "../../lib/api";

function ResetForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [token, setToken] = useState("");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { setToken(params.get("token") || ""); }, [params]);
  async function submit(e) {
    e.preventDefault(); setErr("");
    if (pw !== pw2) { setErr("Passwords do not match."); return; }
    if (pw.length < 8) { setErr("Password must be at least 8 characters."); return; }
    setBusy(true);
    try {
      await post("/api/auth/reset-password", { token, new_password: pw });
      router.push("/login?reset=done");
    } catch (e2) { setErr(e2.message); } finally { setBusy(false); }
  }
  if (!token) return <div className="err">This page needs a reset link from your email. <Link href="/forgot-password">Request a new one</Link>.</div>;
  return (
    <>
      {err && <div className="err" role="alert">{err}</div>}
      <form onSubmit={submit} className="card">
        <label htmlFor="pw">New password</label>
        <input id="pw" type="password" required minLength={8} value={pw} onChange={(e) => setPw(e.target.value)} />
        <label htmlFor="pw2">Confirm new password</label>
        <input id="pw2" type="password" required minLength={8} value={pw2} onChange={(e) => setPw2(e.target.value)} />
        <div style={{ marginTop: 18 }}><button className="btn" disabled={busy}>{busy ? "Updating…" : "Set new password"}</button></div>
      </form>
      <p className="muted">For security, all existing sessions will be signed out after the change.</p>
    </>
  );
}

export default function ResetPasswordPage() {
  return (
    <div className="authwrap">
      <h1 className="page">Reset your password</h1>
      <Suspense fallback={<p className="muted">Loading reset link…</p>}><ResetForm /></Suspense>
      <p className="muted"><Link href="/login">Back to log in</Link></p>
    </div>
  );
}
