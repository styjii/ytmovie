import { api, ApiError } from "./api.js";
import { $, clear, h, toast } from "./dom.js";
import { formatBytes, formatDate, formatDuration, formatEta, formatViews, languageName } from "./format.js";
import { initTheme } from "./theme.js";

const PROFILE_NOTES = {
  mp4: "Lisible presque partout",
  webm: "Lecteurs récents",
  mkv: "Meilleure compression, lecteurs récents",
  auto: "Le meilleur format que yt-dlp trouve",
};
const PHASES = {
  starting: "Préparation", video: "Téléchargement de la vidéo", audio: "Téléchargement de l'audio",
  media: "Téléchargement", subtitles: "Téléchargement des sous-titres", processing: "Assemblage et conversion",
  cancelling: "Annulation en cours",
};
const STATUS_LABELS = { pending: "En attente", running: "En cours", done: "Terminé", failed: "Échec", cancelled: "Annulé" };
const SUB_MODES = [
  { key: "none", label: "Aucun" }, { key: "manual", label: "Manuels" },
  { key: "auto", label: "Automatiques" }, { key: "both", label: "Manuels et automatiques" },
];

const state = {
  analysis: null, profile: null, resolution: null, audio: "", subsMode: "none",
  manual: new Set(), auto: new Set(), job: null, poll: null, system: null,
};

const el = {
  urlForm: $("#url-form"), url: $("#url"), urlError: $("#url-error"), analyzeBtn: $("#analyze-btn"),
  statusList: $("#status-list"), notice: $("#system-notice"),
  loading: $("#analysis-loading"), loadingText: $("#loading-text"), analysis: $("#analysis"),
  thumb: $("#video-thumb"), duration: $("#video-duration"), title: $("#video-title"),
  meta: $("#video-meta"), chips: $("#video-chips"),
  options: $("#options-form"), profiles: $("#profile-choices"), resolutions: $("#resolution-choices"),
  resolutionHint: $("#resolution-hint"), audioBlock: $("#audio-block"), audio: $("#audio-language"),
  audioHint: $("#audio-hint"), subsMode: $("#subs-mode"), subsPanels: $("#subs-panels"),
  subsBlock: $("#subs-block"), summary: $("#summary"), resetBtn: $("#reset-btn"), reviewBtn: $("#review-btn"),
  job: $("#job"), jobThumb: $("#job-thumb"), jobTitle: $("#job-title"), jobSub: $("#job-sub"),
  reel: $("#reel"), reelFill: $("#reel-fill"), phase: $("#job-phase"), percent: $("#job-percent"),
  bytes: $("#job-bytes"), speed: $("#job-speed"), eta: $("#job-eta"), jobError: $("#job-error"),
  files: $("#job-files"), cancelBtn: $("#cancel-btn"), retryBtn: $("#retry-btn"), newBtn: $("#new-btn"),
  recent: $("#recent"), recentList: $("#recent-list"),
  dialog: $("#confirm-dialog"), confirmVideo: $("#confirm-video"), recap: $("#confirm-recap"), confirmDest: $("#confirm-dest"),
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
  } catch (e) { return; }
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
  if (!s.js_runtime) problems.push("Aucun moteur JavaScript détecté : YouTube peut limiter les qualités proposées. Installez Node.js ou Deno.");
  el.notice.textContent = problems.join(" ");
  show(el.notice, problems.length > 0);
}

// ---------------------------------------------------------------- analyse
function showUrlError(message) {
  el.urlError.textContent = message || "";
  show(el.urlError, Boolean(message));
  el.url.setAttribute("aria-invalid", message ? "true" : "false");
}

async function analyze(event) {
  event.preventDefault();
  const value = el.url.value.trim();
  if (!value) { showUrlError("Collez l'URL d'une vidéo YouTube."); el.url.focus(); return; }
  showUrlError("");
  stopPolling();
  show(el.analysis, false); show(el.job, false);
  show(el.loading, true);
  setBusy(el.analyzeBtn, true);
  const timer = setTimeout(() => { el.loadingText.textContent = "YouTube met du temps à répondre, patientez..."; }, 8000);
  try {
    const data = await api.analyze(value);
    state.analysis = data;
    renderAnalysis(data);
    show(el.loading, false); show(el.analysis, true);
    el.analysis.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) {
    show(el.loading, false);
    showUrlError(error instanceof ApiError ? error.message : "Erreur inattendue pendant l'analyse.");
  } finally {
    clearTimeout(timer);
    el.loadingText.textContent = "Lecture des informations de la vidéo...";
    setBusy(el.analyzeBtn, false);
  }
}

