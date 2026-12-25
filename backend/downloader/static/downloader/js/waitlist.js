import { api } from "./api.js";
import { $, clear, confirmDialog, describeError, fillError, h, icon, toast } from "./dom.js";
import { downloadFile } from "./files.js";
import { formatBytes, formatDate, formatDuration, formatEta, formatViews, languageName } from "./format.js";
import { DOWNLOAD_PHASES, POST_INFO, isPostProcessing, listLabel, nextDelay, uiState } from "./jobs.js";
import { NAME_ERRORS, createOptionsForm } from "./options-form.js";
import { initTheme } from "./theme.js";
import { counts, isBusy, kindOf, moveTo, sameOrder, shiftId, splitItems, summaryText, waitingLabel } from "./waitlist-logic.js";

/** @type {WaitlistState} */
const state = {
  items: [], scheduledCount: 0, capacity: null, system: null, loaded: false,
  ticket: 0, applied: 0, pending: 0, failures: 0, timer: undefined, inFlight: null, rerun: false,
  drag: null, busy: new Set(), errors: new Map(),
};

const el = {
  form: $("#wl-form"), url: $("#wl-url"), addBtn: $("#wl-add-btn"), quickBtn: $("#wl-quick-btn"), urlError: $("#wl-url-error"),
  adding: $("#wl-adding"), addingText: $("#wl-adding-text"),
  notice: $("#wl-notice"), listError: $("#wl-list-error"), initial: $("#wl-initial"),
  toolbar: $("#wl-toolbar"), summary: $("#wl-summary"), startAll: $("#wl-start-all"), startAllLabel: $("#wl-start-all-label"),
  stop: $("#wl-stop"), clear: $("#wl-clear"), empty: $("#wl-empty"),
  queueSection: $("#wl-queue-section"), queue: $("#wl-queue"), queueCount: $("#wl-queue-count"),
  launchedSection: $("#wl-launched-section"), launched: $("#wl-launched"), launchedCount: $("#wl-launched-count"),
  optDialog: $("#wl-options-dialog"), optTitle: $("#wl-options-title"), optVideo: $("#wl-options-video"),
  optForm: $("#options-form"), optSummary: $("#wl-options-summary"), optCancel: $("#wl-options-cancel"),
  optSave: $("#wl-options-save"), optSaveLabel: $("#wl-options-save-label"),
};

// Le formulaire d'options (format, résolution, audio, sous-titres, nom) est celui de la page Télécharger :
// il sert ici à ajouter une vidéo avec ses options et à modifier celles d'une vidéo déjà dans la liste.
const optionsForm = createOptionsForm(el.optForm, { summary: el.optSummary });

const show = (node, visible = true) => { node.hidden = !visible; };
const setBusy = (btn, busy) => { btn.setAttribute("aria-busy", String(busy)); btn.disabled = busy; };
const plural = (n, one, many) => `${n} ${n > 1 ? many : one}`;

// Miniature indisponible : on garde le cadre sans icône d'image cassée (comme la page d'accueil).
document.addEventListener("error", (event) => {
  if (event.target instanceof HTMLImageElement) event.target.style.visibility = "hidden";
}, true);
document.addEventListener("load", (event) => {
  if (event.target instanceof HTMLImageElement) event.target.style.visibility = "";
}, true);

// ---------------------------------------------------------------- données
// Chaque requête reçoit un numéro à l'envoi : une réponse plus ancienne que ce qui est affiché est
// ignorée (les réponses peuvent arriver dans le désordre). Pendant qu'une modification est en
// cours (`pending`), les lectures périodiques ne touchent pas à l'affichage : la réponse de la
// modification, elle, fait foi, et une lecture complète suit.
const nextTicket = () => ++state.ticket;

function apply(payload, ticket, { force = false } = {}) {
  if (ticket < state.applied) return false;
  if (!force && state.pending > 0) return false;
  state.applied = ticket;
  state.items = payload.items;
  state.scheduledCount = payload.scheduled_count;
  state.capacity = payload.capacity;
  state.loaded = true;
  render();
  return true;
}

