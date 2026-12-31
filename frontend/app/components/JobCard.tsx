import { Pencil, Play, RotateCcw, Save, Trash2, X } from "lucide-react";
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
  cancelled: "badge-ghost",
};

const STRIPE: Record<JobStatus, string> = {
  pending: "border-l-base-300",
  running: "border-l-primary",
  done: "border-l-success",
  failed: "border-l-error",
  cancelled: "border-l-muted",
};

/** Card around a download, with a stripe telling its state at a glance. */
export const jobFrame = (status?: JobStatus) =>
  `min-w-0 rounded-box border border-l-4 border-base-300 bg-base-100 ${STRIPE[status ?? "pending"]}`;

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
          <dt className="text-muted">{label}</dt>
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
  const [confirming, setConfirming] = useState(false); // deletion is permanent: asked twice

  const retryable = job.status === "failed" || job.status === "cancelled";
  const step = job.steps.find((s) => s.status === "active");
  // Download total while fetching the streams, else the measure of the running step (unknown: none).
  const percent =
    DOWNLOADING.includes(job.phase) && job.total_bytes ? job.progress : (step?.progress ?? null);
  const size = job.files.reduce((sum, f) => sum + f.size, 0);
  const meta = [
    job.platform.label,
    job.options.profile?.toUpperCase(),
    job.options.resolution && `${job.options.resolution}p`,
    job.options.audio_language,
    job.status === "done" && mo(size),
  ].filter(Boolean);

  useEffect(() => setName(job.filename.stem ?? ""), [job.filename.stem]);
  useEffect(() => setConfirming(false), [job.status]);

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
  const remove = () =>
    run(async () => {
      await downloads.remove(job.id);
      await reload();
    });
  const save = (file: JobFile) =>
    run(async () => {
      await downloads.checkFile(job.id, file.index);
      location.assign(file.url);
    });

  return (
    <div className="grid gap-3 min-w-0">
      <div className="flex flex-wrap gap-x-4 gap-y-3">
        <div
          className={`grid aspect-video shrink-0 place-items-center overflow-hidden rounded-field bg-base-200 ${
            job.active ? "w-full sm:w-40" : "w-24 sm:w-40"
          } self-start`}
        >
          {job.video.thumbnail ? (
            <img
              className="size-full object-cover"
              src={job.video.thumbnail}
              alt=""
              referrerPolicy="no-referrer"
              loading="lazy"
            />
          ) : (
            <Play size={22} className="opacity-50" aria-hidden />
          )}
        </div>

        <div className="flex min-w-0 flex-1 basis-40 flex-col gap-1">
          <div className="flex items-start justify-between gap-2">
            <p className="text-base sm:text-lg font-semibold leading-tight break-words min-w-0">
              {job.video.title}
            </p>
            <span role="status" className={`badge badge-soft shrink-0 ${BADGE[job.status] ?? "badge-ghost"}`}>
              <span className="size-2 rounded-full bg-current" aria-hidden />
              {(job.active && PHASES[job.phase]) || STATUS[job.status] || job.status}
            </span>
          </div>
          <p className="text-sm text-muted">{meta.join(" · ")}</p>

          {job.active && (
            <div className="mt-auto grid gap-1">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm tabular-nums">
                {percent !== null && (
                  <span className="font-display text-3xl leading-none">{Math.floor(percent)} %</span>
                )}
                {DOWNLOADING.includes(job.phase) && job.downloaded_bytes > 0 && (
                  <span className="flex flex-wrap gap-x-3 text-muted">
                    <span>
                      {mo(job.downloaded_bytes)}
                      {!!job.total_bytes && ` / ${job.total_estimated ? "~" : ""}${mo(job.total_bytes)}`}
                    </span>
                    {!!job.speed && <span>{mo(job.speed)}/s</span>}
                    {!!job.eta && <span>reste {duration(job.eta)}</span>}
                  </span>
                )}
                <button className="btn btn-sm ml-auto" disabled={busy} onClick={() => act("cancel")}>
                  <X size={16} aria-hidden />
                  Annuler
                </button>
              </div>
              {/* Without a value, the bar is indeterminate: no percentage is invented. */}
              <progress
                className="progress progress-primary w-full"
                value={percent ?? undefined}
                max={100}
                aria-label={`Progression de ${job.video.title}`}
              />
            </div>
          )}

          {job.status === "done" && (
            <div className="mt-auto flex flex-wrap justify-end gap-2">
              {job.files.map((f) => (
                <button
                  key={f.index}
                  className="btn btn-sm h-auto py-1 break-all"
                  onClick={() => save(f)}
                  title={f.name}
                >
                  <Save size={16} className="shrink-0" aria-hidden />
                  Enregistrer{job.files.length > 1 && ` ${f.name}`}
                  <span className="sr-only">
                    {job.files.length > 1 ? "" : f.name} {mo(f.size)}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {(job.active || retryable) && <DownloadSteps steps={job.steps} />}

      {job.status === "done" && job.steps.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer w-fit font-medium text-muted hover:text-base-content">
            Détail des étapes
          </summary>
          <div className="pt-3">
            <DownloadSteps steps={job.steps} />
          </div>
        </details>
      )}

      <Alert text={job.error && [job.error.message, job.error.detail].filter(Boolean).join(" ")} />

      {job.warnings.map((warning, i) => (
        <Alert key={i} kind="alert-warning" text={warning} />
      ))}

      {retryable && (
        <div className="flex flex-wrap gap-2">
          <button className="btn btn-sm" disabled={busy} aria-expanded={!!edit} onClick={toggleEdit}>
            <Pencil size={16} aria-hidden />
            {edit ? "Fermer" : "Modifier"}
          </button>
          <button
            className="btn btn-sm btn-error btn-outline"
            disabled={busy}
            aria-expanded={confirming}
            onClick={() => setConfirming(!confirming)}
          >
            <Trash2 size={16} aria-hidden />
            Supprimer
          </button>
        </div>
      )}

      {retryable && confirming && (
        <div role="group" aria-label="Confirmer la suppression" className="grid gap-2 text-sm appear">
          <p className="break-words">
            Supprimer ce téléchargement de l’historique et effacer définitivement les fichiers qu’il a laissés
            sur le serveur ?
          </p>
          <div className="flex flex-wrap gap-2">
            <button className="btn btn-sm btn-error" disabled={busy} onClick={remove}>
              Supprimer définitivement
            </button>
            <button className="btn btn-sm" disabled={busy} onClick={() => setConfirming(false)}>
              Conserver
            </button>
          </div>
        </div>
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
