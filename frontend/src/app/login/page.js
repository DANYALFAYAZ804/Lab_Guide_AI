"use client";
import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { api, post, setSession } from "../../lib/api";

function OidcButton() {
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    api("/api/auth/oidc/status").then((r) => setEnabled(!!r.enabled)).catch(() => setEnabled(false));
  }, []);
  if (!enabled) return null;
  return (
    <div style={{ marginTop: 14 }}>
      <a className="btn secondary" href="/api/auth/oidc/login" style={{ display: "inline-block", textDecoration: "none" }}>
        Continue with university SSO
      </a>
    </div>
  );
}

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [email, setEmail] = useState("student@labguide.local");
  const [password, setPassword] = useState("student1234");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => {
    // SSO callback lands tokens in the URL fragment (never sent to servers).
    const hash = window.location.hash || "";
    if (hash.includes("access_token=")) {
      const fp = new URLSearchParams(hash.slice(1));
      const at = fp.get("access_token"), rt = fp.get("refresh_token");
      if (at) {
        setSession(at, null, rt);
        window.history.replaceState({}, "", "/login");
        router.push("/dashboard");
        return;
      }
    }
    if (params.get("reset") === "done") setNotice("Password updated — please log in with your new password.");
    if (params.get("oidc_error")) setErr(`SSO sign-in failed: ${params.get("oidc_error")}`);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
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
      {notice && <div className="okbox">{notice}</div>}
      {err && <div className="err" role="alert">{err}</div>}
      <form onSubmit={submit} className="card">
        <label htmlFor="email">Email</label>
        <input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <label htmlFor="password">Password</label>
        <input id="password" type="password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        <div style={{ marginTop: 18 }}><button className="btn" disabled={busy}>{busy ? "Logging in…" : "Log in"}</button></div>
        <OidcButton />
      </form>
      <p className="muted">No account? <Link href="/register">Register</Link> · <Link href="/forgot-password">Forgot your password?</Link></p>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<p className="muted">Loading…</p>}>
      <LoginForm />
    </Suspense>
  );
}