async function refresh() {
  if (state.inFlight) { state.rerun = true; return state.inFlight; }
  const ticket = nextTicket();
  state.inFlight = (async () => {
    try {
      const payload = await api.waitlist();
      state.failures = 0;
      clear(el.listError); show(el.listError, false);
      apply(payload, ticket);
    } catch (error) {
      state.failures += 1;
      fillError(el.listError, { ...describeError(error), message: `Impossible de lire la liste d'attente : ${error.message} Nouvelle tentative en cours.` });
      show(el.listError, true);
      if (state.failures === 3) toast("Connexion au serveur perdue : la liste se mettra à jour dès qu'elle revient.", "error");
    } finally {
      state.inFlight = null;
    }
  })();
  await state.inFlight;
  if (state.rerun) { state.rerun = false; await refresh(); }
}

// Une modification : la réponse (la liste complète) remplace l'affichage ; en cas d'échec, l'erreur est
// montrée (jamais muette) et la liste relue pour revenir à la réalité du serveur.
// `perform` laisse l'erreur remonter (la fenêtre d'options la montre dans son formulaire) ; `mutate` l'affiche
// sur la ligne et dans un message.
/** @param {() => Promise<any>} call @param {{ id?: string | null }} [options] */
async function perform(call, { id = null } = {}) {
  const ticket = nextTicket();
  state.pending += 1;
  if (id) { state.busy.add(id); state.errors.delete(id); patchById(id); }
  try {
    const payload = await call();
    state.pending -= 1;
    apply(payload, ticket, { force: true });
    return payload;
  } catch (error) {
    state.pending -= 1;
    throw error;
  } finally {
    if (id) { state.busy.delete(id); patchById(id); }
    refresh();
    scheduleSync();
  }
}

/** @param {() => Promise<any>} call @param {{ id?: string | null, onSuccess?: ((payload: any) => void) | null }} [options] */
async function mutate(call, { id = null, onSuccess = null } = {}) {
  try {
    const payload = await perform(call, { id });
    if (onSuccess) onSuccess(payload);
    return payload;
  } catch (error) {
    if (id) state.errors.set(id, describeError(error));
    toast(error.message || "L'opération a échoué.", "error");
    return null;
  }
}

function scheduleSync() {
  clearTimeout(state.timer);
  const delay = nextDelay({ openActive: isBusy(state.items), othersActive: false, hidden: document.hidden, failures: state.failures });
  state.timer = delay == null ? undefined : setTimeout(async () => { await refresh(); scheduleSync(); }, delay);
}

// ---------------------------------------------------------------- système
async function loadSystem() {
  try {
    state.system = await api.status();
  } catch {
    return; // l'état du serveur n'est qu'une aide : la liste fonctionne sans
  }
  const { system } = state;
  if (!system) return;
  const problems = [];
  if (!system.ffmpeg) problems.push("FFmpeg est introuvable sur le serveur : la liste peut se remplir, mais aucun téléchargement ne démarrera tant qu'il n'est pas installé.");
  if (!system.download_dir_writable) problems.push("Le dossier de téléchargement n'est pas accessible en écriture. Corrigez YTMOVIE_DIR dans .env.");
  el.notice.textContent = problems.join(" ");
  show(el.notice, problems.length > 0);
}

// ---------------------------------------------------------------- ajout
function showUrlError(error) {
  if (error) fillError(el.urlError, typeof error === "string" ? { message: error } : error); else clear(el.urlError);
  show(el.urlError, Boolean(error));
  el.url.setAttribute("aria-invalid", error ? "true" : "false");
}

// Les deux boutons d'ajout partagent la saisie de l'adresse et l'indicateur d'attente, mais seul celui
// qui a déclenché l'ajout passe en chargement. Un second ajout est ignoré tant que le premier dure.
let addingVideo = false;

/** @param {HTMLElement} trigger @param {(url: string) => Promise<void>} work */
async function withUrl(trigger, work) {
  if (addingVideo) return;
  const value = el.url.value.trim();
  if (!value) { showUrlError("Collez l'URL d'une vidéo YouTube ou Facebook."); el.url.focus(); return; }
  showUrlError("");
  addingVideo = true;
  setBusy(trigger, true);
  show(el.adding, true);
  const timer = setTimeout(() => { el.addingText.textContent = "Le site met du temps à répondre, patientez..."; }, 8000);
  try {
    await work(value);
  } catch (error) {
    showUrlError(describeError(error, "La vidéo n'a pas pu être ajoutée."));
  } finally {
    clearTimeout(timer);
    el.addingText.textContent = "Lecture des informations de la vidéo...";
    show(el.adding, false);
    setBusy(trigger, false);
    addingVideo = false;
  }
}

