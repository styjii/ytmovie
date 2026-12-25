import { api } from "./api.js";
import { $, clear, confirmDialog, describeError, fillError, h, toast } from "./dom.js";
import { initTheme } from "./theme.js";

const app = $("#cookies-app");
const errorBox = $("#c-error");
const DATE = new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium", timeStyle: "short" });
const when = (iso) => (iso ? DATE.format(new Date(iso)) : "jamais");
const MODES = [
  ["auto", "Automatique", "Essaie dans l'ordre : fichier ou navigateur de .env, navigateur détecté (serveur local), fichier importé, sinon aucun cookie."],
  ["browser", "Navigateur choisi", "Lit directement les cookies d'un navigateur et d'un profil précis du serveur."],
  ["file", "Fichier importé", "Utilise le fichier cookies.txt importé (conservé chiffré sur le serveur)."],
  ["none", "Aucun cookie", "N'utilise jamais de cookies."],
];
/** @type {CookiesState} */
let state = { overview: null, browsers: null, token: null, draft: null };

function showError(error) {
  const info = describeError(error, "Opération impossible.");
  fillError(errorBox, info);
  if (info.code === "auth_required") {
    errorBox.append(h("p", {}, h("a", { href: "/accounts/login/?next=/settings/cookies/", text: "Se connecter" })));
  }
  errorBox.hidden = false;
  errorBox.scrollIntoView({ behavior: "smooth", block: "center" });
  toast(info.message, "error");
}
const hideError = () => { errorBox.hidden = true; clear(errorBox); };

async function guarded(button, task) {
  hideError();
  const label = button?.textContent;
  if (button) { button.disabled = true; button.setAttribute("aria-busy", "true"); }
  try { await task(); } catch (error) { showError(error); } finally {
    if (button) { button.disabled = false; button.removeAttribute("aria-busy"); if (label) button.textContent = label; }
  }
}

async function load(refreshBrowsers = false) {
  const [overview, browsers] = await Promise.all([api.cookies(), api.cookieBrowsers(refreshBrowsers)]);
  state.overview = overview;
  state.browsers = browsers;
  render();
}

const panel = (title, ...children) => h("section", { class: "panel" }, h("h2", { text: title }), ...children);
const note = (text, kind = "") => h("p", { class: kind ? `notice notice--${kind}` : "hint", text });

function statusPanel(o) {
  const parts = [h("p", { class: "source-line" }, h("strong", { text: o.active.label }), h("span", { class: "badge", text: kindLabel(o.active.kind) }))];
  if (o.problem) { const box = h("div", { class: "notice notice--error error-box", role: "alert" }); fillError(box, o.problem); parts.push(box); }
  if (o.order.length > 1) parts.push(note(`Ordre d'essai : ${o.order.map((c) => c.label).join("  →  ")}`));
  if (o.last_error) parts.push(note(`Dernier échec d'authentification (${when(o.last_error.at)}, ${o.last_error.source}) : ${o.last_error.message}`, "warn"));
  if (o.last_check) {
    const c = o.last_check;
    parts.push(note(`Vérification du ${when(c.at)} : ${c.message}`, c.status === "logged_in" ? "" : c.status === "error" || c.status === "anonymous" ? "error" : "warn"));
  }
  const check = h("button", { type: "button", class: "btn btn--ghost", text: "Vérifier la lecture", onclick: (e) => guarded(e.currentTarget, async () => { await api.cookieCheck(false); await load(); }) });
  const live = h("button", { type: "button", class: "btn btn--ghost", text: "Vérifier auprès de YouTube (vérification en ligne : YouTube seulement)", onclick: (e) => guarded(e.currentTarget, async () => { await api.cookieCheck(true); await load(); }) });
  parts.push(h("div", { class: "row" }, check, live));
  parts.push(note("« Vérifier la lecture » contrôle que les cookies sont lisibles et contiennent une session ; seule la vérification auprès de YouTube (ou un vrai téléchargement) montre si la session est acceptée."));
  return panel("Source utilisée", ...parts);
}

const kindLabel = (kind) => ({ none: "aucun cookie", env_file: ".env", env_browser: ".env", browser: "navigateur", auto_browser: "détecté", imported: "importé" }[kind] || kind);

function environmentPanel(o) {
  const e = o.environment;
  const parts = [h("p", {}, h("strong", { text: e.mode === "local" ? "Exécution locale" : "Exécution distante" }), ` (${e.platform}) : ${e.reasons.join(" ")}`)];
  if (e.mode === "remote") parts.push(note("Le serveur ne peut pas lire le navigateur de votre propre appareil. Importez un cookies.txt ou utilisez l'extension. Les navigateurs listés plus bas sont ceux du serveur, s'il en a."));
  else if (!o.client.local) parts.push(note("Vous consultez cette page depuis un autre appareil que le serveur : les navigateurs détectés sont ceux du serveur, pas du vôtre.", "warn"));
  if (!o.client.secure_transport) parts.push(note("Connexion non chiffrée : l'import de cookies est bloqué tant que vous n'utilisez pas HTTPS ou localhost (voir YTMOVIE_ALLOW_INSECURE_COOKIES dans le README).", "warn"));
  if (!o.encryption.ok) parts.push(note(o.encryption.message, "error"));
  return panel("Environnement", ...parts);
}