function renderAnalysis(data) {
  const v = data.video;
  el.thumb.src = v.thumbnail;
  el.duration.textContent = formatDuration(v.duration);
  show(el.duration, Boolean(v.duration));
  el.title.textContent = v.title;
  clear(el.meta);
  [["Chaîne", v.channel], ["Publiée le", formatDate(v.upload_date)], ["Vues", v.view_count ? formatViews(v.view_count).replace(" vues", "") : ""]]
    .filter(([, value]) => value)
    .forEach(([k, value]) => el.meta.append(h("div", {}, h("dt", { text: k }), h("dd", { text: value }))));
  clear(el.chips);
  const chips = [`Jusqu'à ${data.available.max_resolution}p`, ...data.available.video_codecs, ...data.available.audio_codecs];
  if (data.audio_languages.length) chips.push(`${data.audio_languages.length} langue(s) audio`);
  const nm = data.subtitles.manual.length, na = data.subtitles.automatic.length;
  if (nm) chips.push(`${nm} sous-titres manuels`);
  if (na) chips.push(`${na} sous-titres automatiques`);
  chips.forEach((c) => el.chips.append(h("li", { text: c })));

  state.profile = data.default_profile;
  state.resolution = null;
  state.audio = data.default_audio_language || "";
  state.manual = new Set(data.subtitles.default_manual);
  state.auto = new Set();
  state.subsMode = state.manual.size ? "manual" : "none";
  buildProfiles(); buildResolutions(); buildAudio(); buildSubs(); updateSummary();
}

// ---------------------------------------------------------------- options
function buildProfiles() {
  clear(el.profiles);
  state.analysis.profiles.forEach((p) => {
    const input = h("input", { type: "radio", name: "profile", value: p.key, checked: p.key === state.profile,
      onchange: () => { state.profile = p.key; buildResolutions(); updateSummary(); } });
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
    el.audio.append(h("option", { value: "", text: "Automatique (piste par défaut de YouTube)" }));
    langs.forEach((code) => el.audio.append(h("option", { value: code, text: `${langLabel(code)} (${code})` })));
    el.audio.value = state.audio;
    el.audio.onchange = () => { state.audio = el.audio.value; updateSummary(); };
    el.audioHint.textContent = state.audio ? "Le français est choisi en priorité quand il existe." : "Aucune piste française : la piste par défaut sera utilisée.";
  } else if (langs.length === 1) {
    el.audioHint.textContent = `Une seule piste audio : ${langLabel(langs[0])}.`;
  } else {
    el.audioHint.textContent = "YouTube n'indique pas la langue de l'audio : la meilleure piste est utilisée automatiquement.";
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

// ---------------------------------------------------------------- confirmation
function openConfirm(event) {
  event.preventDefault();
  if (state.system && !state.system.ffmpeg) { toast("FFmpeg est introuvable sur le serveur : installez-le d'abord.", "error"); return; }
  const d = describe();
  el.confirmVideo.textContent = state.analysis.video.title;
  clear(el.recap);
  [["Format", d.format], ["Résolution", d.resolution], ["Langue audio", d.audio], ["Sous-titres", d.subtitles], ["Taille estimée", d.size ? `environ ${formatBytes(d.size)}` : "inconnue"]]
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
      audio_language: state.audio || null, subtitles: subs,
    });
    if (data.already_running) toast("Cette vidéo est déjà en cours de téléchargement : voici sa progression.", "info");
    openJob(data.job);
  } catch (error) {
    toast(error.message, "error", 9000);
    if (error.code === "analysis_expired") { show(el.analysis, false); showUrlError(error.message); el.url.focus(); }
  } finally {
    setBusy(el.reviewBtn, false);
  }
}

// ---------------------------------------------------------------- tâche
function openJob(job) {
  stopPolling();
  state.job = job;
  show(el.analysis, false); show(el.loading, false); show(el.job, true);
  renderJob(job);
  el.job.scrollIntoView({ behavior: "smooth", block: "start" });
  if (job.active) schedulePoll();
  loadRecent();
}