const added = async (data) => {
  (data.filename_notes || []).forEach((note) => toast(note.message, "info", 10000));
  toast(`« ${data.item.video.title} » a été ajoutée à la liste (${plural(data.count, "vidéo", "vidéos")}).`, "success");
  await refresh();
  scheduleSync();
};

// Ajout rapide : réglages par défaut de la page Télécharger, sans formulaire.
function quickAdd() {
  return withUrl(el.quickBtn, async (value) => {
    await added(await api.waitlistAdd({ url: value }));
    el.url.value = "";
    el.url.focus();
  });
}

// Ajout avec options : la vidéo est analysée, puis le formulaire d'options s'ouvre avant l'enregistrement.
function configureAndAdd(event) {
  event.preventDefault();
  return withUrl(el.addBtn, async (value) => {
    const analysis = await api.analyze(value);
    openOptions({ mode: "add", analysis, video: analysis.video, analysisId: analysis.analysis_id });
  });
}

// ---------------------------------------------------------------- fenêtre d'options (ajout et modification)
const dialogState = { mode: null, itemId: null, analysisId: null, busy: false };

function openOptions({ mode, analysis, values = null, video, itemId = null, analysisId = null }) {
  Object.assign(dialogState, { mode, itemId, analysisId, busy: false });
  el.optTitle.textContent = mode === "edit" ? "Modifier les réglages" : "Choisir les options";
  el.optVideo.textContent = [video.title, video.channel].filter(Boolean).join(" · ");
  el.optSaveLabel.textContent = mode === "edit" ? "Enregistrer les modifications" : "Ajouter à la liste";
  optionsForm.load(analysis, values);
  el.optDialog.showModal();
  el.optDialog.scrollTop = 0;
}

function closeOptions() {
  if (el.optDialog.open) el.optDialog.close();
  dialogState.mode = null;
}

async function submitOptions(event) {
  event.preventDefault();
  if (dialogState.busy || !dialogState.mode) return;
  dialogState.busy = true;
  setBusy(el.optSave, true);
  optionsForm.hideError();
  const { mode, itemId, analysisId } = dialogState;
  try {
    if (mode === "add") {
      const data = await api.waitlistAdd({ analysis_id: analysisId, ...optionsForm.values() });
      closeOptions();
      el.url.value = "";
      await added(data);
    } else {
      const payload = await perform(() => api.waitlistUpdate(itemId, optionsForm.values()), { id: itemId });
      (payload.filename_notes || []).forEach((note) => toast(note.message, "info", 10000));
      const item = state.items.find((i) => i.id === itemId);
      closeOptions();
      toast(`Réglages de « ${item ? item.video.title : "la vidéo"} » enregistrés : ils s'appliqueront au téléchargement.`, "success");
    }
  } catch (error) {
    if (NAME_ERRORS.has(error.code)) optionsForm.showNameError(describeError(error));
    else if (["analysis_expired", "item_started", "not_found"].includes(error.code)) {
      // Plus rien à enregistrer ici : l'analyse a expiré, ou la vidéo a été lancée ou retirée entre-temps.
      closeOptions();
      if (mode === "add") showUrlError(describeError(error));
      else toast(error.message, "error");
      refresh();
    } else optionsForm.showError(describeError(error, mode === "add" ? "La vidéo n'a pas pu être ajoutée." : "Les modifications n'ont pas pu être enregistrées."));
  } finally {
    dialogState.busy = false;
    setBusy(el.optSave, false);
  }
}

// « Modifier » : charge l'analyse et les choix actuels de la vidéo, puis ouvre le formulaire prérempli.
async function editItem(item) {
  state.busy.add(item.id); state.errors.delete(item.id); patchById(item.id);
  try {
    const data = await api.waitlistItem(item.id);
    openOptions({ mode: "edit", analysis: data.analysis, values: data.values, video: data.item.video, itemId: item.id });
  } catch (error) {
    state.errors.set(item.id, describeError(error));
    toast(error.message || "Impossible de charger les réglages de cette vidéo.", "error");
    refresh();
  } finally {
    state.busy.delete(item.id); patchById(item.id);
  }
}

