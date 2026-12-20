import { api, ApiError } from "./api.js";
import { $, clear, describeError, fillError, h, icon, toast } from "./dom.js";
import { downloadFile as fetchFile } from "./files.js";
import { fit, measure, unitLabel } from "./filename.js";
import { formatBytes, formatDate, formatDuration, formatEta, formatViews, languageName } from "./format.js";
import { DOWNLOAD_PHASES, JobStore, POST_INFO, formatClock, isPostProcessing, listDue, listLabel, nextDelay, pillLabel, uiState } from "./jobs.js";
import { initTheme } from "./theme.js";

const PROFILE_NOTES = {
  mp4: "Lisible presque partout",
  webm: "Lecteurs récents",
  mkv: "Meilleure compression, lecteurs récents",
  auto: "Le meilleur format que yt-dlp trouve",
};
const PHASES = {
  starting: "Préparation", video: "Téléchargement de la vidéo", audio: "Téléchargement de l'audio",
  media: "Téléchargement", subtitles: "Téléchargement des sous-titres", processing: "Finalisation du fichier", merging: "Fusion de la vidéo et de l'audio",
  extracting_audio: "Extraction de l'audio", recoding: "Conversion du format", converting: "Conversion en MP4 (H.264 + AAC)",
  cancelling: "Annulation en cours",
};
const END_LABELS = { done: "Téléchargement terminé", failed: "Téléchargement interrompu", cancelled: "Téléchargement annulé" };
const PILL_ICONS = { pending: "clock", done: "check", failed: "alert", cancelled: "ban" };
// Étapes affichées : 0 préparation, 1 téléchargement, 2 finalisation.
const STEP_OF = { starting: 0, video: 1, audio: 1, media: 1, subtitles: 1, processing: 2, merging: 2, extracting_audio: 2, recoding: 2, converting: 2 };
const SUB_MODES = [
  { key: "none", label: "Aucun" }, { key: "manual", label: "Manuels" },
  { key: "auto", label: "Automatiques" }, { key: "both", label: "Manuels et automatiques" },
];

const state = {
  analysis: null, profile: null, resolution: null, audio: "", subsMode: "none",
  manual: new Set(), auto: new Set(), job: null, poll: null, pollStopped: null, listDirty: true, lastListAt: null, phaseSince: null, system: null,
  nameLimit: null, nameUnit: "bytes", checkedName: null, platforms: [], step: null,
};
// Erreurs qui concernent le nom du fichier : affichées sous le champ, qui reprend le focus.
const NAME_ERRORS = new Set(["invalid_filename", "file_exists", "filename_too_long", "filename_invalid"]);

// Registre unique des tâches : la liste, la carte ouverte et le suivi y puisent.
const store = new JobStore();

const el = {
  urlForm: $("#url-form"), url: $("#url"), urlError: $("#url-error"), analyzeBtn: $("#analyze-btn"),
  statusList: $("#status-list"), notice: $("#system-notice"), urlPlatform: $("#url-platform"), platformNotes: $("#platform-notes"),
  loading: $("#analysis-loading"), loadingText: $("#loading-text"), analysis: $("#analysis"),
  thumb: $("#video-thumb"), duration: $("#video-duration"), title: $("#video-title"),
  meta: $("#video-meta"), chips: $("#video-chips"),
  options: $("#options-form"), profiles: $("#profile-choices"), resolutions: $("#resolution-choices"),
  resolutionHint: $("#resolution-hint"), audioBlock: $("#audio-block"), audio: $("#audio-language"),
  audioHint: $("#audio-hint"), subsMode: $("#subs-mode"), subsPanels: $("#subs-panels"),
  subsBlock: $("#subs-block"), summary: $("#summary"), resetBtn: $("#reset-btn"), reviewBtn: $("#review-btn"), waitBtn: $("#waitlist-btn"),
  job: $("#job"), jobThumb: $("#job-thumb"), jobTitle: $("#job-title"), jobSub: $("#job-sub"),
  jobPill: $("#job-pill"), pillIcon: $("#job-pill-icon"), pillText: $("#job-pill-text"), steps: $("#job-steps"), metrics: $("#job-metrics"),
  progress: $("#progress"), progressFill: $("#progress-fill"), post: $("#job-post"), postTitle: $("#post-title"), postDetail: $("#post-detail"), postElapsed: $("#post-elapsed"), phase: $("#job-phase"), percent: $("#job-percent"),
  bytes: $("#job-bytes"), speed: $("#job-speed"), eta: $("#job-eta"), jobError: $("#job-error"),
  files: $("#job-files"), cancelBtn: $("#cancel-btn"), retryBtn: $("#retry-btn"), newBtn: $("#new-btn"),
  recent: $("#recent"), recentList: $("#recent-list"),
  dialog: $("#confirm-dialog"), confirmVideo: $("#confirm-video"), recap: $("#confirm-recap"), confirmDest: $("#confirm-dest"),
  confirmNotes: $("#confirm-notes"),
  name: $("#file-name"), nameExt: $("#name-ext"), nameCount: $("#name-count"), nameNotes: $("#name-notes"),
  nameError: $("#name-error"), nameReset: $("#name-reset"), formError: $("#form-error"),
  jobAlert: $("#job-alert"), jobWarnings: $("#job-warnings"), rename: $("#job-rename"), renameInput: $("#rename-input"),
  renameCount: $("#rename-count"), renameBtn: $("#rename-btn"),
};

const show = (node, visible = true) => { node.hidden = !visible; };
// Miniature indisponible (hors ligne, bloquée) : on garde le cadre sans icône d'image cassée.
document.addEventListener("error", (event) => {
  if (event.target instanceof HTMLImageElement) event.target.style.visibility = "hidden";
}, true);
document.addEventListener("load", (event) => {
  if (event.target instanceof HTMLImageElement) event.target.style.visibility = "";
}, true);
const profileOf = () => state.analysis.profiles.find((p) => p.key === state.profile);
const resolutionOf = () => profileOf().resolutions.find((r) => r.value === state.resolution);
const langLabel = (code) => languageName(code);
const setBusy = (btn, busy) => { btn.setAttribute("aria-busy", String(busy)); btn.disabled = busy; };

