"use client";
export const TOKEN_KEY = "labguide_token";
export const USER_KEY = "labguide_user";
export const REFRESH_KEY = "labguide_refresh";

export function getToken() {
  return typeof window !== "undefined" ? localStorage.getItem(TOKEN_KEY) : null;
}
export function getRefresh() {
  return typeof window !== "undefined" ? localStorage.getItem(REFRESH_KEY) : null;
}
export function getUser() {
  try { return JSON.parse(localStorage.getItem(USER_KEY)); } catch { return null; }
}
export function setSession(token, user, refresh) {
  localStorage.setItem(TOKEN_KEY, token);
  if (user) localStorage.setItem(USER_KEY, JSON.stringify(user));
  if (refresh) localStorage.setItem(REFRESH_KEY, refresh);
}
export function clearSession() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
  localStorage.removeItem(REFRESH_KEY);
}

async function rawFetch(path, opts, token) {
  return fetch(path, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts.headers || {}),
    },
  });
}

async function tryRefresh() {
  const refresh = getRefresh();
  if (!refresh) return false;
  try {
    const res = await fetch("/api/auth/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refresh }),
    });
    if (!res.ok) return false;
    const data = await res.json();
    setSession(data.access_token, data.user, data.refresh_token);
    return true;
  } catch { return false; }
}

export async function api(path, opts = {}, retried = false) {
  const res = await rawFetch(path, opts, getToken());
  if (res.status === 401 && !retried && !path.startsWith("/api/auth/") && typeof window !== "undefined") {
    if (await tryRefresh()) return api(path, opts, true);
    clearSession();
    window.location.href = "/login?expired=1";
    throw new Error("Session expired");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || data.message || `Request failed (${res.status})`);
  return data;
}

export const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}) });
export const patch = (path, body) => api(path, { method: "PATCH", body: JSON.stringify(body || {}) });

export async function downloadFile(path, filename, retried = false) {
  const res = await rawFetch(path, {}, getToken());
  if (res.status === 401 && !retried && await tryRefresh()) {
    return downloadFile(path, filename, true);
  }
  if (!res.ok) throw new Error(`Download failed (${res.status})`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = filename; a.click();
  URL.revokeObjectURL(url);
}