// ---------------------------------------------------------------- actions
async function startOne(item) {
  const payload = await mutate(() => api.waitlistStart(item.id), { id: item.id });
  if (!payload) return;
  toast(payload.scheduled
    ? "Toutes les places de téléchargement sont occupées : cette vidéo démarrera dès qu'une place se libère."
    : "Téléchargement lancé.", payload.scheduled ? "info" : "success");
}

async function startAll() {
  const { startable } = counts(state.items, state.scheduledCount);
  const max = state.capacity?.max;
  const ok = await confirmDialog({
    title: "Lancer toute la liste ?",
    message: `${plural(startable, "vidéo sera téléchargée", "vidéos seront téléchargées")} dans l'ordre de la liste${max ? `, ${plural(max, "à la fois", "à la fois")}` : ""}. Les suivantes démarrent d'elles-mêmes dès qu'une place se libère.`,
    confirmLabel: "Lancer",
    cancelLabel: "Pas maintenant",
  });
  if (!ok) return;
  setBusy(el.startAll, true);
  const payload = await mutate(() => api.waitlistStartAll());
  setBusy(el.startAll, false);
  render();
  if (payload) toast(`${plural(payload.planned, "vidéo planifiée", "vidéos planifiées")}.`, "success");
}

async function stopScheduling() {
  setBusy(el.stop, true);
  const payload = await mutate(() => api.waitlistStop());
  setBusy(el.stop, false);
  if (payload) toast(payload.stopped ? "Planification arrêtée : les vidéos non démarrées restent dans la liste." : "Rien n'était planifié.", "info");
}

async function clearFinished() {
  setBusy(el.clear, true);
  const payload = await mutate(() => api.waitlistClearFinished());
  setBusy(el.clear, false);
  if (payload) toast(`${plural(payload.removed, "vidéo terminée retirée", "vidéos terminées retirées")} de la liste.`, "info");
}

const removeItem = (item) => mutate(() => api.waitlistRemove(item.id), { id: item.id });
const cancelJob = (item) => mutate(async () => { await api.cancelDownload(item.job.id); return api.waitlist(); }, { id: item.id });
const retryJob = (item) => mutate(async () => {
  const { filename_notes: notes } = await api.retryDownload(item.job.id);
  (notes || []).forEach((note) => toast(note.message, "info", 10000));
  return api.waitlist();
}, { id: item.id });

// ---------------------------------------------------------------- ordre
const queueIds = () => splitItems(state.items).queue.map((i) => i.id);

// Applique tout de suite le nouvel ordre à l'affichage, puis l'enregistre sur le serveur.
async function applyOrder(ids, focusId = null) {
  if (sameOrder(ids, queueIds())) return;
  const byId = new Map(state.items.map((i) => [i.id, i]));
  state.items = [...ids.map((id) => byId.get(id)), ...state.items.filter((i) => !ids.includes(i.id))];
  render();
  if (focusId) rows.get(focusId)?.grip.focus();
  await mutate(() => api.waitlistReorder(ids), { onSuccess: () => { if (focusId) rows.get(focusId)?.grip.focus(); } });
}

const shift = (item, delta) => applyOrder(shiftId(queueIds(), item.id, delta), item.id);

