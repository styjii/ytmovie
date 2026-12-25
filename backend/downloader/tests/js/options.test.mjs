import test from "node:test";
import assert from "node:assert/strict";
import { initialChoice, pickResolution } from "../../static/downloader/js/options-logic.js";

const res = (...values) => values.map((value) => ({ value: String(value) }));
const analysis = {
  default_profile: "mp4",
  default_audio_language: "fr-FR",
  audio_languages: ["fr-FR", "en-US"],
  profiles: [
    { key: "mp4", default_resolution: "480", resolutions: res(144, 480, 720, 1080) },
    { key: "webm", default_resolution: "480", resolutions: res(480, 720, 1080, 2160) },
  ],
  subtitles: { default_manual: ["fr"], manual: [{ code: "fr" }, { code: "en" }], automatic: [{ code: "de" }, { code: "fr" }] },
};

test("sans choix existants : ce que la page Télécharger présélectionne", () => {
  assert.deepEqual(initialChoice(analysis), {
    profile: "mp4", resolution: null, audio: "fr-FR", manual: ["fr"], auto: [], subsMode: "manual",
  });
  const none = { ...analysis, default_audio_language: null, subtitles: { ...analysis.subtitles, default_manual: [] } };
  const choice = initialChoice(none);
  assert.deepEqual([choice.audio, choice.subsMode, choice.manual], ["", "none", []]);
});

test("avec des choix existants : préremplissage fidèle", () => {
  const choice = initialChoice(analysis, {
    profile: "webm", resolution: 720, audio_language: "en-US", subtitles: { manual: ["en", "fr"], automatic: ["de"] },
  });
  assert.deepEqual(choice, {
    profile: "webm", resolution: "720", audio: "en-US", manual: ["en", "fr"], auto: ["de"], subsMode: "both",
  });
});

test("le mode des sous-titres se déduit des choix", () => {
  const mode = (subtitles) => initialChoice(analysis, { profile: "mp4", subtitles }).subsMode;
  assert.equal(mode({ manual: ["fr"], automatic: [] }), "manual");
  assert.equal(mode({ manual: [], automatic: ["de"] }), "auto");
  assert.equal(mode({ manual: ["fr"], automatic: ["de"] }), "both");
  assert.equal(mode({}), "none");
});

test("on ne garde que ce que l'analyse propose encore", () => {
  const choice = initialChoice(analysis, {
    profile: "mkv", resolution: "1080", audio_language: "es-ES", subtitles: { manual: ["fr", "xx"], automatic: ["zz"] },
  });
  assert.equal(choice.profile, "mp4", "format disparu : format par défaut");
  assert.equal(choice.audio, "", "langue disparue : automatique");
  assert.deepEqual([choice.manual, choice.auto, choice.subsMode], [["fr"], [], "manual"]);
});

test("pickResolution : garde, sinon la plus haute qui ne dépasse pas, sinon le défaut", () => {
  const [mp4, webm] = analysis.profiles;
  assert.equal(pickResolution(mp4, "720"), "720");
  assert.equal(pickResolution(webm, "144"), "480", "rien en dessous : défaut du format");
  assert.equal(pickResolution(mp4, "900"), "720", "la plus haute sous le plafond");
  assert.equal(pickResolution(mp4, null), "480", "aucune résolution : défaut du format");
  assert.equal(pickResolution(webm, "1440"), "1080");
});