function sourcePanel(o) {
  const draft = (state.draft ||= { mode: o.mode, browser: o.browser, profile: o.profile });
  const detected = state.browsers?.browsers ?? [];
  const radios = MODES.map(([value, label, help]) =>
    h("label", { class: "choice" },
      h("input", { type: "radio", name: "mode", value, checked: draft.mode === value, onchange: () => { draft.mode = value; render(); } }),
      h("span", {}, h("strong", { text: label }), h("small", { text: help }))));
  const parts = [h("div", { class: "choice-list" }, ...radios)];
  if (o.env.file || o.env.browser) parts.push(note(`.env définit ${o.env.file ? "YTMOVIE_COOKIES_FILE" : "YTMOVIE_COOKIES_FROM_BROWSER"} : utilisé en mode automatique ; un autre mode choisi ici le remplace.`));
  if (draft.mode === "browser") {
    const select = h("select", { id: "c-browser", "aria-label": "Navigateur", onchange: (e) => { draft.browser = e.target.value; draft.profile = ""; render(); } },
      h("option", { value: "", text: "— choisir —" }),
      ...(state.browsers?.supported ?? []).map((b) => {
        const found = detected.find((d) => d.key === b.key);
        return h("option", { value: b.key, selected: draft.browser === b.key, text: b.label + (found?.installed ? (found.usable ? "" : " (non lisible)") : " (non détecté)") });
      }));
    const info = detected.find((d) => d.key === draft.browser);
    const profiles = info?.profiles || [];
    const profileField = profiles.length
      ? h("select", { id: "c-profile", "aria-label": "Profil", onchange: (e) => { draft.profile = e.target.value; render(); } },
          h("option", { value: "", text: "— profil par défaut —" }),
          ...profiles.map((p) => h("option", { value: p.id, selected: draft.profile === p.id, text: `${p.name}${p.default ? " (défaut)" : ""}${p.readable ? "" : " (illisible)"}` })))
      : h("input", { id: "c-profile", type: "text", placeholder: "Nom du profil (facultatif)", value: draft.profile, autocomplete: "off", spellcheck: false, "aria-label": "Nom du profil", oninput: (e) => { draft.profile = e.target.value; } });
    parts.push(h("div", { class: "row" }, select, profileField,
      h("button", { type: "button", class: "mini", text: "Détecter à nouveau", onclick: (e) => guarded(e.currentTarget, () => load(true)) })));
    if (info?.error) parts.push(note(info.error, "warn"));
    (info?.notes || []).forEach((n) => parts.push(note(n)));
    profiles.filter((p) => p.id === draft.profile).forEach((p) => p.notes.forEach((n) => parts.push(note(n, "warn"))));
    if (!detected.some((d) => d.installed)) parts.push(note("Aucun navigateur détecté sur ce serveur : vous pouvez tout de même choisir un navigateur et saisir le nom d'un profil, ou utiliser l'import / l'extension.", "warn"));
  }
  const save = h("button", { type: "button", class: "btn btn--primary", text: "Enregistrer le choix", onclick: (e) => guarded(e.currentTarget, async () => {
    await api.cookieConfig({ mode: draft.mode, browser: draft.browser, profile: draft.profile });
    state.draft = null; await load(); toast("Source de cookies enregistrée.", "info");
  }) });
  parts.push(h("div", { class: "row" }, save));
  return panel("Choix de la source", ...parts);
}