function startDrag(event, row) {
  if (event.pointerType === "mouse" && event.button !== 0) return;
  if (state.pending > 0) return;
  event.preventDefault();
  const list = el.queue, li = row.li, before = queueIds();
  list.setPointerCapture(event.pointerId); // le conteneur ne bouge pas : la capture survit au déplacement de la ligne
  state.drag = { id: row.id };
  li.classList.add("is-dragging");
  list.classList.add("is-sorting");

  const move = (e) => {
    const y = e.clientY;
    if (y < 70) window.scrollBy(0, -14); else if (y > window.innerHeight - 70) window.scrollBy(0, 14);
    const after = [...list.children].filter((c) => c !== li).find((c) => {
      const r = c.getBoundingClientRect();
      return y < r.top + r.height / 2;
    });
    if (after) { if (li.nextElementSibling !== after) list.insertBefore(li, after); }
    else if (list.lastElementChild !== li) list.append(li);
  };
  const finish = (cancel) => {
    list.removeEventListener("pointermove", move);
    list.removeEventListener("pointerup", onUp);
    list.removeEventListener("pointercancel", onCancel);
    document.removeEventListener("keydown", onKey);
    try { list.releasePointerCapture(event.pointerId); } catch { /* déjà relâchée */ }
    li.classList.remove("is-dragging");
    list.classList.remove("is-sorting");
    const after = [...list.children].map((c) => c.dataset.id);
    state.drag = null;
    if (cancel || sameOrder(after, before)) { render(); return; }
    applyOrder(after, row.id);
  };
  const onUp = () => finish(false);
  const onCancel = () => finish(true);
  const onKey = (e) => { if (e.key === "Escape") finish(true); };
  list.addEventListener("pointermove", move);
  list.addEventListener("pointerup", onUp);
  list.addEventListener("pointercancel", onCancel);
  document.addEventListener("keydown", onKey);
}

function onGripKey(event, item) {
  const ids = queueIds();
  const target = { ArrowUp: ids.indexOf(item.id) - 1, ArrowDown: ids.indexOf(item.id) + 1, Home: 0, End: ids.length - 1 }[event.key];
  if (target === undefined) return;
  event.preventDefault();
  applyOrder(moveTo(ids, item.id, target), item.id);
}

// ---------------------------------------------------------------- lignes
// Une ligne est créée une fois par élément puis modifiée en place : la miniature n'est pas rechargée,
// le focus n'est pas perdu, et rien n'est touché quand rien n'a changé.
const rows = new Map();

function createRow(id) {
  const grip = h("button", { type: "button", class: "wl-grip", "aria-roledescription": "poignée de tri" }, icon("grip"));
  const num = h("span", { class: "wl-rank__num" });
  const img = h("img", { alt: "", referrerpolicy: "no-referrer", loading: "lazy", width: 160, height: 90 });
  const duration = h("span", { class: "wl-thumb__duration", hidden: true });
  const title = h("h3", { class: "wl-title" });
  const badge = h("span", { class: "badge" });
  const meta = h("p", { class: "wl-meta" });
  const chips = h("ul", { class: "chips", "aria-label": "Options choisies" });
  const file = h("p", { class: "wl-file" });
  const bar = h("div", { class: "progress wl-progress", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "100", hidden: true }, h("div", { class: "progress__fill" }));
  const barText = h("p", { class: "wl-progress__text", hidden: true });
  const messages = h("div", { class: "wl-messages" });
  const files = h("ul", { class: "file-list wl-files", hidden: true });
  const detail = h("a", { class: "wl-link", href: `/?job=${id}`, hidden: true }, icon("external"), "Suivi détaillé");
  const actions = h("div", { class: "wl-actions" });
  const li = h("li", { class: "wl-item", "data-id": id },
    h("div", { class: "wl-rank" }, grip, num),
    h("div", { class: "wl-thumb" }, img, duration),
    h("div", { class: "wl-body" },
      h("div", { class: "wl-body__head" }, title, badge), meta, chips, file, bar, barText, messages, files, detail),
    actions);
  const row = { id, li, grip, num, img, duration, title, badge, meta, chips, file, bar, barText, fill: bar.firstElementChild, messages, files, detail, actions, sig: {} };
  grip.addEventListener("pointerdown", (event) => startDrag(event, row));
  grip.addEventListener("keydown", (event) => { const item = state.items.find((i) => i.id === id); if (item) onGripKey(event, item); });
  rows.set(id, row);
  return row;
}

const extension = (item) => (item.options.container ? `.${item.options.container}` : "");

function audioLabel(options) {
  return options.audio ? `Audio : ${languageName(options.audio)}` : "Audio automatique";
}

function subtitleChip(options) {
  const manual = options.manual_subtitles || [], auto = options.auto_subtitles || [];
  const n = manual.length + auto.length;
  if (!n) return { text: "Sans sous-titres" };
  const names = [...manual.map((c) => `${languageName(c)} (manuel)`), ...auto.map((c) => `${languageName(c)} (auto)`)];
  return { text: plural(n, "sous-titre", "sous-titres"), title: names.join(", ") };
}

