// Formulaire d'options d'une vidéo : format, résolution, langue audio, sous-titres et nom du fichier.
// Partagé par la page Télécharger (main.js) et par la fenêtre d'ajout / de modification de la liste
// d'attente (waitlist.js) : même affichage, mêmes règles, un seul code. Les champs viennent du gabarit
// `_options_fields.html`, inclus une fois par page.
//
//   const form = createOptionsForm(document.querySelector("#options-form"), { summary: node });
//   form.load(analysis);            // choix par défaut de l'analyse
//   form.load(analysis, values);    // ou préremplissage avec des choix existants (modification)
//   form.values();                  // { profile, resolution, audio_language, subtitles, filename } : le corps
//                                   // attendu par /api/downloads/ et /api/waitlist/
import { clear, fillError, h, listNotes } from "./dom.js";
import { fit, measure, unitLabel } from "./filename.js";
import { formatBytes, languageName } from "./format.js";
import { initialChoice, pickResolution } from "./options-logic.js";

const PROFILE_NOTES = {
  mp4: "Lisible presque partout",
  webm: "Lecteurs récents",
  mkv: "Meilleure compression, lecteurs récents",
  auto: "Le meilleur format que yt-dlp trouve",
};
const SUB_MODES = [
  { key: "none", label: "Aucun" }, { key: "manual", label: "Manuels" },
  { key: "auto", label: "Automatiques" }, { key: "both", label: "Manuels et automatiques" },
];
// Erreurs qui concernent le nom du fichier : affichées sous le champ, qui reprend le focus.
export const NAME_ERRORS = new Set(["invalid_filename", "file_exists", "filename_too_long", "filename_invalid"]);

