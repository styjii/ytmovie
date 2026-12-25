// Logique du formulaire d'options, sans DOM : quels choix afficher au départ, et quelle résolution garder
// quand le format change. Isolée d'options-form.js pour être testée avec Node (tests/js/options.test.mjs).

// Résolution à conserver pour un format : la résolution actuelle si ce format la propose, sinon la plus
// haute qui ne la dépasse pas, sinon la résolution par défaut du format.
export function pickResolution(profile, current) {
  if (profile.resolutions.some((r) => r.value === current)) return current;
  const previous = Number(current);
  const below = profile.resolutions.filter((r) => Number(r.value) <= previous);
  return previous && below.length ? below[below.length - 1].value : profile.default_resolution;
}

const codes = (entries) => new Set((entries || []).map((entry) => entry.code));

// Les choix de départ du formulaire. Sans `values` : ceux que la page Télécharger présélectionne. Avec
// `values` (modification d'une vidéo de la liste d'attente) : les choix existants, dont on ne garde que ce que
// l'analyse propose encore (l'analyse peut avoir changé depuis l'ajout).
/** @param {Pick<Analysis, "profiles" | "default_profile" | "audio_languages" | "default_audio_language" | "subtitles">} analysis @param {SavedChoice | null} [values] */
export function initialChoice(analysis, values = null) {
  const languages = analysis.audio_languages || [];
  if (!values) {
    const manual = [...(analysis.subtitles.default_manual || [])];
    return {
      profile: analysis.default_profile, resolution: null, audio: analysis.default_audio_language || "",
      manual, auto: [], subsMode: manual.length ? "manual" : "none",
    };
  }
  const manualOk = codes(analysis.subtitles.manual), autoOk = codes(analysis.subtitles.automatic);
  const manual = (values.subtitles?.manual || []).filter((code) => manualOk.has(code));
  const auto = (values.subtitles?.automatic || []).filter((code) => autoOk.has(code));
  return {
    profile: analysis.profiles.some((p) => p.key === values.profile) ? values.profile : analysis.default_profile,
    resolution: values.resolution == null ? null : String(values.resolution),
    audio: values.audio_language && languages.includes(values.audio_language) ? values.audio_language : "",
    manual, auto,
    subsMode: manual.length && auto.length ? "both" : manual.length ? "manual" : auto.length ? "auto" : "none",
  };
}