// Partie qui ne change que si la fiche ou les options changent.
function patchStatic(row, item) {
  const sig = JSON.stringify([item.video, item.platform, item.options, item.url]);
  if (row.sig.static === sig) return;
  row.sig.static = sig;
  const v = item.video, o = item.options;
  const thumb = v.thumbnail || "";
  if (thumb) { if (row.img.getAttribute("src") !== thumb) row.img.src = thumb; } else row.img.removeAttribute("src");
  row.duration.textContent = formatDuration(v.duration);
  show(row.duration, Boolean(v.duration));
  row.title.textContent = v.title;
  const date = formatDate(v.upload_date), views = formatViews(v.view_count);
  const link = /^https:\/\//.test(item.url)
    ? h("a", { class: "wl-link", href: item.url, target: "_blank", rel: "noopener noreferrer" }, icon("external"), `Voir sur ${item.platform.label}`)
    : null;
  row.meta.replaceChildren(...[v.channel, date ? `Publiée le ${date}` : "", views].filter(Boolean).map((text, i) => (i ? [" · ", text] : [text])).flat(), link ? " " : "", link || "");
  const subs = subtitleChip(o);
  const chips = [
    { text: item.platform.label }, { text: o.format }, { text: `${o.resolution} max` }, { text: audioLabel(o) }, subs,
    o.size ? { text: `≈ ${formatBytes(o.size)}`, title: "Taille estimée" } : null,
  ].flatMap((chip) => (chip ? [chip] : []));
  row.chips.replaceChildren(...chips.map((c) => h("li", { text: c.text, title: c.title || "" })));
  row.file.replaceChildren("Fichier : ", h("code", { text: `${o.filename || ""}${extension(item)}` }), o.container ? "" : " (extension choisie au téléchargement)");
  (o.notes || []).forEach((note) => row.file.append(h("span", { class: "wl-note", text: note })));
}

function patchBadge(row, item, kind) {
  const job = item.job;
  const ui = job ? uiState(job) : kind;
  const label = job ? listLabel(job) : waitingLabel(item);
  if (row.sig.badge === `${ui}|${label}`) return;
  row.sig.badge = `${ui}|${label}`;
  row.li.dataset.ui = ui;
  row.li.dataset.kind = kind;
  row.badge.dataset.ui = ui;
  row.badge.textContent = label;
}

// Progression d'une tâche active : modifiée en place à chaque lecture.
function patchProgress(row, item) {
  const job = item.job;
  const active = Boolean(job && job.active);
  show(row.bar, active); show(row.barText, active);
  if (!active) return;
  const downloading = DOWNLOAD_PHASES.has(job.phase);
  const post = isPostProcessing(job);
  const processing = post && job.phase !== "converting";
  const measurable = downloading || job.phase === "converting";
  const indeterminate = !processing && (!measurable || (job.progress === 0 && !job.total_bytes));
  const pct = processing ? 100 : job.progress || 0;
  row.bar.dataset.processing = String(processing);
  row.bar.dataset.indeterminate = String(indeterminate);
  row.fill.style.width = `${pct}%`;
  if (indeterminate || processing) row.bar.removeAttribute("aria-valuenow"); else row.bar.setAttribute("aria-valuenow", String(Math.round(pct)));
  const approx = job.total_estimated ? "~" : "";
  let text;
  if (job.status === "pending") text = "En attente de démarrage...";
  else if (post) text = POST_INFO[job.phase]?.title || "Traitement du fichier...";
  else if (!downloading) text = job.phase === "cancelling" ? "Annulation en cours..." : "Préparation...";
  else {
    text = [
      job.progress > 0 ? `${approx}${job.progress.toFixed(1).replace(".", ",")} %` : "",
      job.downloaded_bytes ? `${formatBytes(job.downloaded_bytes)}${job.total_bytes ? ` sur ${approx}${formatBytes(job.total_bytes)}` : ""}` : "",
      job.speed ? `${formatBytes(job.speed)}/s` : "",
      job.eta != null && job.total_bytes ? `${approx}${formatEta(job.eta)} restantes` : "",
    ].filter(Boolean).join(" · ") || "Téléchargement...";
  }
  if (row.barText.textContent !== text) row.barText.textContent = text;
}

