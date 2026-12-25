import { Download, ListPlus, RotateCcw, Save, X } from "lucide-react";
import { useState } from "react";
import { api, useAction } from "./api";

export const Alert = ({ text, kind = "alert-error" }: { text?: string; kind?: string }) =>
  text ? <div role="alert" className={`alert ${kind} text-sm`}>{text}</div> : null;

const STATUS: Record<string, string> = { pending: "En attente", running: "En cours", done: "Terminé", failed: "Échec", cancelled: "Annulé" };
const PHASES: Record<string, string> = { starting: "Démarrage", video: "Vidéo", audio: "Audio", subtitles: "Sous-titres", media: "Téléchargement", processing: "Traitement", cancelling: "Annulation" };
const mo = (n?: number) => (n ? `${(n / 1048576).toFixed(1)} Mo` : "");

const BADGE: Record<string, string> = { running: "badge-info", done: "badge-success", failed: "badge-error", cancelled: "badge-warning" };
const duration = (s: number) => (s < 60 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`);

export function OptionsForm({ analysis, values, label, onSubmit, secondary }: {
  analysis: any; values?: any; label: string; onSubmit: (choice: object) => Promise<unknown>;
  secondary?: { label: string; onClick: (choice: object) => Promise<unknown> };
}) {
  const [profile, setProfile] = useState<string>(values?.profile ?? analysis.default_profile);
  const current = analysis.profiles.find((p: any) => p.key === profile) ?? analysis.profiles[0];
  const [resolution, setResolution] = useState<string>(values?.resolution ?? "");
  const [audio, setAudio] = useState<string>(values?.audio_language ?? analysis.default_audio_language ?? "");
  const [manual, setManual] = useState<string[]>(values?.subtitles?.manual ?? values?.manual_subtitles ?? analysis.subtitles.default_manual);
  const [auto, setAuto] = useState<string[]>(values?.subtitles?.automatic ?? values?.auto_subtitles ?? []);
  const [filename, setFilename] = useState<string>(values?.filename ?? analysis.filename?.suggested ?? "");
  const { busy, error, run } = useAction();
  const chosen = current.resolutions.some((r: any) => r.value === resolution) ? resolution : current.resolutions[0].value;

  const subtitles = (title: string, list: any[], selected: string[], set: (v: string[]) => void) =>
    list.length > 0 && (
      <details className="collapse collapse-arrow bg-base-200">
        <summary className="collapse-title text-sm">{title} ({selected.length})</summary>
        <div className="collapse-content max-h-48 overflow-auto grid sm:grid-cols-2 gap-1">
          {list.map((s) => (
            <label key={s.code} className="flex gap-2 text-sm">
              <input type="checkbox" className="checkbox checkbox-sm" checked={selected.includes(s.code)}
                onChange={(e) => set(e.target.checked ? [...selected, s.code] : selected.filter((c) => c !== s.code))} />
              {s.name ?? s.code}
            </label>
          ))}
        </div>
      </details>
    );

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
        {subtitles("Sous-titres", analysis.subtitles.manual, manual, setManual)}
        {subtitles("Sous-titres automatiques", analysis.subtitles.automatic, auto, setAuto)}
        <Alert text={error} />
        <button className="btn btn-primary" disabled={busy}>{busy && <span className="loading loading-spinner" />}<Download size={18} aria-hidden />{label}</button>
        {secondary && <button type="button" className="btn" disabled={busy} onClick={() => run(() => secondary.onClick(choice()))}>
          <ListPlus size={18} aria-hidden />{secondary.label}</button>}
      </div>
    </form>
  );
}

export function JobCard({ job, reload }: { job: any; reload: () => void }) {
  const [name, setName] = useState<string>(job.filename.stem ?? "");
  const { busy, error, run } = useAction();
  const act = (what: string, body?: object) => run(async () => { await api(`downloads/${job.id}/${what}/`, "POST", body); reload(); });
  const save = (file: any) => run(async () => {
    await api(`downloads/${job.id}/files/${file.index}/check/`);
    location.assign(file.url);
  });
  return (
    <div className="grid gap-2 min-w-0">
      <div className="flex justify-between gap-2">
        <p className="font-medium break-words min-w-0">{job.video.title}</p>
        <span role="status" className={`badge shrink-0 ${BADGE[job.status] ?? "badge-ghost"}`}>{(job.active && PHASES[job.phase]) || STATUS[job.status] || job.status}</span>
      </div>
      {job.active && <>
        <progress className="progress progress-primary" value={job.progress ?? 0} max={100} aria-label="Progression" />
        <p className="text-sm">{Math.round(job.progress ?? 0)} % {mo(job.speed) && `à ${mo(job.speed)}/s`} {job.eta ? `, reste ${duration(job.eta)}` : ""}</p>
        <button className="btn btn-sm w-fit" disabled={busy} onClick={() => act("cancel")}><X size={16} aria-hidden />Annuler</button>
      </>}
      {job.status === "done" && job.files.map((f: any) => (
        <button key={f.index} className="btn btn-sm btn-success h-auto py-1 break-all" onClick={() => save(f)}><Save size={16} className="shrink-0" aria-hidden />Enregistrer {f.name} {mo(f.size)}</button>
      ))}
      <Alert text={job.error && [job.error.message, job.error.detail].filter(Boolean).join(" ")} />
      {job.warnings.map((w: any, i: number) => <Alert key={i} kind="alert-warning" text={w.message ?? String(w)} />)}
      {(job.status === "failed" || job.status === "cancelled") && (
        <div className="join">
          <input aria-label="Nom du fichier" className="input input-sm join-item w-full" value={name} onChange={(e) => setName(e.target.value)} />
          <button className="btn btn-sm join-item" disabled={busy} onClick={() => act("retry", { filename: name || null })}><RotateCcw size={16} aria-hidden />Relancer</button>
        </div>
      )}
      <Alert text={error} />
    </div>
  );
}
