const BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";

async function call(path, options = {}) {
  const res = await fetch(BASE + path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || `Request failed (${res.status})`);
  return body;
}

export const get = (path) => call(path);
export const post = (path, data) =>
  call(path, { method: "POST", body: data ? JSON.stringify(data) : undefined });