// Erreurs, avertissements et fichiers : reconstruits seulement quand leur contenu change.
function patchMessages(row, item, kind) {
  const job = item.job;
  const local = state.errors.get(item.id);
  const messages = [];
  if (item.start_error && !job) messages.push({ cls: "notice notice--error error-box", error: { ...item.start_error, message: `Lancement impossible : ${item.start_error.message}` } });
  if (local) messages.push({ cls: "notice notice--error error-box", error: local });
  if (job && job.error) messages.push({ cls: `notice ${job.status === "cancelled" ? "" : "notice--error "}error-box`, error: job.error });
  if (job && kind === "done" && (job.warnings || []).length) {
    messages.push({ cls: "notice notice--warn error-box", error: { message: "Terminé, mais yt-dlp a signalé des problèmes : ouvrez le suivi détaillé pour les lire." } });
  }
  const sig = JSON.stringify(messages);
  if (row.sig.messages !== sig) {
    row.sig.messages = sig;
    row.messages.replaceChildren(...messages.map(({ cls, error }) => {
      const box = h("div", { class: cls, role: "alert" });
      fillError(box, error);
      return box;
    }));
  }

  const fileList = kind === "done" && job ? job.files : [];
  const fsig = JSON.stringify(fileList);
  if (row.sig.files !== fsig) {
    row.sig.files = fsig;
    row.files.replaceChildren(...fileList.map((f) => {
      const problem = h("p", { class: "file-list__error", role: "alert", hidden: true });
      const link = h("a", { class: "btn btn--primary", href: f.url, download: f.name, "aria-label": `Télécharger ${f.name}`,
        onclick: (event) => { event.preventDefault(); downloadFile(job, f, problem); } }, icon("download"), "Récupérer");
      return h("li", {},
        h("span", { class: "file-list__icon" }, icon(f.kind === "subtitle" ? "captions" : "video")),
        h("div", { class: "file-list__info" }, h("span", { class: "file-list__name", text: f.name }),
          h("div", { class: "file-list__meta", text: `${f.kind === "subtitle" ? "Sous-titres" : "Vidéo"}, ${formatBytes(f.size)}` }), problem),
        link);
    }));
  }
  show(row.files, fileList.length > 0);
  show(row.detail, Boolean(job));
}

const iconButton = (label, name, onclick, disabled = false) =>
  h("button", { type: "button", class: "icon-btn", "aria-label": label, title: label, disabled, onclick }, icon(name));
const textButton = (label, name, cls, onclick, disabled = false) =>
  h("button", { type: "button", class: `btn ${cls}`, disabled, onclick }, icon(name), label);

function patchActions(row, item, kind, index, total) {
  const busy = state.busy.has(item.id);
  const sig = [kind, index, total, busy].join("|");
  if (row.sig.actions === sig) return;
  row.sig.actions = sig;
  const name = item.video.title;
  const remove = (label) => iconButton(`${label} « ${name} »`, "trash", () => removeItem(item), busy);
  let content;
  if (kind === "waiting" || kind === "scheduled") {
    content = [
      textButton(kind === "scheduled" ? "Télécharger maintenant" : "Télécharger", "download", "btn--primary", () => startOne(item), busy),
      h("div", { class: "wl-actions__row" },
        iconButton(`Modifier les réglages de « ${name} »`, "edit", () => editItem(item), busy),
        iconButton(`Monter « ${name} »`, "arrow-up", () => shift(item, -1), busy || index === 0),
        iconButton(`Descendre « ${name} »`, "arrow-down", () => shift(item, 1), busy || index === total - 1),
        remove("Retirer de la liste")),
    ];
  } else if (kind === "active") {
    content = [textButton("Annuler", "x", "btn--danger", () => cancelJob(item), busy || item.job.phase === "cancelling")];
  } else if (kind === "done") {
    content = [h("div", { class: "wl-actions__row" }, remove("Retirer de la liste"))];
  } else {
    content = [textButton("Réessayer", "refresh", "btn--primary", () => retryJob(item), busy), h("div", { class: "wl-actions__row" }, remove("Retirer de la liste"))];
  }
  row.actions.replaceChildren(...content);
}