function importPanel(o) {
  const imp = o.imported;
  const parts = [note("Exportez vos cookies au format Netscape (cookies.txt) pendant que vous êtes connecté sur youtube.com et/ou facebook.com, avec une extension comme « Get cookies.txt LOCALLY ». Un fichier contenant les deux sites convient. Seuls les cookies YouTube/Google et Facebook sont conservés, chiffrés sur le serveur.")];
  if (imp) {
    parts.push(h("ul", { class: "facts" },
      h("li", { text: `Importé le ${when(imp.at)} (${imp.via || "interface"})` }),
      h("li", { text: `${imp.cookies} cookie(s), domaines : ${(imp.domains || []).join(", ") || "—"}` }),
      h("li", { text: imp.has_login ? `Session présente (${(imp.logins || []).map((k) => (k === "facebook" ? "Facebook" : "Google/YouTube")).join(", ") || "Google/YouTube"})${imp.login_expires_at ? ` (expire le ${when(imp.login_expires_at)})` : ""} : acceptation par le site non vérifiée` : "Aucune session connectée dans ce fichier" })));
    (imp.warnings || []).forEach((w) => parts.push(note(w, "warn")));
  } else parts.push(note("Aucun fichier importé."));
  const file = h("input", { type: "file", id: "c-file", accept: ".txt,text/plain", "aria-label": "Fichier cookies.txt" });
  parts.push(h("div", { class: "row" }, file,
    h("button", { type: "button", class: "btn btn--primary", text: imp ? "Remplacer" : "Importer", onclick: (e) => guarded(e.currentTarget, async () => {
      if (!file.files.length) throw Object.assign(new Error("Choisissez d'abord un fichier cookies.txt."), { code: "no_file", detail: "" });
      const form = new FormData(); form.append("file", file.files[0]);
      const { summary } = await api.cookieImport(form);
      file.value = ""; state.draft = null; await load();
      toast(`${summary.cookies} cookie(s) importés. Ce fichier est maintenant la source utilisée.`, "info");
    }) }),
    imp ? h("button", { type: "button", class: "btn btn--danger", text: "Supprimer", onclick: async (e) => {
      const button = e.currentTarget;
      const ok = await confirmDialog({ title: "Supprimer les cookies importés ?", message: "Le fichier chiffré sera supprimé définitivement du serveur.", confirmLabel: "Supprimer", danger: true });
      if (ok) guarded(button, async () => {
      await api.cookieDelete(); state.draft = null; await load(); toast("Cookies supprimés du serveur.", "info");
      });
    } }) : null));
  parts.push(note(`Taille maximale : ${Math.round(o.limits.max_bytes / 1024)} Ko. Chiffrement : ${o.encryption.ok ? `AES-256-GCM, clé ${o.encryption.key_source}` : "indisponible"}.`));
  return panel("Importer un fichier cookies.txt", ...parts);
}

function agentPanel(o) {
  const parts = [note("Pour un serveur distant, une extension de navigateur ou un agent local envoie les cookies de VOTRE navigateur au serveur, avec un jeton que vous autorisez ici. Le jeton n'autorise que l'import de cookies, expire au bout de " + o.limits.token_days + " jours et se révoque à tout moment.")];
  const label = h("input", { type: "text", id: "c-label", placeholder: "Nom du jeton (ex. Firefox du portable)", maxlength: 60, autocomplete: "off", "aria-label": "Nom du jeton" });
  parts.push(h("div", { class: "row" }, label,
    h("button", { type: "button", class: "btn btn--primary", text: "Créer un jeton", onclick: (e) => guarded(e.currentTarget, async () => {
      state.token = await api.tokenCreate(label.value); await load();
    }) })));
  const created = state.token;
  if (created) {
    const box = h("div", { class: "notice notice--warn" },
      h("p", {}, h("strong", { text: "Copiez ce jeton maintenant : il ne sera plus affiché." })),
      h("code", { class: "token", text: created.token }),
      h("div", { class: "row" },
        h("button", { type: "button", class: "mini", text: "Copier", onclick: async () => { try { await navigator.clipboard.writeText(created.token); toast("Jeton copié.", "info"); } catch (e) { showError(e); } } }),
        h("button", { type: "button", class: "mini", text: "J'ai noté le jeton", onclick: () => { state.token = null; render(); } })));
    parts.push(box);
  }
  if (o.tokens.length) {
    parts.push(h("ul", { class: "facts" }, ...o.tokens.map((t) => h("li", {},
      `${t.label} : créé le ${when(t.created_at)}, ${t.expired ? "EXPIRÉ" : `expire le ${when(t.expires_at)}`}, dernier usage : ${when(t.last_used_at)} `,
      h("button", { type: "button", class: "mini", text: "Révoquer", onclick: (e) => guarded(e.currentTarget, async () => { await api.tokenRevoke(t.id); await load(); }) })))));
  }
  parts.push(h("p", {}, h("a", { class: "btn btn--ghost", href: "/settings/cookies/extension.zip", text: "Télécharger l'extension (Chrome, Edge, Brave, Opera, Vivaldi, Firefox)" })));
  parts.push(note(`Adresse du serveur à saisir dans l'extension : ${location.origin}`));
  parts.push(h("details", {}, h("summary", { text: "Agent en ligne de commande (Python)" }),
    h("pre", { class: "error-box__detail", text: `python agent/ytmovie_cookie_agent.py --server ${location.origin} --browser firefox\n# le jeton est demandé au clavier (ou variable YTMOVIE_TOKEN)` })));
  return panel("Extension ou agent local", ...parts);
}

function render() {
  const o = state.overview;
  app.replaceChildren(statusPanel(o), environmentPanel(o), sourcePanel(o), importPanel(o), agentPanel(o));
}

window.addEventListener("error", (e) => e.error && showError(e.error));
window.addEventListener("unhandledrejection", (e) => showError(e.reason));
initTheme();
load().catch(showError);