/** @param {HTMLElement} root @param {{ summary?: HTMLElement | null }} [options] */
export function createOptionsForm(root, { summary = null } = {}) {
  const q = (selector) => root.querySelector(selector);
  const el = {
    profiles: q("#profile-choices"), resolutions: q("#resolution-choices"), resolutionHint: q("#resolution-hint"),
    audioBlock: q("#audio-block"), audio: q("#audio-language"), audioHint: q("#audio-hint"),
    subsMode: q("#subs-mode"), subsPanels: q("#subs-panels"),
    name: q("#file-name"), nameExt: q("#name-ext"), nameCount: q("#name-count"), nameNotes: q("#name-notes"),
    nameError: q("#name-error"), nameReset: q("#name-reset"), formError: q("#form-error"),
  };
  /** @type {{ analysis: Analysis | null, profile: string | null, resolution: string | null, audio: string, subsMode: string,
   *   manual: Set<string>, auto: Set<string>, nameInfo: any, nameLimit: number | null, nameUnit: string }} */
  const state = {
    analysis: null, profile: null, resolution: null, audio: "", subsMode: "none",
    manual: new Set(), auto: new Set(), nameInfo: null, nameLimit: null, nameUnit: "bytes",
  };
  const show = (node, visible = true) => { node.hidden = !visible; };
  const loaded = () => {
    if (!state.analysis) throw new Error("Formulaire d'options non chargé.");
    return state.analysis;
  };
  // La sélection vient toujours des choix de l'analyse : son absence est une erreur de programmation.
  /** @template T @param {T | undefined} value @returns {T} */
  const selected = (value) => {
    if (value === undefined) throw new Error("Aucune option sélectionnée.");
    return value;
  };
  const profileOf = () => selected(loaded().profiles.find((p) => p.key === state.profile));
  const resolutionOf = () => selected(profileOf().resolutions.find((r) => r.value === state.resolution));
  const platformLabel = () => state.analysis?.platform?.label || "la plateforme";

  // ------------------------------------------------------------ chargement
  /** @param {Analysis} analysis @param {SavedChoice | null} [values] */
  function load(analysis, values = null) {
    state.analysis = analysis;
    const choice = initialChoice(analysis, values);
    Object.assign(state, { profile: choice.profile, resolution: choice.resolution, audio: choice.audio, subsMode: choice.subsMode });
    state.manual = new Set(choice.manual);
    state.auto = new Set(choice.auto);
    buildProfiles(); buildResolutions(); buildAudio(); buildSubs(); updateSummary();
    initName(analysis.filename, values?.filename ?? null);
  }

  // ------------------------------------------------------------ options
  function buildProfiles() {
    clear(el.profiles);
    loaded().profiles.forEach((p) => {
      const input = h("input", { type: "radio", name: "profile", value: p.key, checked: p.key === state.profile,
        onchange: () => { state.profile = p.key; buildResolutions(); updateSummary(); updateNameExt(); } });
      el.profiles.append(h("label", { class: "choice" }, input,
        h("span", { class: "choice__title", text: p.label }),
        h("span", { class: "choice__note", text: `${PROFILE_NOTES[p.key] || ""}${PROFILE_NOTES[p.key] ? ". " : ""}Jusqu'à ${p.resolutions[p.resolutions.length - 1].label}` })));
    });
  }

  function buildResolutions() {
    const prof = profileOf();
    state.resolution = pickResolution(prof, state.resolution);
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
    const langs = loaded().audio_languages;
    clear(el.audio);
    show(el.audio, langs.length > 1);
    if (langs.length > 1) {
      el.audio.append(h("option", { value: "", text: `Automatique (piste par défaut de ${platformLabel()})` }));
      langs.forEach((code) => el.audio.append(h("option", { value: code, text: `${languageName(code)} (${code})` })));
      el.audio.value = state.audio;
      el.audio.onchange = () => { state.audio = el.audio.value; updateSummary(); };
      el.audioHint.textContent = state.audio ? "Le français est choisi en priorité quand il existe." : "Aucune piste française : la piste par défaut sera utilisée.";
    } else if (langs.length === 1) {
      el.audioHint.textContent = `Une seule piste audio : ${languageName(langs[0])}.`;
    } else {
      el.audioHint.textContent = `${platformLabel()} n'indique pas la langue de l'audio : la meilleure piste est utilisée automatiquement.`;
    }
  }

  function buildSubs() {
    const { manual, automatic } = loaded().subtitles;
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
      oninput: () => { const query = search.value.trim().toLowerCase(); rows.forEach((r) => { r.row.hidden = query && !r.row.dataset.q.includes(query); }); } });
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
    const { manual, automatic } = loaded().subtitles;
    if (["manual", "both"].includes(state.subsMode)) el.subsPanels.append(subPanel("Manuels", manual, state.manual));
    if (["auto", "both"].includes(state.subsMode)) el.subsPanels.append(subPanel("Automatiques", automatic, state.auto));
  }

  function selectedSubs() {
    return {
      manual: ["manual", "both"].includes(state.subsMode) ? [...state.manual] : [],
      automatic: ["auto", "both"].includes(state.subsMode) ? [...state.auto] : [],
    };
  }

  // Les choix, au format que le serveur attend (POST /api/downloads/ et /api/waitlist/).
  function values() {
    return {
      profile: state.profile, resolution: state.resolution,
      audio_language: state.audio || null, subtitles: selectedSubs(), filename: el.name.value,
    };
  }

  // Les choix en toutes lettres : récapitulatif de confirmation, résumé sous le formulaire.
  function describe() {
    const prof = profileOf(), res = resolutionOf(), subs = selectedSubs();
    const nSubs = subs.manual.length + subs.automatic.length;
    const languages = loaded().audio_languages;
    return {
      name: `${el.name.value}${profileExtension() === ".ext" ? " (extension automatique)" : profileExtension()}`,
      format: prof.label,
      resolution: `${res.label} maximum`,
      audio: languages.length > 1 ? (state.audio ? languageName(state.audio) : "Automatique") : (languages[0] ? languageName(languages[0]) : "Automatique"),
      subtitles: nSubs ? [...subs.manual.map((c) => `${languageName(c)} (manuel)`), ...subs.automatic.map((c) => `${languageName(c)} (auto)`)].join(", ") : "Aucun",
      nSubs, size: res.size,
    };
  }

  function updateSummary() {
    if (!summary) return;
    const d = describe();
    clear(summary);
    summary.append(h("strong", { text: d.format }), `, ${d.resolution}, audio ${d.audio.toLowerCase()}, `,
      d.nSubs ? `${d.nSubs} sous-titre(s)` : "sans sous-titres", d.size ? `, environ ${formatBytes(d.size)}` : "");
  }

  // ------------------------------------------------------------ nom du fichier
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
    el.nameCount.dataset.near = String(!!limit && used >= limit * 0.9);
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

  // `current` : le nom déjà choisi (modification) ; sinon le nom proposé par le serveur.
  /** @param {any} info @param {string | null} [current] */
  function initName(info, current = null) {
    state.nameInfo = info;
    state.nameLimit = info?.limit ?? null;
    state.nameUnit = info?.unit ?? "bytes";
    el.name.value = current ?? info?.suggested ?? "";
    clearNameFeedback(); hideError(); updateNameCount(); updateNameExt();
  }

  // Limite la longueur au fil de la frappe (comme un maxlength, mais en octets) et le dit.
  function onNameInput() {
    hideError(); clear(el.nameError); show(el.nameError, false); el.name.setAttribute("aria-invalid", "false");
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

  // Le serveur a vérifié le nom (nettoyé, raccourci) : on affiche celui qu'il retient, avec ses remarques.
  function acceptName(name, notes = []) {
    el.name.value = name;
    clearNameFeedback(); updateNameCount();
    listNotes(el.nameNotes, notes);
  }

  function resetName() {
    initName(state.nameInfo);
    el.name.focus();
  }

  // ------------------------------------------------------------ erreur générale du formulaire
  function showError(error) {
    fillError(el.formError, error);
    show(el.formError, true);
    el.formError.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  function hideError() { clear(el.formError); show(el.formError, false); }

  el.name.addEventListener("input", onNameInput);
  el.nameReset.addEventListener("click", resetName);

  return {
    load, values, describe, acceptName, showNameError, showError, hideError,
    get analysis() { return state.analysis; },
    focusName: () => el.name.focus(),
  };
}