function patchRow(row, item, index, total) {
  const kind = kindOf(item);
  const inQueue = !item.job;
  patchStatic(row, item);
  patchBadge(row, item, kind);
  patchProgress(row, item);
  patchMessages(row, item, kind);
  patchActions(row, item, kind, index, total);
  row.grip.hidden = !inQueue;
  row.num.hidden = !inQueue;
  if (inQueue) {
    row.num.textContent = String(index + 1);
    row.grip.setAttribute("aria-label", `Déplacer « ${item.video.title} » (position ${index + 1} sur ${total}). Flèches haut et bas pour changer l'ordre.`);
  }
  row.li.classList.toggle("is-launched", !inQueue);
}

function patchById(id) {
  const item = state.items.find((i) => i.id === id), row = rows.get(id);
  if (!item || !row) return;
  const { queue } = splitItems(state.items);
  const index = queue.findIndex((i) => i.id === id);
  patchRow(row, item, Math.max(index, 0), queue.length);
}

// Place les lignes dans la liste, sans recréer celles qui y sont déjà.
function reconcile(list, items, indexed) {
  let cursor = list.firstElementChild;
  items.forEach((item, index) => {
    const row = rows.get(item.id) || createRow(item.id);
    patchRow(row, item, indexed ? index : 0, items.length);
    if (row.li === cursor) cursor = cursor.nextElementSibling;
    else list.insertBefore(row.li, cursor);
  });
}

function render() {
  if (state.drag) return; // ne pas déplacer les lignes sous le pointeur
  const { queue, launched } = splitItems(state.items);
  show(el.initial, !state.loaded);
  const c = counts(state.items, state.scheduledCount);
  show(el.toolbar, c.total > 0);
  show(el.empty, state.loaded && c.total === 0);
  show(el.queueSection, queue.length > 0);
  show(el.launchedSection, launched.length > 0);
  el.queueCount.textContent = plural(queue.length, "vidéo", "vidéos");
  el.launchedCount.textContent = plural(launched.length, "vidéo", "vidéos");
  el.summary.textContent = summaryText(c, state.capacity);
  el.startAll.disabled = c.startable === 0 || el.startAll.getAttribute("aria-busy") === "true";
  el.startAllLabel.textContent = c.startable ? `Lancer toute la liste (${c.startable})` : "Lancer toute la liste";
  show(el.stop, state.scheduledCount > 0);
  show(el.clear, c.done > 0);

  reconcile(el.queue, queue, true);
  reconcile(el.launched, launched, false);
  const wanted = new Set(state.items.map((i) => i.id));
  rows.forEach((row, id) => { if (!wanted.has(id)) { row.li.remove(); rows.delete(id); state.busy.delete(id); state.errors.delete(id); } });
}

// ---------------------------------------------------------------- démarrage
function reportClientError(error) {
  console.error(error);
  toast(`Erreur inattendue dans l'interface : ${error?.message || error}. Rechargez la page si le problème persiste.`, "error");
}
window.addEventListener("error", (event) => {
  if (event.target instanceof HTMLImageElement) return;
  if (event.error) reportClientError(event.error);
});
window.addEventListener("unhandledrejection", (event) => reportClientError(event.reason));

initTheme();
el.form.addEventListener("submit", configureAndAdd);
el.quickBtn.addEventListener("click", quickAdd);
el.optForm.addEventListener("submit", submitOptions);
el.optCancel.addEventListener("click", closeOptions);
el.optDialog.addEventListener("click", (event) => { if (event.target === el.optDialog) closeOptions(); });
el.optDialog.addEventListener("close", () => { dialogState.mode = null; });
el.url.addEventListener("input", () => showUrlError(""));
el.startAll.addEventListener("click", startAll);
el.stop.addEventListener("click", stopScheduling);
el.clear.addEventListener("click", clearFinished);
document.addEventListener("visibilitychange", () => { if (document.hidden) scheduleSync(); else { refresh(); scheduleSync(); } });
window.addEventListener("online", () => { refresh(); scheduleSync(); });
loadSystem();
refresh().then(scheduleSync);
