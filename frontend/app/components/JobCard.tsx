import { Pencil, RotateCcw, Save, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useAction } from "../hooks/useAction";
import * as downloads from "../services/downloads";
import { duration, mo } from "../utils/format";
import { OptionsForm } from "./OptionsForm";
import { AnalysisSkeleton } from "./Skeletons";
import { Alert } from "./Alert";
import { DownloadSteps } from "./DownloadSteps";
import type { Job, JobEditData, JobFile, JobOptions, JobStatus } from "../types/api";

const STATUS: Record<JobStatus, string> = {
  pending: "En attente",
  running: "En cours",
  done: "Terminé",
  failed: "Échec",
  cancelled: "Annulé",
};
const PHASES: Record<string, string> = {
  starting: "Démarrage",
  video: "Vidéo",
  audio: "Audio",
  subtitles: "Sous-titres",
  media: "Téléchargement",
  merging: "Fusion",
  converting: "Conversion",
  extracting_audio: "Extraction audio",
  recoding: "Conversion",
  processing: "Traitement",
  cancelling: "Annulation",
};
const DOWNLOADING = ["video", "audio", "media"];
const BADGE: Partial<Record<JobStatus, string>> = {
  running: "badge-info",
  done: "badge-success",
  failed: "badge-error",
  cancelled: "badge-warning",
};

function Settings({ options }: { options: JobOptions }) {
  const rows = [
    ["Format", options.profile?.toUpperCase()],
    ["Qualité", options.resolution && `${options.resolution}p`],
    ["Langue audio", options.audio_language ?? "Par défaut"],
    ["Sous-titres", options.manual_subtitles?.join(", ") || "Aucun"],
    ["Sous-titres automatiques", options.auto_subtitles?.join(", ") || "Aucun"],
  ];

  return (
    <dl aria-label="Paramètres de la relance" className="grid grid-cols-[auto_1fr] gap-x-3 text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="opacity-70">{label}</dt>
          <dd className="break-words min-w-0">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

interface JobCardProps {
  job: Job;
  reload: () => Promise<void>;
}

export function JobCard({ job, reload }: JobCardProps) {
  const [name, setName] = useState<string>(job.filename.stem ?? "");
  const { busy, error, run } = useAction();
  const [edit, setEdit] = useState<JobEditData>();
  const [saved, setSaved] = useState(false);
  const [loading, setLoading] = useState(false); // distinct from `busy`: the skeleton only concerns "Modifier"

  const retryable = job.status === "failed" || job.status === "cancelled";

  useEffect(() => setName(job.filename.stem ?? ""), [job.filename.stem]);

  const toggleEdit = () => {
    setSaved(false);
    if (edit) setEdit(undefined);
    else
      run(async () => {
        setLoading(true);
        try {
          setEdit(await downloads.editData(job.id));
        } finally {
          setLoading(false);
        }
      });
  };

  const act = (...request: downloads.ActRequest) =>
    run(async () => {
      await downloads.act(job.id, ...request);
      reload();
    });
  const save = (file: JobFile) =>
    run(async () => {
      await downloads.checkFile(job.id, file.index);
      location.assign(file.url);
    });

  return (
    <div className="grid gap-2 min-w-0">
      <div className="flex justify-between gap-2">
        <p className="font-medium break-words min-w-0">{job.video.title}</p>
        <span role="status" className={`badge shrink-0 ${BADGE[job.status] ?? "badge-ghost"}`}>
          {(job.active && PHASES[job.phase]) || STATUS[job.status] || job.status}
        </span>
      </div>

      {job.active && (
        <>
          <DownloadSteps steps={job.steps} />

          {DOWNLOADING.includes(job.phase) && job.downloaded_bytes > 0 && (
            <p className="flex flex-wrap gap-x-3 text-sm tabular-nums">
              {!!job.total_bytes && (
                <span className="font-semibold">Total : {Math.floor(job.progress)} %</span>
              )}
              <span>
                {mo(job.downloaded_bytes)}
                {!!job.total_bytes && ` / ${job.total_estimated ? "~" : ""}${mo(job.total_bytes)}`}
              </span>
              {!!job.speed && <span>{mo(job.speed)}/s</span>}
              {!!job.eta && <span>reste {duration(job.eta)}</span>}
            </p>
          )}

          <button className="btn btn-sm w-fit" disabled={busy} onClick={() => act("cancel")}>
            <X size={16} aria-hidden />
            Annuler
          </button>
        </>
      )}

      {retryable && <DownloadSteps steps={job.steps} />}

      {job.status === "done" && job.steps.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer w-fit">Détail des étapes</summary>
          <div className="pt-2">
            <DownloadSteps steps={job.steps} />
          </div>
        </details>
      )}

      {job.status === "done" &&
        job.files.map((f) => (
          <button
            key={f.index}
            className="btn btn-sm btn-success h-auto py-1 break-all"
            onClick={() => save(f)}
          >
            <Save size={16} className="shrink-0" aria-hidden />
            Enregistrer {f.name} {mo(f.size)}
          </button>
        ))}

      <Alert text={job.error && [job.error.message, job.error.detail].filter(Boolean).join(" ")} />

      {job.warnings.map((warning, i) => (
        <Alert key={i} kind="alert-warning" text={warning} />
      ))}

      {retryable && (
        <button className="btn btn-sm w-fit" disabled={busy} aria-expanded={!!edit} onClick={toggleEdit}>
          <Pencil size={16} aria-hidden />
          {edit ? "Fermer" : "Modifier"}
        </button>
      )}

      {retryable && loading && <AnalysisSkeleton />}

      {retryable && edit && (
        <OptionsForm
          analysis={edit.analysis}
          values={edit.values}
          label="Enregistrer"
          icon={Save}
          onSubmit={async (choice) => {
            await downloads.update(job.id, { analysis_id: edit.analysis.analysis_id, ...choice });
            setEdit(undefined);
            setSaved(true);
            await reload();
          }}
        />
      )}

      {retryable && saved && (
        <Alert
          kind="alert-success"
          text="Modifications enregistrées. Vérifiez-les, puis cliquez sur « Valider et relancer »."
        />
      )}

      {retryable && !edit && !loading && <Settings options={job.options} />}

      {retryable && !edit && !loading && (
        <div className="join">
          <input
            aria-label="Nom du fichier"
            className="input input-sm join-item w-full"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />

          <button
            className="btn btn-sm join-item"
            disabled={busy}
            onClick={() => {
              setSaved(false);
              act("retry", { filename: name || null });
            }}
          >
            <RotateCcw size={16} aria-hidden />
            Valider et relancer
          </button>
        </div>
      )}

      <Alert text={error} />
    </div>
  );
}