function renderJob(job) {
  el.jobThumb.src = job.video.thumbnail || "";
  show(el.jobThumb, Boolean(job.video.thumbnail));
  el.jobTitle.textContent = job.video.title;
  const sub = [job.video.channel, job.attempts > 1 ? `tentative ${job.attempts}` : ""].filter(Boolean).join(", ");
  el.jobSub.textContent = sub;

  const indeterminate = job.active && (["starting", "processing", "cancelling"].includes(job.phase) || (job.progress === 0 && !job.total_bytes));
  el.reel.dataset.state = indeterminate ? "indeterminate" : job.status === "running" || job.status === "pending" ? "running" : job.status;
  el.reelFill.style.width = `${job.status === "done" ? 100 : job.progress}%`;
  el.reel.setAttribute("aria-valuenow", String(Math.round(job.status === "done" ? 100 : job.progress)));

  el.phase.textContent = job.active ? (PHASES[job.phase] || "Téléchargement") : STATUS_LABELS[job.status];
  el.percent.textContent = job.active && job.progress > 0 ? `${job.progress.toFixed(1).replace(".", ",")} %` : "";
  el.bytes.textContent = job.active && job.downloaded_bytes ? `${formatBytes(job.downloaded_bytes)}${job.total_bytes ? ` sur ${formatBytes(job.total_bytes)}` : ""}` : "";
  el.speed.textContent = job.active && job.speed ? `${formatBytes(job.speed)}/s` : "";
  el.eta.textContent = job.active && job.eta != null ? `reste ${formatEta(job.eta)}` : "";

  show(el.jobError, Boolean(job.error));
  el.jobError.textContent = job.error ? job.error.message : "";

  clear(el.files);
  job.files.forEach((f) => el.files.append(h("li", {},
    h("div", {}, h("span", { class: "file-list__name", text: f.name }), h("div", { class: "file-list__meta", text: `${f.kind === "subtitle" ? "Sous-titres" : "Vidéo"}, ${formatBytes(f.size)}` })),
    h("a", { href: f.url, text: "Télécharger le fichier", download: f.name }))));
  show(el.files, job.status === "done" && job.files.length > 0);
  if (job.status === "done" && state.system) {
    el.jobSub.textContent = `${sub ? sub + ". " : ""}Enregistré dans ${state.system.download_dir}`;
  }

  show(el.cancelBtn, job.active && job.phase !== "cancelling");
  show(el.retryBtn, !job.active && (job.status === "failed" || job.status === "cancelled"));
  show(el.newBtn, !job.active);
}

function schedulePoll() {
  stopPolling();
  state.poll = setTimeout(pollJob, 1000);
}
function stopPolling() { clearTimeout(state.poll); state.poll = null; }

let pollFailures = 0;
async function pollJob() {
  const current = state.job;
  if (!current) return;
  try {
    const { job } = await api.getDownload(current.id);
    pollFailures = 0;
    if (!state.job || state.job.id !== job.id) return;
    state.job = job;
    renderJob(job);
    if (job.active) schedulePoll();
    else { loadRecent(); if (job.status === "done") toast("Téléchargement terminé.", "success"); }
  } catch (error) {
    if (error.status === 404) { return; }
    if (++pollFailures === 3) toast("Connexion au serveur perdue, nouvelle tentative...", "error");
    schedulePoll();
  }
}

async function job_action(fn) {
  try {
    const { job } = await fn(state.job.id);
    state.job = job; renderJob(job);
    if (job.active) schedulePoll();
  } catch (error) { toast(error.message, "error", 9000); }
}

function resetAll() {
  stopPolling();
  state.job = null; state.analysis = null;
  show(el.job, false); show(el.analysis, false); show(el.loading, false);
  el.url.value = ""; showUrlError("");
  el.url.focus(); window.scrollTo({ top: 0, behavior: "smooth" });
}

// ---------------------------------------------------------------- récents
async function loadRecent(resume = false) {
  let jobs;
  try { ({ jobs } = await api.listDownloads()); } catch (e) { return; }
  clear(el.recentList);
  show(el.recent, jobs.length > 0);
  jobs.forEach((job) => {
    el.recentList.append(h("li", {}, h("button", { type: "button", class: "recent-item", onclick: () => openJob(job) },
      h("img", { src: job.video.thumbnail || "", alt: "", referrerpolicy: "no-referrer", loading: "lazy" }),
      h("span", {}, h("span", { class: "recent-item__title", text: job.video.title }),
        h("span", { class: "recent-item__sub", text: [job.video.channel, job.options.resolution ? `${job.options.resolution}p max` : ""].filter(Boolean).join(", ") })),
      h("span", { class: "badge", "data-status": job.status, text: job.active && job.progress ? `${Math.round(job.progress)} %` : STATUS_LABELS[job.status] }))));
  });
  if (resume && !state.job) {
    const running = jobs.find((j) => j.active);
    if (running) openJob(running);
  }
}

// ---------------------------------------------------------------- démarrage
initTheme();
el.urlForm.addEventListener("submit", analyze);
el.url.addEventListener("input", () => showUrlError(""));
el.options.addEventListener("submit", openConfirm);
el.resetBtn.addEventListener("click", resetAll);
el.newBtn.addEventListener("click", resetAll);
el.cancelBtn.addEventListener("click", () => job_action(api.cancelDownload));
el.retryBtn.addEventListener("click", () => job_action(api.retryDownload));
el.dialog.addEventListener("close", () => { if (el.dialog.returnValue === "ok") startDownload(); el.dialog.returnValue = ""; });
loadSystem().then(() => loadRecent(true));
