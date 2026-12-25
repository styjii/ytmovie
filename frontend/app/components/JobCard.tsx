import { Pencil, RotateCcw, Save, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useAction } from "../hooks/useAction";
import * as downloads from "../services/downloads";
import { duration, mo } from "../utils/format";
import { OptionsForm } from "./OptionsForm";
import { AnalysisSkeleton } from "./Skeletons";
import { Alert } from "./Alert";

const STATUS: Record<string, string> = { pending: "En attente", running: "En cours", done: "Terminé", failed: "Échec", cancelled: "Annulé" };
const PHASES: Record<string, string> = { starting: "Démarrage", video: "Vidéo", audio: "Audio", subtitles: "Sous-titres", media: "Téléchargement", processing: "Traitement", cancelling: "Annulation" };
const BADGE: Record<string, string> = { running: "badge-info", done: "badge-success", failed: "badge-error", cancelled: "badge-warning" };

export function JobCard({ job, reload }: { job: any; reload: () => void }) {
  const [name, setName] = useState<string>(job.filename.stem ?? "");
  const { busy, error, run } = useAction();
  const [edit, setEdit] = useState<any>();
  const [saved, setSaved] = useState(false);
  const retryable = job.status === "failed" || job.status === "cancelled";
  useEffect(() => setName(job.filename.stem ?? ""), [job.filename.stem]);
  const toggleEdit = () => {
    setSaved(false);
    if (edit) setEdit(undefined);
    else run(async () => setEdit(await downloads.editData(job.id)));
  };
  const act = (what: string, body?: object) => run(async () => { await downloads.act(job.id, what, body); reload(); });
  const save = (file: any) => run(async () => {
    await downloads.checkFile(job.id, file.index);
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
      {retryable && (
        <button className="btn btn-sm w-fit" disabled={busy} aria-expanded={!!edit} onClick={toggleEdit}>
          <Pencil size={16} aria-hidden />{edit ? "Fermer" : "Modifier"}
        </button>
      )}
      {retryable && busy && !edit && <AnalysisSkeleton />}
      {retryable && edit && (
        <OptionsForm analysis={edit.analysis} values={edit.values} label="Enregistrer" onSubmit={async (choice) => {
          await downloads.update(job.id, { analysis_id: edit.analysis.analysis_id, ...choice });
          setEdit(undefined); setSaved(true); reload();
        }} />
      )}
      {retryable && saved && <Alert kind="alert-success" text="Modifications enregistrées. Cliquez sur « Relancer »." />}
      {retryable && !edit && (
        <div className="join">
          <input aria-label="Nom du fichier" className="input input-sm join-item w-full" value={name} onChange={(e) => setName(e.target.value)} />
          <button className="btn btn-sm join-item" disabled={busy} onClick={() => { setSaved(false); act("retry", { filename: name || null }); }}><RotateCcw size={16} aria-hidden />Relancer</button>
        </div>
      )}
      <Alert text={error} />
    </div>
  );
}
