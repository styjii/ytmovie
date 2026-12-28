import { Download, ListPlus, type LucideIcon } from "lucide-react";
import { useState } from "react";
import { useAction } from "../hooks/useAction";
import { Alert } from "./Alert";
import { SubtitlePicker } from "./SubtitlePicker";

import type { Analysis, DownloadChoice } from "../types/api";

type ChoiceHandler = (choice: DownloadChoice) => Promise<unknown>;

// A choice the video no longer offers would be checked without being visible.
const offered = (list: { code: string }[], codes: string[]) =>
  codes.filter((c) => list.some((s) => s.code === c));

// Saved settings the video no longer offers: they would be replaced without the user noticing.
function unavailable(analysis: Analysis, values?: DownloadChoice): string[] {
  if (!values) return [];
  const profile = analysis.profiles.find((p) => p.key === values.profile);
  const { manual, automatic: auto } = values.subtitles;

  return [
    !profile && "format",
    profile && !profile.resolutions.some((r) => r.value === values.resolution) && "qualité",
    values.audio_language && !analysis.audio_languages.includes(values.audio_language) && "langue audio",
    (offered(analysis.subtitles.manual, manual).length < manual.length ||
      offered(analysis.subtitles.automatic, auto).length < auto.length) &&
      "sous-titres",
  ].filter((label): label is string => typeof label === "string");
}

interface OptionsFormProps {
  analysis: Analysis;
  values?: DownloadChoice;
  label: string;
  icon?: LucideIcon;
  onSubmit: ChoiceHandler;
  secondary?: { label: string; onClick: ChoiceHandler };
}

export function OptionsForm({
  analysis,
  values,
  label,
  icon: Icon = Download,
  onSubmit,
  secondary,
}: OptionsFormProps) {
  const [profile, setProfile] = useState<string>(values?.profile ?? analysis.default_profile);
  const current = analysis.profiles.find((p) => p.key === profile) ?? analysis.profiles[0];
  const [resolution, setResolution] = useState<string>(values?.resolution ?? "");
  // A saved "Par défaut" (null) stays "Par défaut"; the suggested language only serves a first choice.
  const saved = values?.audio_language;
  const [audio, setAudio] = useState<string>(
    saved && analysis.audio_languages.includes(saved)
      ? saved
      : values && !saved
        ? ""
        : (analysis.default_audio_language ?? ""),
  );
  const lost = unavailable(analysis, values);
  const [manual, setManual] = useState<string[]>(
    offered(analysis.subtitles.manual, values?.subtitles.manual ?? analysis.subtitles.default_manual),
  );
  const [auto, setAuto] = useState<string[]>(
    offered(analysis.subtitles.automatic, values?.subtitles.automatic ?? []),
  );
  const [filename, setFilename] = useState<string>(values?.filename ?? analysis.filename.suggested);
  const { busy, error, run } = useAction();

  const chosen = current.resolutions.some((r) => r.value === resolution)
    ? resolution
    : current.resolutions[0].value;
  const choice = (): DownloadChoice => ({
    profile: current.key,
    resolution: chosen,
    audio_language: audio || null,
    subtitles: { manual, automatic: auto },
    filename: filename || null,
  });

  return (
    <form
      className="grid gap-3 sm:grid-cols-2"
      onSubmit={(e) => {
        e.preventDefault();
        run(() => onSubmit(choice()));
      }}
    >
      <label className="fieldset">
        Format
        <select className="select w-full" value={current.key} onChange={(e) => setProfile(e.target.value)}>
          {analysis.profiles.map((p) => (
            <option key={p.key} value={p.key}>
              {p.label}
            </option>
          ))}
        </select>
      </label>

      <label className="fieldset">
        Qualité
        <select className="select w-full" value={chosen} onChange={(e) => setResolution(e.target.value)}>
          {current.resolutions.map((r) => (
            <option key={r.value} value={r.value}>
              {r.label}
            </option>
          ))}
        </select>
      </label>

      {analysis.audio_languages.length > 1 && (
        <label className="fieldset">
          Langue audio
          <select className="select w-full" value={audio} onChange={(e) => setAudio(e.target.value)}>
            <option value="">Par défaut</option>
            {analysis.audio_languages.map((l) => (
              <option key={l}>{l}</option>
            ))}
          </select>
        </label>
      )}

      <label className="fieldset">
        Nom du fichier
        <input className="input w-full" value={filename} onChange={(e) => setFilename(e.target.value)} />
      </label>

      <div className="sm:col-span-2 grid gap-2">
        <SubtitlePicker
          title="Sous-titres"
          list={analysis.subtitles.manual}
          selected={manual}
          onChange={setManual}
        />

        <SubtitlePicker
          title="Sous-titres automatiques"
          list={analysis.subtitles.automatic}
          selected={auto}
          onChange={setAuto}
        />

        {lost.length > 0 && (
          <Alert
            kind="alert-warning"
            text={`Plus disponible pour cette vidéo, à vérifier : ${lost.join(", ")}.`}
          />
        )}

        <Alert text={error} />

        <button className="btn btn-primary" disabled={busy}>
          {busy && <span className="loading loading-spinner" />}
          <Icon size={18} aria-hidden />
          {label}
        </button>

        {secondary && (
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={() => run(() => secondary.onClick(choice()))}
          >
            <ListPlus size={18} aria-hidden />
            {secondary.label}
          </button>
        )}
      </div>
    </form>
  );
}
