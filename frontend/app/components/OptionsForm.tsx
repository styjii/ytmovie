import { Download, ListPlus, type LucideIcon } from "lucide-react";
import { useState } from "react";
import { useAction } from "../hooks/useAction";
import { Alert } from "./Alert";
import { SubtitlePicker } from "./SubtitlePicker";

// Un choix que la vidéo ne propose plus serait coché sans être visible.
const offered = (list: { code: string }[], codes: string[]) => codes.filter((c) => list.some((s) => s.code === c));

// Réglages enregistrés que la vidéo ne propose plus : ils seraient remplacés sans que cela se voie.
function unavailable(analysis: any, values: any): string[] {
  if (!values) return [];
  const profile = analysis.profiles.find((p: any) => p.key === values.profile);
  const manual: string[] = values.subtitles?.manual ?? values.manual_subtitles ?? [];
  const auto: string[] = values.subtitles?.automatic ?? values.auto_subtitles ?? [];
  return [
    !profile && "format",
    profile && !profile.resolutions.some((r: any) => r.value === values.resolution) && "qualité",
    values.audio_language && !analysis.audio_languages.includes(values.audio_language) && "langue audio",
    (offered(analysis.subtitles.manual, manual).length < manual.length ||
      offered(analysis.subtitles.automatic, auto).length < auto.length) && "sous-titres",
  ].filter(Boolean) as string[];
}

export function OptionsForm({ analysis, values, label, icon: Icon = Download, onSubmit, secondary }: {
  analysis: any; values?: any; label: string; icon?: LucideIcon; onSubmit: (choice: object) => Promise<unknown>;
  secondary?: { label: string; onClick: (choice: object) => Promise<unknown> };
}) {
  const [profile, setProfile] = useState<string>(values?.profile ?? analysis.default_profile);
  const current = analysis.profiles.find((p: any) => p.key === profile) ?? analysis.profiles[0];
  const [resolution, setResolution] = useState<string>(values?.resolution ?? "");
  // « Par défaut » enregistré (null) reste « Par défaut » ; la langue proposée ne sert qu'à un premier choix.
  const [audio, setAudio] = useState<string>(
    analysis.audio_languages.includes(values?.audio_language) ? values.audio_language
      : values && !values.audio_language ? "" : analysis.default_audio_language ?? "");
  const lost = unavailable(analysis, values);
  const [manual, setManual] = useState<string[]>(offered(analysis.subtitles.manual, values?.subtitles?.manual ?? values?.manual_subtitles ?? analysis.subtitles.default_manual));
  const [auto, setAuto] = useState<string[]>(offered(analysis.subtitles.automatic, values?.subtitles?.automatic ?? values?.auto_subtitles ?? []));
  const [filename, setFilename] = useState<string>(values?.filename ?? analysis.filename?.suggested ?? "");
  const { busy, error, run } = useAction();
  const chosen = current.resolutions.some((r: any) => r.value === resolution) ? resolution : current.resolutions[0].value;

  const choice = () => ({ profile: current.key, resolution: chosen, audio_language: audio || null,
    subtitles: { manual, automatic: auto }, filename: filename || null });

  return (
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={(e) => {
      e.preventDefault();
      run(() => onSubmit(choice()));
    }}>
      <label className="fieldset">Format
        <select className="select w-full" value={current.key} onChange={(e) => setProfile(e.target.value)}>
          {analysis.profiles.map((p: any) => <option key={p.key} value={p.key}>{p.label}</option>)}
        </select>
      </label>
      <label className="fieldset">Qualité
        <select className="select w-full" value={chosen} onChange={(e) => setResolution(e.target.value)}>
          {current.resolutions.map((r: any) => <option key={r.value} value={r.value}>{r.label}</option>)}
        </select>
      </label>
      {analysis.audio_languages.length > 1 && (
        <label className="fieldset">Langue audio
          <select className="select w-full" value={audio} onChange={(e) => setAudio(e.target.value)}>
            <option value="">Par défaut</option>
            {analysis.audio_languages.map((l: any) => <option key={l}>{l}</option>)}
          </select>
        </label>
      )}
      <label className="fieldset">Nom du fichier
        <input className="input w-full" value={filename} onChange={(e) => setFilename(e.target.value)} />
      </label>
      <div className="sm:col-span-2 grid gap-2">
        <SubtitlePicker title="Sous-titres" list={analysis.subtitles.manual} selected={manual} onChange={setManual} />
        <SubtitlePicker title="Sous-titres automatiques" list={analysis.subtitles.automatic} selected={auto} onChange={setAuto} />
        {lost.length > 0 && <Alert kind="alert-warning" text={`Plus disponible pour cette vidéo, à vérifier : ${lost.join(", ")}.`} />}
        <Alert text={error} />
        <button className="btn btn-primary" disabled={busy}>{busy && <span className="loading loading-spinner" />}<Icon size={18} aria-hidden />{label}</button>
        {secondary && <button type="button" className="btn" disabled={busy} onClick={() => run(() => secondary.onClick(choice()))}>
          <ListPlus size={18} aria-hidden />{secondary.label}</button>}
      </div>
    </form>
  );
}