// ---------------------------------------------------------------- système
async function loadSystem() {
  try {
    state.system = await api.status();
  } catch (error) {
    clear(el.notice);
    fillError(el.notice, { ...describeError(error), message: `Impossible de lire l'état du serveur : ${error.message}` });
    show(el.notice, true);
    return;
  }
  const s = state.system;
  clear(el.statusList);
  const items = [
    [s.ffmpeg, s.ffmpeg ? "FFmpeg prêt" : "FFmpeg introuvable"],
    [Boolean(s.js_runtime), s.js_runtime ? `Moteur JavaScript : ${s.js_runtime}` : "Moteur JavaScript absent"],
    [s.download_dir_writable, `Dossier : ${s.download_dir}`],
  ];
  items.forEach(([ok, label]) => el.statusList.append(h("li", { "data-ok": String(ok), text: label })));
  show(el.statusList);
  const problems = [];
  if (!s.ffmpeg) problems.push("FFmpeg est introuvable sur le serveur : les téléchargements sont désactivés tant qu'il n'est pas installé.");
  if (!s.download_dir_writable) problems.push("Le dossier de téléchargement n'est pas accessible en écriture. Corrigez YTMOVIE_DIR dans .env.");
  if (!s.js_runtime) problems.push("Aucun moteur JavaScript détecté : YouTube peut limiter les qualités proposées (Facebook n'en a pas besoin). Installez Node.js ou Deno.");
  el.notice.textContent = problems.join(" ");
  show(el.notice, problems.length > 0);
}

// ---------------------------------------------------------------- plateforme
// La liste des plateformes vient du serveur (/api/platforms/) : l'interface n'en garde aucune copie.
// Ce n'est qu'une aide à la saisie ; la validation, elle, est toujours faite par le serveur.
async function loadPlatforms() {
  try {
    state.platforms = (await api.platforms()).platforms;
  } catch (error) {
    state.platforms = []; // sans liste, pas d'aide à la saisie : l'analyse fonctionne quand même
  }
}

