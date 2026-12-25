"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { clearSession, getUser } from "../lib/api";

export default function Nav() {
  const [user, setUser] = useState(null);
  useEffect(() => {
    setUser(getUser());
    const on = () => setUser(getUser());
    window.addEventListener("storage", on);
    return () => window.removeEventListener("storage", on);
  }, []);
  const isAdmin = user && (user.roles || []).some((r) => ["content_admin", "platform_admin", "instructor", "technician"].includes(r));
  const isQaAdmin = user && (user.roles || []).some((r) => ["content_admin", "platform_admin"].includes(r));
  return (
    <header className="topbar">
      <div className="topbar-in">
        <Link className="brand" href="/"><span className="logo-mark" aria-hidden="true">⚗</span>LabGuide AI</Link>
        <nav className="nav" aria-label="Main">
          <Link href="/dashboard">Dashboard</Link>
          <Link href="/labs">Labs</Link>
          <Link href="/equipment">Equipment</Link>
          <Link href="/experiments">Experiments</Link>
          <Link href="/videos">Video Library</Link>
          <Link href="/assistant">Ask Assistant</Link>
          <Link href="/knowledge">Knowledge</Link>
          {user && <Link href="/notifications">Notifications</Link>}
          {isAdmin && <Link href="/admin">Admin</Link>}
          {isQaAdmin && <Link href="/qa">Website QA</Link>}
          <span className="spacer" />
          {user ? (
            <>
              <span className="userchip">{user.email} · {(user.roles || []).join(", ")}</span>
              <button className="btn secondary" onClick={() => { clearSession(); window.location.href = "/login"; }}>Log out</button>
            </>
          ) : (
            <>
              <Link href="/login">Log in</Link>
              <Link className="btn" href="/register">Create account</Link>
            </>
          )}
        </nav>
      </div>
    </header>
  );
}
