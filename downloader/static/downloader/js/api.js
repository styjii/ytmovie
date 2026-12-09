export class ApiError extends Error {
  constructor(message, code, status, retryable = false) {
    super(message);
    this.code = code;
    this.status = status;
    this.retryable = retryable;
  }
}

const csrf = () => document.querySelector('meta[name="csrf-token"]')?.content || "";

export async function request(path, { method = "GET", body } = {}) {
  let response;
  try {
    response = await fetch(path, {
      method,
      credentials: "same-origin",
      headers: {
        Accept: "application/json",
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...(method !== "GET" ? { "X-CSRFToken": csrf() } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (e) {
    throw new ApiError("Le serveur ne répond pas. Vérifiez qu'il est démarré.", "unreachable", 0, true);
  }
  let data = null;
  try { data = await response.json(); } catch (e) { /* réponse non JSON */ }
  if (!response.ok) {
    const err = data?.error;
    throw new ApiError(err?.message || `Erreur ${response.status}.`, err?.code || "http_error", response.status, Boolean(err?.retryable));
  }
  return data;
}

export const api = {
  status: () => request("/api/status/"),
  analyze: (url) => request("/api/analyze/", { method: "POST", body: { url } }),
  startDownload: (payload) => request("/api/downloads/", { method: "POST", body: payload }),
  listDownloads: () => request("/api/downloads/"),
  getDownload: (id) => request(`/api/downloads/${id}/`),
  cancelDownload: (id) => request(`/api/downloads/${id}/cancel/`, { method: "POST", body: {} }),
  retryDownload: (id) => request(`/api/downloads/${id}/retry/`, { method: "POST", body: {} }),
};
