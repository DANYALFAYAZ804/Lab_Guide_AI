"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api, post } from "../../lib/api";

export default function NotificationsPage() {
  const [rows, setRows] = useState([]);
  const [err, setErr] = useState("");
  const load = useCallback(() => { api("/api/notifications").then(setRows).catch((e) => setErr(e.message)); }, []);
  useEffect(() => { load(); }, [load]);
  return (
    <>
      <h1 className="page">🔔 Notifications {rows.some((r) => !r.is_read) && <span className="chip high">{rows.filter((r) => !r.is_read).length} unread</span>}</h1>
      {err && <div className="err">{err}</div>}
      {rows.length === 0 ? <p className="muted">No notifications yet. You'll be notified when a lesson you requested is ready, when lab content is updated, or when a video you flagged is reviewed.</p> :
        rows.map((n) => (
          <article className="card" key={n.id} style={{ marginBottom: 10, opacity: n.is_read ? 0.75 : 1 }}>
            <div className="row"><strong>{n.title}</strong><span className="chip">{n.kind}</span>
              <span className="muted">{n.created_at ? new Date(n.created_at).toLocaleString() : ""}</span></div>
            <p>{n.body}</p>
            <div className="row">
              {n.link && <Link className="btn secondary" href={n.link}>Open →</Link>}
              {!n.is_read && <button className="btn secondary" onClick={async () => { await post(`/api/notifications/${n.id}/read`, {}); load(); }}>Mark read</button>}
            </div>
          </article>))}
    </>
  );
}