function detectPlatform(value) {
  const text = value.trim();
  if (!text) return null;
  let host = "";
  try { host = new URL(text.includes("://") ? text : `https://${text}`).hostname.toLowerCase().replace(/\.$/, ""); } catch (e) { return { unknown: false, partial: true }; }
  const found = state.platforms.find((p) => p.hosts.includes(host));
  if (found) return found;
  // Tant que l'adresse n'a pas de chemin, elle est peut-être encore en cours de saisie.
  const complete = host.includes(".") && text.replace(/^[a-z]+:\/\//i, "").includes("/");
  return complete ? { unknown: true } : { partial: true };
}

function updatePlatformHint() {
  const found = state.platforms.length ? detectPlatform(el.url.value) : null;
  const visible = Boolean(found) && !found.partial;
  show(el.urlPlatform, visible);
  if (!visible) return;
  el.urlPlatform.dataset.state = found.unknown ? "unknown" : "ok";
  el.urlPlatform.textContent = found.unknown
    ? `Site non reconnu : seules les adresses ${state.platforms.map((p) => p.label).join(" et ")} sont acceptées.`
    : `${found.label} détecté.`;
}

const platformLabel = () => state.analysis?.platform?.label || "la plateforme";

// ---------------------------------------------------------------- analyse
function showUrlError(error) {
  if (error) fillError(el.urlError, typeof error === "string" ? { message: error } : error);
  else clear(el.urlError);
  show(el.urlError, Boolean(error));
  el.url.setAttribute("aria-invalid", error ? "true" : "false");
}

async function analyze(event) {
  event.preventDefault();
  const value = el.url.value.trim();
  if (!value) { showUrlError("Collez l'URL d'une vidéo YouTube ou Facebook."); el.url.focus(); return; }
  showUrlError("");
  state.job = null;
  show(el.analysis, false); show(el.job, false);
  markOpenRow();
  show(el.loading, true);
  setBusy(el.analyzeBtn, true);
  const detected = detectPlatform(value);
  const timer = setTimeout(() => { el.loadingText.textContent = `${detected?.label || "Le site"} met du temps à répondre, patientez...`; }, 8000);
  try {
    const data = await api.analyze(value);
    state.analysis = data;
    renderAnalysis(data);
    show(el.loading, false); show(el.analysis, true);
    el.analysis.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) {
    show(el.loading, false);
    showUrlError(describeError(error, "Erreur inattendue pendant l'analyse."));
  } finally {
    clearTimeout(timer);
    el.loadingText.textContent = "Lecture des informations de la vidéo...";
    setBusy(el.analyzeBtn, false);
  }
}

function renderAnalysis(data) {
  const v = data.video;
  el.thumb.src = v.thumbnail || "";
  show(el.thumb, Boolean(v.thumbnail));
  el.duration.textContent = formatDuration(v.duration);
  show(el.duration, Boolean(v.duration));
  el.title.textContent = v.title;
  clear(el.meta);
  [["Chaîne", v.channel], ["Publiée le", formatDate(v.upload_date)], ["Vues", v.view_count ? formatViews(v.view_count).replace(" vues", "") : ""]]
    .filter(([, value]) => value)
    .forEach(([k, value]) => el.meta.append(h("div", {}, h("dt", { text: k }), h("dd", { text: value }))));
  clear(el.chips);
  const chips = [data.platform?.label, `Jusqu'à ${data.available.max_resolution}p`, ...data.available.video_codecs, ...data.available.audio_codecs];
  if (data.audio_languages.length) chips.push(`${data.audio_languages.length} langue(s) audio`);
  const nm = data.subtitles.manual.length, na = data.subtitles.automatic.length;
  if (nm) chips.push(`${nm} sous-titres manuels`);
  if (na) chips.push(`${na} sous-titres automatiques`);
  chips.filter(Boolean).forEach((c) => el.chips.append(h("li", { text: c })));
  listNotes(el.platformNotes, data.notes || []);

  state.profile = data.default_profile;
  state.resolution = null;
  state.audio = data.default_audio_language || "";
  state.manual = new Set(data.subtitles.default_manual);
  state.auto = new Set();
  state.subsMode = state.manual.size ? "manual" : "none";
  buildProfiles(); buildResolutions(); buildAudio(); buildSubs(); updateSummary();
  initName(data.filename);
}

// ---------------------------------------------------------------- options
function buildProfiles() {
  clear(el.profiles);
  state.analysis.profiles.forEach((p) => {
    const input = h("input", { type: "radio", name: "profile", value: p.key, checked: p.key === state.profile,
      onchange: () => { state.profile = p.key; buildResolutions(); updateSummary(); updateNameExt(); } });
    el.profiles.append(h("label", { class: "choice" }, input,
      h("span", { class: "choice__title", text: p.label }),
      h("span", { class: "choice__note", text: `${PROFILE_NOTES[p.key] || ""}${PROFILE_NOTES[p.key] ? ". " : ""}Jusqu'à ${p.resolutions[p.resolutions.length - 1].label}` })));
  });
}

function buildResolutions() {
  const prof = profileOf();
  const values = prof.resolutions.map((r) => r.value);
  if (!values.includes(state.resolution)) {
    const previous = Number(state.resolution);
    const below = prof.resolutions.filter((r) => Number(r.value) <= previous);
    state.resolution = previous && below.length ? below[below.length - 1].value : prof.default_resolution;
  }
  clear(el.resolutions);
  prof.resolutions.forEach((r) => {
    const extra = [r.fps && r.fps >= 50 ? `${r.fps} i/s` : "", r.size ? `≈ ${formatBytes(r.size)}` : ""].filter(Boolean).join("  ");
    el.resolutions.append(h("label", { class: "seg" },
      h("input", { type: "radio", name: "resolution", value: r.value, checked: r.value === state.resolution,
        onchange: () => { state.resolution = r.value; updateSummary(); } }),
      h("span", {}, r.label, extra ? h("small", { text: extra }) : null)));
  });
  el.resolutionHint.textContent = `Seules les résolutions disponibles avec ${prof.label} sont proposées. La vidéo est téléchargée dans la meilleure qualité qui ne dépasse pas ce plafond.`;
}

function buildAudio() {
  const langs = state.analysis.audio_languages;
  clear(el.audio);
  show(el.audio, langs.length > 1);
  if (langs.length > 1) {
    el.audio.append(h("option", { value: "", text: `Automatique (piste par défaut de ${platformLabel()})` }));
    langs.forEach((code) => el.audio.append(h("option", { value: code, text: `${langLabel(code)} (${code})` })));
    el.audio.value = state.audio;
    el.audio.onchange = () => { state.audio = el.audio.value; updateSummary(); };
    el.audioHint.textContent = state.audio ? "Le français est choisi en priorité quand il existe." : "Aucune piste française : la piste par défaut sera utilisée.";
  } else if (langs.length === 1) {
    el.audioHint.textContent = `Une seule piste audio : ${langLabel(langs[0])}.`;
  } else {
    el.audioHint.textContent = `${platformLabel()} n'indique pas la langue de l'audio : la meilleure piste est utilisée automatiquement.`;
  }
}

function buildSubs() {
  const { manual, automatic } = state.analysis.subtitles;
  clear(el.subsMode);
  SUB_MODES.forEach((m) => {
    const available = m.key === "none" || (m.key === "manual" && manual.length) || (m.key === "auto" && automatic.length)
      || (m.key === "both" && manual.length && automatic.length);
    el.subsMode.append(h("label", { class: "seg", title: available ? "" : "Indisponible pour cette vidéo" },
      h("input", { type: "radio", name: "subs-mode", value: m.key, checked: m.key === state.subsMode, disabled: !available,
        onchange: () => { state.subsMode = m.key; buildSubPanels(); updateSummary(); } }),
      h("span", { text: m.label })));
  });
  buildSubPanels();
}

function subPanel(title, entries, selected) {
  const count = h("span", { class: "sub-panel__count" });
  const list = h("ul", { class: "sub-panel__list" });
  const rows = entries.map((entry) => {
    const label = languageName(entry.code, entry.name);
    const box = h("input", { type: "checkbox", value: entry.code, checked: selected.has(entry.code),
      onchange: () => { box.checked ? selected.add(entry.code) : selected.delete(entry.code); refresh(); updateSummary(); } });
    const row = h("li", { "data-q": `${label} ${entry.code}`.toLowerCase() }, h("label", {}, box, label, h("code", { text: entry.code })));
    list.append(row);
    return { row, box, code: entry.code };
  });
  const visible = () => rows.filter((r) => !r.row.hidden);
  const refresh = () => { count.textContent = `${selected.size} sélectionné(s) sur ${entries.length}`; };
  const search = h("input", { type: "search", placeholder: "Filtrer...", "aria-label": `Filtrer les sous-titres ${title.toLowerCase()}`,
    oninput: () => { const q = search.value.trim().toLowerCase(); rows.forEach((r) => { r.row.hidden = q && !r.row.dataset.q.includes(q); }); } });
  const setVisible = (on) => { visible().forEach((r) => { r.box.checked = on; on ? selected.add(r.code) : selected.delete(r.code); }); refresh(); updateSummary(); };
  refresh();
  return h("div", { class: "sub-panel" },
    h("div", { class: "sub-panel__head" }, h("span", { text: `Sous-titres ${title.toLowerCase()}` }), count),
    h("div", { class: "sub-panel__tools" }, search,
      h("button", { type: "button", class: "mini", text: "Tout", onclick: () => setVisible(true) }),
      h("button", { type: "button", class: "mini", text: "Aucun", onclick: () => setVisible(false) })),
    list);
}

function buildSubPanels() {
  clear(el.subsPanels);
  const { manual, automatic } = state.analysis.subtitles;
  if (["manual", "both"].includes(state.subsMode)) el.subsPanels.append(subPanel("Manuels", manual, state.manual));
  if (["auto", "both"].includes(state.subsMode)) el.subsPanels.append(subPanel("Automatiques", automatic, state.auto));
}

function selectedSubs() {
  return {
    manual: ["manual", "both"].includes(state.subsMode) ? [...state.manual] : [],
    automatic: ["auto", "both"].includes(state.subsMode) ? [...state.auto] : [],
  };
}

function describe() {
  const prof = profileOf(), res = resolutionOf(), subs = selectedSubs();
  const nSubs = subs.manual.length + subs.automatic.length;
  return {
    name: `${state.checkedName ?? el.name.value}${profileExtension() === ".ext" ? " (extension automatique)" : profileExtension()}`,
    format: prof.label,
    resolution: `${res.label} maximum`,
    audio: state.analysis.audio_languages.length > 1 ? (state.audio ? langLabel(state.audio) : "Automatique") : (state.analysis.audio_languages[0] ? langLabel(state.analysis.audio_languages[0]) : "Automatique"),
    subtitles: nSubs ? [...subs.manual.map((c) => `${langLabel(c)} (manuel)`), ...subs.automatic.map((c) => `${langLabel(c)} (auto)`)].join(", ") : "Aucun",
    nSubs, size: res.size,
  };
}

function updateSummary() {
  const d = describe();
  clear(el.summary);
  el.summary.append(h("strong", { text: d.format }), `, ${d.resolution}, audio ${d.audio.toLowerCase()}, `,
    d.nSubs ? `${d.nSubs} sous-titre(s)` : "sans sous-titres", d.size ? `, environ ${formatBytes(d.size)}` : "");
}

// ---------------------------------------------------------------- nom du fichier
const profileExtension = () => (profileOf().container ? `.${profileOf().container}` : ".ext");

function updateNameExt() {
  const container = profileOf().container;
  el.nameExt.textContent = profileExtension();
  el.nameExt.title = container
    ? `Extension ajoutée automatiquement : .${container}`
    : "Extension choisie par yt-dlp selon le format retenu (.mp4, .mkv ou .webm)";
}

function updateNameCount() {
  const limit = state.nameLimit;
  const used = measure(el.name.value, state.nameUnit);
  el.nameCount.textContent = limit ? `${used} / ${limit} ${unitLabel(state.nameUnit)}. ` : "";
  el.nameCount.dataset.near = String(Boolean(limit) && used >= limit * 0.9);
}

function listNotes(list, notes) {
  clear(list);
  notes.forEach((note) => list.append(h("li", { text: typeof note === "string" ? note : note.message })));
  show(list, notes.length > 0);
}

function clearNameFeedback() {
  listNotes(el.nameNotes, []);
  clear(el.nameError); show(el.nameError, false);
  el.name.setAttribute("aria-invalid", "false");
}

function showNameError(error) {
  fillError(el.nameError, error);
  show(el.nameError, true);
  el.name.setAttribute("aria-invalid", "true");
  el.name.focus();
}

function initName(info) {
  state.nameLimit = info?.limit ?? null;
  state.nameUnit = info?.unit ?? "bytes";
  state.checkedName = null;
  el.name.value = info?.suggested ?? "";
  clearNameFeedback(); hideFormError(); updateNameCount(); updateNameExt();
}

// Limite la longueur au fil de la frappe (comme un maxlength, mais en octets) et le dit.
function onNameInput() {
  state.checkedName = null;
  hideFormError(); clear(el.nameError); show(el.nameError, false); el.name.setAttribute("aria-invalid", "false");
  const fitted = fit(el.name.value, state.nameLimit, state.nameUnit);
  if (fitted !== el.name.value) {
    const caret = Math.min(el.name.selectionStart ?? fitted.length, fitted.length);
    el.name.value = fitted;
    el.name.setSelectionRange(caret, caret);
    listNotes(el.nameNotes, [`Longueur maximale atteinte : ${state.nameLimit} ${unitLabel(state.nameUnit)}, la limite du système de fichiers du serveur. Le nom a été raccourci.`]);
  } else {
    listNotes(el.nameNotes, []);
  }
  updateNameCount();
}

function resetName() {
  initName(state.analysis.filename);
  el.name.focus();
}

function showFormError(error) {
  fillError(el.formError, error);
  show(el.formError, true);
  el.formError.scrollIntoView({ behavior: "smooth", block: "center" });
}
function hideFormError() { clear(el.formError); show(el.formError, false); }

// ---------------------------------------------------------------- confirmation
async function openConfirm(event) {
  event.preventDefault();
  hideFormError();
  if (state.system && !state.system.ffmpeg) { showFormError({ message: "FFmpeg est introuvable sur le serveur : installez-le d'abord.", code: "ffmpeg_missing" }); return; }
  // Le serveur dit quel nom sera réellement utilisé (nettoyé, raccourci) et si le fichier existe déjà.
  setBusy(el.reviewBtn, true);
  let check;
  try {
    check = await api.checkFilename({ analysis_id: state.analysis.analysis_id, filename: el.name.value });
  } catch (error) {
    if (error.code === "analysis_expired") { show(el.analysis, false); showUrlError(describeError(error)); el.url.focus(); }
    else if (NAME_ERRORS.has(error.code)) showNameError(describeError(error));
    else showFormError(describeError(error, "Impossible de vérifier le nom du fichier."));
    return;
  } finally {
    setBusy(el.reviewBtn, false);
  }
  state.checkedName = check.filename;
  el.name.value = check.filename;
  clearNameFeedback(); updateNameCount();
  listNotes(el.nameNotes, check.notes);
  const d = describe();
  el.confirmVideo.textContent = state.analysis.video.title;
  listNotes(el.confirmNotes, check.notes);
  clear(el.recap);
  [["Nom du fichier", d.name], ["Format", d.format], ["Résolution", d.resolution], ["Langue audio", d.audio], ["Sous-titres", d.subtitles], ["Taille estimée", d.size ? `environ ${formatBytes(d.size)}` : "inconnue"]]
    .forEach(([k, v]) => el.recap.append(h("dt", { text: k }), h("dd", { text: v })));
  el.confirmDest.textContent = state.system ? `Les fichiers seront enregistrés dans : ${state.system.download_dir}` : "";
  el.dialog.showModal();
}

async function startDownload() {
  setBusy(el.reviewBtn, true);
  try {
    const subs = selectedSubs();
    const data = await api.startDownload({
      analysis_id: state.analysis.analysis_id, profile: state.profile, resolution: state.resolution,
      audio_language: state.audio || null, subtitles: subs, filename: state.checkedName ?? el.name.value,
    });
    if (data.already_running) toast("Cette vidéo est déjà en cours de téléchargement : voici sa progression.", "info");
    (data.filename_notes || []).forEach((note) => toast(note.message, "info", 10000));
    openJob(adopt(data.job));
    requestList();
  } catch (error) {
    if (error.code === "analysis_expired") { show(el.analysis, false); showUrlError(describeError(error)); el.url.focus(); }
    else if (NAME_ERRORS.has(error.code)) showNameError(describeError(error));
    else showFormError(describeError(error, "Le téléchargement n'a pas pu démarrer."));
    toast(error.message || "Le téléchargement n'a pas pu démarrer.", "error");
  } finally {
    setBusy(el.reviewBtn, false);
  }
}

// ---------------------------------------------------------------- liste d'attente
// Met la vidéo de côté avec les choix faits ici, sans rien télécharger. Le serveur valide les choix
// et le nom exactement comme pour un téléchargement (et refuse une vidéo déjà dans la liste).
async function addToWaitlist() {
  hideFormError();
  setBusy(el.waitBtn, true);
  try {
    const subs = selectedSubs();
    const data = await api.waitlistAdd({
      analysis_id: state.analysis.analysis_id, profile: state.profile, resolution: state.resolution,
      audio_language: state.audio || null, subtitles: subs, filename: el.name.value,
    });
    (data.filename_notes || []).forEach((note) => toast(note.message, "info", 10000));
    toast(`« ${data.item.video.title} » est dans la liste d'attente (${data.count} au total). Retrouvez-la dans l'onglet « Liste d'attente ».`, "success", 8000);
    resetAll();
  } catch (error) {
    if (error.code === "analysis_expired") { show(el.analysis, false); showUrlError(describeError(error)); el.url.focus(); }
    else if (NAME_ERRORS.has(error.code)) showNameError(describeError(error));
    else showFormError(describeError(error, "La vidéo n'a pas pu être ajoutée à la liste d'attente."));
    toast(error.message || "La vidéo n'a pas pu être ajoutée à la liste d'attente.", "error");
  } finally {
    setBusy(el.waitBtn, false);
  }
}

// ---------------------------------------------------------------- tâche
function openJob(job) {
  state.job = store.get(job.id) || adopt(job);
  state.pollStopped = null;
  hideJobAlert(); pollFailures = 0;
  show(el.analysis, false); show(el.loading, false); show(el.job, true);
  renderJob(state.job);
  markOpenRow();
  el.job.scrollIntoView({ behavior: "smooth", block: "start" });
  scheduleSync();
}

function renderJob(job) {
  el.jobThumb.src = job.video.thumbnail || "";
  show(el.jobThumb, Boolean(job.video.thumbnail));
  el.jobTitle.textContent = job.video.title;
  const sub = [job.platform?.label, job.video.channel, job.attempts > 1 ? `tentative ${job.attempts}` : ""].filter(Boolean).join(", ");
  el.jobSub.textContent = sub;

  const ui = uiState(job);
  if (state.phaseSince?.id !== job.id || state.phaseSince.phase !== job.phase) state.phaseSince = { id: job.id, phase: job.phase, at: Date.now() };
  renderState(job, ui);

  const downloading = job.active && DOWNLOAD_PHASES.has(job.phase);
  const post = isPostProcessing(job);
  const measurable = downloading || (job.active && job.phase === "converting");
  // Post-traitement sans pourcentage (fusion, extraction...) : le transfert est fini, la barre est
  // pleine et un balayage indique que le travail continue. Pas de pourcentage inventé.
  const processing = post && job.phase !== "converting";
  const indeterminate = job.active && !processing && (!measurable || job.progress === 0 && !job.total_bytes);
  const pct = job.status === "done" || processing ? 100 : job.progress;
  el.progress.dataset.processing = String(processing);
  el.progress.dataset.indeterminate = String(indeterminate);
  el.progress.setAttribute("aria-busy", String(job.active));
  el.progressFill.style.width = `${pct}%`;
  if (indeterminate || processing) el.progress.removeAttribute("aria-valuenow");
  else el.progress.setAttribute("aria-valuenow", String(Math.round(pct)));

  const approx = job.total_estimated ? "~" : "";
  el.phase.textContent = job.active ? (job.status === "pending" ? "En attente" : post ? "Transfert terminé, traitement en cours" : PHASES[job.phase] || "Téléchargement") : END_LABELS[job.status];
  const showPercent = job.active ? measurable && job.progress > 0 : pct > 0;
  el.percent.textContent = showPercent ? `${job.active ? approx : ""}${pct.toFixed(job.active ? 1 : 0).replace(".", ",")} %` : "";

  // Indicateur dédié au post-traitement (fusion vidéo/audio...) : activité + durée écoulée.
  show(el.post, post);
  if (post) {
    const info = POST_INFO[job.phase];
    el.postTitle.textContent = info.title;
    el.postDetail.textContent = info.detail + (job.downloaded_bytes ? ` ${formatBytes(job.downloaded_bytes)} téléchargés.` : "");
    tickPostClock();
  }

  // Taille, vitesse et temps restant n'ont de sens que pendant le transfert d'octets.
  show(el.metrics, job.active && !post);
  const setMetric = (node, value, sub) => {
    node.replaceChildren(...[value || "—", sub ? h("small", { text: sub }) : null].filter(Boolean));
    node.dataset.empty = String(!value);
  };
  setMetric(el.bytes, downloading && job.downloaded_bytes ? formatBytes(job.downloaded_bytes) : "",
    downloading && job.downloaded_bytes && job.total_bytes ? `sur ${approx}${formatBytes(job.total_bytes)}` : "");
  setMetric(el.speed, downloading && job.speed ? `${formatBytes(job.speed)}/s` : "");
  setMetric(el.eta, downloading && job.eta != null && job.total_bytes ? `${approx}${formatEta(job.eta)}` : "");

  if (job.error) fillError(el.jobError, job.error); else clear(el.jobError);
  el.jobError.classList.toggle("notice--error", job.status !== "cancelled");
  show(el.jobError, Boolean(job.error));
  renderRename(job);
  renderWarnings(job);

  clear(el.files);
  job.files.forEach((f) => {
    const problem = h("p", { class: "file-list__error", role: "alert", hidden: true });
    const link = h("a", { class: "btn btn--primary", href: f.url, download: f.name, "aria-label": `Télécharger ${f.name}`,
      onclick: (event) => { event.preventDefault(); fetchFile(job, f, problem); } }, icon("download"), "Télécharger");
    el.files.append(h("li", {},
      h("span", { class: "file-list__icon" }, icon(f.kind === "subtitle" ? "captions" : "video")),
      h("div", { class: "file-list__info" }, h("span", { class: "file-list__name", text: f.name }),
        h("div", { class: "file-list__meta", text: `${f.kind === "subtitle" ? "Sous-titres" : "Vidéo"}, ${formatBytes(f.size)}` }), problem),
      link));
  });
  show(el.files, job.status === "done" && job.files.length > 0);
  if (job.status === "done" && state.system) {
    el.jobSub.textContent = `${sub ? sub + ". " : ""}Enregistré dans ${state.system.download_dir}`;
  }

  show(el.cancelBtn, job.active && job.phase !== "cancelling");
  show(el.retryBtn, !job.active && (job.status === "failed" || job.status === "cancelled"));
  show(el.newBtn, !job.active);
}

// Pastille d'état, couleur de la carte et étapes. Le DOM n'est touché que si l'état change,
// pour ne pas relancer les animations à chaque interrogation du serveur.
function renderState(job, ui) {
  el.job.dataset.ui = ui;
  const label = pillLabel(job);
  if (el.pillText.textContent !== label) el.pillText.textContent = label;
  if (el.jobPill.dataset.ui !== ui) {
    el.jobPill.dataset.ui = ui;
    el.pillIcon.replaceChildren(ui === "merging" ? h("span", { class: "status-pill__ring" })
      : PILL_ICONS[ui] ? icon(PILL_ICONS[ui]) : h("span", { class: "status-pill__dot" }));
  }
  let current = STEP_OF[job.phase];
  if (job.status === "pending") current = 0;
  if (current === undefined) current = state.step?.id === job.id ? state.step.value : (job.progress > 0 ? 1 : 0);
  if (job.active && STEP_OF[job.phase] !== undefined) state.step = { id: job.id, value: current };
  [...el.steps.children].forEach((li, index) => {
    const stage = ui === "done" || index < current ? "done" : index === current ? "current" : "todo";
    li.dataset.state = stage;
    if (stage === "current") li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
  });
}

// Échec causé par le nom du fichier : on propose d'en saisir un autre sans tout recommencer.
function renderRename(job) {
  const nameFailure = job.status === "failed" && job.error && NAME_ERRORS.has(job.error.code);
  show(el.rename, Boolean(nameFailure));
  if (!nameFailure) return;
  if (el.rename.dataset.job !== job.id) {
    el.rename.dataset.job = job.id;
    el.renameInput.value = job.filename?.stem || "";
  }
  state.nameLimit = job.filename?.limit ?? null;
  state.nameUnit = job.filename?.unit ?? "bytes";
  updateRenameCount();
}

function updateRenameCount() {
  const used = measure(el.renameInput.value, state.nameUnit);
  el.renameCount.textContent = state.nameLimit ? `${used} / ${state.nameLimit} ${unitLabel(state.nameUnit)}` : "";
}

function renderWarnings(job) {
  const list = job.warnings || [];
  show(el.jobWarnings, list.length > 0);
  if (!list.length) { clear(el.jobWarnings); return; }
  const missing = list.filter((w) => w.startsWith("Sous-titres demandés"));
  const others = list.filter((w) => !missing.includes(w));
  clear(el.jobWarnings);
  missing.forEach((w) => el.jobWarnings.append(h("p", { class: "error-box__message", text: w })));
  if (!missing.length) el.jobWarnings.append(h("p", { class: "error-box__message", text: "Le téléchargement est terminé, mais yt-dlp a signalé des problèmes." }));
  if (others.length) {
    el.jobWarnings.append(h("details", { class: "error-box__more", open: !missing.length },
      h("summary", { text: `Messages de yt-dlp (${others.length})` }),
      h("pre", { class: "error-box__detail", text: others.join("\n") })));
  }
}

function showJobAlert(error) {
  fillError(el.jobAlert, describeError(error));
  show(el.jobAlert, true);
}
function hideJobAlert() { clear(el.jobAlert); show(el.jobAlert, false); }

// ---------------------------------------------------------------- synchronisation
// Une seule boucle suit tout : le détail de la tâche ouverte (chaque seconde) et la liste des
// récents (pour les autres tâches actives, après un changement important, et de temps en temps
// pour voir un autre onglet). Les réponses passent toutes par `store`, qui ignore une réponse
// plus ancienne que ce que l'on sait déjà : ni donnée périmée, ni retour en arrière.
let pollFailures = 0, listFailures = 0, recentFailed = false;
let listInFlight = null, ticking = false, rerun = false, lastTickError = "";

const adopt = (job) => store.apply(job, store.ticket()).job;
const openId = () => (state.job && !el.job.hidden ? state.job.id : null);
const openActive = () => Boolean(state.job && state.job.active && !el.job.hidden && state.pollStopped !== state.job.id);
const othersActive = () => store.order.some((id) => id !== state.job?.id && store.get(id)?.active);

function scheduleSync() {
  clearTimeout(state.poll);
  state.poll = null;
  const delay = nextDelay({ openActive: openActive(), othersActive: othersActive(), hidden: document.hidden, failures: Math.max(pollFailures, listFailures) });
  if (delay != null) state.poll = setTimeout(syncTick, delay);
}

async function syncTick() {
  if (ticking) { rerun = true; return; }
  ticking = true;
  clearTimeout(state.poll);
  state.poll = null;
  try {
    const work = [];
    const open = openActive();
    if (open) work.push(refreshOpen(state.job.id));
    if (listDue({ now: Date.now(), lastListAt: state.lastListAt, dirty: state.listDirty, openActive: open, othersActive: othersActive(), hidden: document.hidden })) work.push(requestList());
    await Promise.all(work);
  } catch (error) {
    if (error?.message !== lastTickError) { lastTickError = error?.message; reportClientError(error); }
  } finally {
    ticking = false;
  }
  if (rerun) { rerun = false; syncTick(); return; }
  tickPostClock();
  scheduleSync();
}

// Retour sur un onglet masqué, reconnexion : on relit tout de suite plutôt que d'attendre.
function syncNow() { state.listDirty = true; syncTick(); }

// Durée écoulée de l'étape de post-traitement en cours (mesurée par le navigateur : le serveur
// n'enregistre pas l'heure de début de l'étape, donc après un rechargement elle repart de zéro).
function tickPostClock() {
  const job = state.job;
  if (job && isPostProcessing(job) && state.phaseSince?.id === job.id) el.postElapsed.textContent = formatClock(Date.now() - state.phaseSince.at);
}

async function refreshOpen(id) {
  const ticket = store.ticket();
  try {
    const { job } = await api.getDownload(id);
    if (pollFailures) hideJobAlert();
    pollFailures = 0;
    reflect(store.apply(job, ticket));
  } catch (error) {
    if (!state.job || state.job.id !== id) return;
    if (error.status === 404) {
      showJobAlert({ ...describeError(error), message: "Ce téléchargement n'existe plus sur le serveur : le suivi est arrêté." });
      toast("Ce téléchargement n'existe plus sur le serveur : le suivi est arrêté.", "error");
      state.pollStopped = id;
      // Plus rien à annuler ni à suivre : on laisse l'utilisateur repartir, et la liste se remet à jour.
      show(el.cancelBtn, false); show(el.newBtn, true);
      requestList();
      return;
    }
    pollFailures += 1;
    showJobAlert({ ...describeError(error), message: `${error.message} Nouvelle tentative en cours (échec n° ${pollFailures}).` });
    if (pollFailures === 3) toast("Connexion au serveur perdue : le suivi reprendra dès qu'elle revient.", "error");
  }
}

// Répercute une version plus récente d'une tâche : sa ligne dans les récents, puis la carte si elle est ouverte.
function reflect({ stale, changed, job }) {
  if (stale || !changed) return;
  const row = rows.get(job.id);
  if (row) patchRow(row, job);
  reflectOpen(job);
}

function reflectOpen(job) {
  const current = state.job;
  if (!current || current.id !== job.id || current === job) return;
  const wasActive = current.active;
  state.job = job;
  renderJob(job);
  if (wasActive && !job.active) { announceEnd(job); requestList(); }
}

function announceEnd(job) {
  if (job.status === "done") toast("Téléchargement terminé.", "success");
  else if (job.status === "cancelled") toast("Téléchargement annulé.", "info");
  else if (job.status === "failed") toast(`Le téléchargement a échoué${job.error?.message ? ` : ${job.error.message}` : "."}`, "error");
}

async function jobAction(fn, id = state.job.id, onSuccess = null) {
  hideJobAlert();
  const ticket = store.ticket();
  try {
    const { job, filename_notes: notes } = await fn(id);
    (notes || []).forEach((note) => toast(note.message, "info", 10000));
    if (onSuccess) onSuccess();
    state.pollStopped = null; pollFailures = 0;
    reflect(store.apply(job, ticket));
    requestList();
    scheduleSync();
  } catch (error) {
    showJobAlert(error);
    toast(error.message, "error");
  }
}

async function renameAndRetry(event) {
  event.preventDefault();
  setBusy(el.renameBtn, true);
  const id = state.job.id;
  const value = el.renameInput.value;
  try {
    await jobAction((jobId) => api.retryDownload(jobId, { filename: value }), id, () => { el.rename.dataset.job = ""; });
  } finally {
    setBusy(el.renameBtn, false);
  }
}

function resetAll() {
  state.job = null; state.analysis = null;
  hideJobAlert(); pollFailures = 0;
  show(el.job, false); show(el.analysis, false); show(el.loading, false);
  el.url.value = ""; showUrlError("");
  markOpenRow();
  scheduleSync();
  el.url.focus(); window.scrollTo({ top: 0, behavior: "smooth" });
}

// ---------------------------------------------------------------- récents
// Lecture de la liste : une seule requête à la fois (les demandes simultanées en partagent une).
function requestList({ resume = false } = {}) {
  if (listInFlight) return listInFlight;
  listInFlight = fetchList(resume).finally(() => { listInFlight = null; });
  return listInFlight;
}

async function fetchList(resume) {
  const ticket = store.ticket();
  state.listDirty = false;
  let jobs;
  try {
    ({ jobs } = await api.listDownloads());
    recentFailed = false; listFailures = 0;
  } catch (error) {
    state.listDirty = true; listFailures += 1;
    if (!recentFailed) toast(`Impossible de charger l'historique des téléchargements : ${error.message}`, "error");
    recentFailed = true;
    return;
  }
  state.lastListAt = Date.now();
  const result = store.applyList(jobs, ticket, state.job?.id);
  if (!result.stale) renderRecent(store.listed());
  const open = state.job && result.changedIds.includes(state.job.id) ? store.get(state.job.id) : null;
  if (open) reflectOpen(open);
  if (resume && !state.job) {
    const running = store.listed().find((j) => j.active);
    if (running) openJob(running);
  }
}

// Les lignes sont créées une fois par tâche puis modifiées en place : pas de doublon, pas de
// miniature rechargée, pas de focus perdu, et rien n'est touché quand rien n'a changé.
const rows = new Map();

function createRow(id) {
  const img = h("img", { alt: "", referrerpolicy: "no-referrer", loading: "lazy" });
  const title = h("span", { class: "recent-item__title" });
  const sub = h("span", { class: "recent-item__sub" });
  const fill = h("i");
  const bar = h("span", { class: "mini-progress", "aria-hidden": "true", hidden: true }, fill);
  const badge = h("span", { class: "badge" });
  const btn = h("button", { type: "button", class: "recent-item", onclick: () => { const job = store.get(id); if (job) openJob(job); } },
    img, h("span", { class: "recent-item__text" }, title, sub, bar), badge);
  const row = { li: h("li", {}, btn), btn, img, title, sub, bar, fill, badge, sig: "" };
  rows.set(id, row);
  return row;
}

function patchRow(row, job) {
  const ui = uiState(job);
  const sub = [job.platform?.label, job.video.channel, job.options.resolution ? `${job.options.resolution}p max` : ""].filter(Boolean).join(", ");
  const label = listLabel(job);
  const thumb = job.video.thumbnail || "";
  const sig = [ui, label, job.progress, job.video.title, sub, thumb].join("|");
  if (sig === row.sig) return;
  row.sig = sig;
  row.btn.dataset.ui = ui;
  row.badge.dataset.ui = ui;
  row.badge.textContent = label;
  row.title.textContent = job.video.title;
  row.sub.textContent = sub;
  if (thumb) { if (row.img.getAttribute("src") !== thumb) row.img.src = thumb; } else row.img.removeAttribute("src");
  row.bar.hidden = !job.active;
  row.bar.dataset.processing = String(isPostProcessing(job) && job.phase !== "converting");
  row.fill.style.width = `${job.progress || 0}%`;
}

function renderRecent(jobs) {
  show(el.recent, jobs.length > 0);
  const wanted = new Set(jobs.map((job) => job.id));
  let cursor = el.recentList.firstElementChild;
  jobs.forEach((job) => {
    const row = rows.get(job.id) || createRow(job.id);
    patchRow(row, job);
    if (row.li === cursor) cursor = cursor.nextElementSibling;
    else el.recentList.insertBefore(row.li, cursor);
  });
  rows.forEach((row, id) => { if (!wanted.has(id)) { row.li.remove(); rows.delete(id); } });
  markOpenRow();
}

// Repère dans la liste la tâche dont la carte est affichée.
function markOpenRow() {
  const id = openId();
  rows.forEach((row, rowId) => {
    if (rowId === id) row.btn.setAttribute("aria-current", "true"); else row.btn.removeAttribute("aria-current");
  });
}

// Le lien « Suivi détaillé » de la liste d'attente pointe vers /?job=<id> : on ouvre la carte de cette tâche.
async function openFromLink() {
  const id = new URLSearchParams(location.search).get("job");
  if (!id) return;
  history.replaceState(null, "", location.pathname);
  try {
    const { job } = await api.getDownload(id);
    openJob(adopt(job));
  } catch (error) {
    toast(error.status === 404 ? "Ce téléchargement n'existe plus sur le serveur." : error.message, "error");
  }
}

// ---------------------------------------------------------------- démarrage
// Filet de sécurité : une erreur JavaScript imprévue ne doit jamais passer inaperçue.
function reportClientError(error) {
  console.error(error);
  toast(`Erreur inattendue dans l'interface : ${error?.message || error}. Rechargez la page si le problème persiste.`, "error");
}
window.addEventListener("error", (event) => {
  if (event.target instanceof HTMLImageElement) return; // miniatures : gérées plus haut
  if (event.error) reportClientError(event.error);
});
window.addEventListener("unhandledrejection", (event) => reportClientError(event.reason));

initTheme();
el.name.addEventListener("input", onNameInput);
el.nameReset.addEventListener("click", resetName);
el.renameInput.addEventListener("input", () => {
  const fitted = fit(el.renameInput.value, state.nameLimit, state.nameUnit);
  if (fitted !== el.renameInput.value) el.renameInput.value = fitted;
  updateRenameCount();
});
el.rename.addEventListener("submit", renameAndRetry);
el.urlForm.addEventListener("submit", analyze);
el.url.addEventListener("input", () => { showUrlError(""); updatePlatformHint(); });
el.options.addEventListener("submit", openConfirm);
el.resetBtn.addEventListener("click", resetAll);
el.waitBtn.addEventListener("click", addToWaitlist);
el.newBtn.addEventListener("click", resetAll);
el.cancelBtn.addEventListener("click", () => jobAction(api.cancelDownload));
el.retryBtn.addEventListener("click", () => jobAction(api.retryDownload));
el.dialog.addEventListener("click", (event) => { if (event.target === el.dialog) el.dialog.close(); });
el.dialog.addEventListener("close", () => { if (el.dialog.returnValue === "ok") startDownload(); el.dialog.returnValue = ""; });
loadPlatforms().then(updatePlatformHint);
document.addEventListener("visibilitychange", () => { if (document.hidden) scheduleSync(); else syncNow(); });
window.addEventListener("online", syncNow);
loadSystem().then(() => requestList({ resume: true })).then(openFromLink).then(scheduleSync);
