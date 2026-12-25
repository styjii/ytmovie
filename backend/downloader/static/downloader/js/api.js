export class ApiError extends Error {
  constructor(message, code, status, retryable = false, detail = "") {
    super(message);
    this.code = code;
    this.status = status;
    this.retryable = retryable;
    this.detail = detail; // texte technique d'origine (yt-dlp, système de fichiers…)
  }
}

const csrf = () => /** @type {HTMLMetaElement | null} */ (document.querySelector('meta[name="csrf-token"]'))?.content || "";

/** @param {string} path @param {{ method?: string, body?: object }} [options] */
export async function request(path, { method = "GET", body } = {}) {
  let response;
  try {
    response = await fetch(path, {
      method,
      credentials: "same-origin",
      headers: {
        Accept: "application/json",
        // FormData : le navigateur fixe lui-même le Content-Type (avec la frontière multipart).
        ...(body !== undefined && !(body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
        ...(method !== "GET" ? { "X-CSRFToken": csrf() } : {}),
      },
      body: body === undefined || body instanceof FormData ? body : JSON.stringify(body),
    });
  } catch (e) {
    throw new ApiError(
      "Le serveur ne répond pas. Vérifiez qu'il est démarré et que la connexion fonctionne.",
      "unreachable", 0, true, `${e?.name || "Erreur"}: ${e?.message || e}`,
    );
  }
  let data = null;
  let parseError = "";
  try { data = await response.json(); } catch (e) { parseError = `${e?.name}: ${e?.message}`; }
  if (!response.ok) {
    const err = data?.error;
    if (response.status === 401 && err?.code === "auth_required") {
      // Session expirée (ou déconnexion dans un autre onglet) : retour à la connexion, puis à cette page.
      const next = encodeURIComponent(location.pathname + location.search);
      location.assign(`/accounts/login/?next=${next}`);
    }
    if (err) {
      throw new ApiError(err.message || `Erreur ${response.status}.`, err.code || "http_error", response.status, Boolean(err.retryable), err.detail || "");
    }
    // Réponse sans message exploitable (page HTML d'un proxy, erreur du serveur web…).
    throw new ApiError(
      `Le serveur a répondu par une erreur ${response.status}${response.statusText ? ` (${response.statusText})` : ""} sans message exploitable.`,
      "http_error", response.status, response.status >= 500, parseError ? `Réponse non JSON : ${parseError}` : "",
    );
  }
  if (data === null) {
    throw new ApiError("Réponse illisible du serveur (JSON attendu).", "bad_response", response.status, true, parseError);
  }
  return data;
}

export const api = {
  status: () => request("/api/status/"),
  platforms: () => request("/api/platforms/"),
  analyze: (url) => request("/api/analyze/", { method: "POST", body: { url } }),
  checkFilename: (payload) => request("/api/filename/", { method: "POST", body: payload }),
  startDownload: (payload) => request("/api/downloads/", { method: "POST", body: payload }),
  listDownloads: () => request("/api/downloads/"),
  getDownload: (id) => request(`/api/downloads/${id}/`),
  cancelDownload: (id) => request(`/api/downloads/${id}/cancel/`, { method: "POST", body: {} }),
  retryDownload: (id, body = {}) => request(`/api/downloads/${id}/retry/`, { method: "POST", body }),
  checkFile: (id, index) => request(`/api/downloads/${id}/files/${index}/check/`),
  waitlist: () => request("/api/waitlist/"),
  waitlistAdd: (body) => request("/api/waitlist/", { method: "POST", body }),
  waitlistItem: (id) => request(`/api/waitlist/${id}/`),
  waitlistUpdate: (id, body) => request(`/api/waitlist/${id}/`, { method: "PATCH", body }),
  waitlistRemove: (id) => request(`/api/waitlist/${id}/`, { method: "DELETE" }),
  waitlistStart: (id) => request(`/api/waitlist/${id}/start/`, { method: "POST", body: {} }),
  waitlistStartAll: () => request("/api/waitlist/start-all/", { method: "POST", body: {} }),
  waitlistStop: () => request("/api/waitlist/stop/", { method: "POST", body: {} }),
  waitlistReorder: (order) => request("/api/waitlist/reorder/", { method: "POST", body: { order } }),
  waitlistClearFinished: () => request("/api/waitlist/clear-finished/", { method: "POST", body: {} }),
  cookies: () => request("/api/cookies/"),
  cookieBrowsers: (refresh = false) => request(`/api/cookies/browsers/${refresh ? "?refresh=1" : ""}`),
  cookieConfig: (payload) => request("/api/cookies/config/", { method: "POST", body: payload }),
  cookieImport: (formData) => request("/api/cookies/import/", { method: "POST", body: formData }),
  cookieDelete: () => request("/api/cookies/import/", { method: "DELETE" }),
  cookieCheck: (live) => request("/api/cookies/check/", { method: "POST", body: { live } }),
  tokenCreate: (label) => request("/api/cookies/tokens/", { method: "POST", body: { label } }),
  tokenRevoke: (id) => request(`/api/cookies/tokens/${id}/`, { method: "DELETE" }),
};
