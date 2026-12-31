import { checkServerUrl, toNetscape } from "./netscape.js";

const api = globalThis.browser ?? globalThis.chrome;
// Ids are those of popup.html.
const $ = (id) => /** @type {HTMLInputElement} */ (document.getElementById(id));
const out = (text, kind = "") => {
  $("out").textContent = text;
  $("out").className = kind;
};

const applyTheme = (theme) => {
  if (theme) document.documentElement.dataset.theme = theme;
};

$("theme").addEventListener("click", () => {
  const current = document.documentElement.dataset.theme;
  const dark = current
    ? current === "dark"
    : matchMedia("(prefers-color-scheme: dark)").matches;
  const theme = dark ? "light" : "dark";
  applyTheme(theme);
  api.storage.local.set({ theme });
});

$("reveal").addEventListener("click", () => {
  const show = $("token").type === "password";
  $("token").type = show ? "text" : "password";
  $("reveal").setAttribute("aria-pressed", String(show));
});

(async () => {
  const saved = await api.storage.local.get(["server", "token", "insecure", "theme"]);
  applyTheme(saved.theme);
  $("server").value = saved.server || "";
  $("token").value = saved.token || "";
  $("insecure").checked = Boolean(saved.insecure);
})();

$("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if ($("send").disabled) return;
  $("send").disabled = true;
  out("Envoi en cours…");
  try {
    const origin = checkServerUrl(
      $("server").value.trim(),
      $("insecure").checked,
    );
    const token = $("token").value.trim();
    if (!token) throw new Error("Saisissez le jeton d'import.");
    // Explicit permission: the browser asks the user's consent for this precise server.
    const granted = await api.permissions.request({ origins: [`${origin}/*`] });
    if (!granted)
      throw new Error(
        "Autorisation refusée : l'extension ne contactera pas ce serveur.",
      );
    await api.storage.local.set({
      server: origin,
      token,
      insecure: $("insecure").checked,
    });
    const lists = await Promise.all(
      ["youtube.com", "google.com", "facebook.com"].map((domain) =>
        api.cookies.getAll({ domain }),
      ),
    );
    const cookies = lists.flat();
    if (!cookies.length)
      throw new Error(
        "Aucun cookie YouTube, Google ou Facebook : ouvrez youtube.com ou facebook.com, connectez-vous, puis réessayez.",
      );
    const response = await fetch(`${origin}/api/cookies/agent-import/`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ cookies: toNetscape(cookies) }),
    });
    let data = null;
    try {
      data = await response.json();
    } catch {
      /* non-JSON response */
    }
    if (!response.ok)
      throw new Error(
        data?.error?.message ||
          `Le serveur a répondu par une erreur ${response.status}.`,
      );
    const warnings = (data.summary.warnings || []).join("\n");
    out(
      `${data.summary.cookies} cookie(s) envoyés. Ils sont maintenant utilisés par ytmovie.${warnings ? "\n" + warnings : ""}`,
      "ok",
    );
  } catch (error) {
    out(error.message || String(error), "err");
  } finally {
    $("send").disabled = false;
  }
});
