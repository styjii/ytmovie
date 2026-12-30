import { Search } from "lucide-react";
import { useState } from "react";
import { Alert } from "../components/Alert";
import { jobFrame, JobCard } from "../components/JobCard";
import { AnalysisSkeleton, JobSkeleton, WaitlistSkeleton } from "../components/Skeletons";
import { OptionsForm } from "../components/OptionsForm";
import { UrlForm } from "../components/UrlForm";
import { useAction } from "../hooks/useAction";
import { usePoll } from "../hooks/usePoll";
import * as downloadsService from "../services/downloads";
import * as waitlistService from "../services/waitlist";
import type { IdentifiedAnalysis, JobList } from "../types/api";

export default function Home() {
  const [url, setUrl] = useState("");
  const [analysis, setAnalysis] = useState<IdentifiedAnalysis>();
  const [notice, setNotice] = useState("");
  const [adding, setAdding] = useState(false);
  const { busy, error, run } = useAction();
  const jobs = usePoll<JobList>("downloads/", (d) => d.jobs.some((j) => j.active));

  return (
    <>
      <div>
        <h1 className="text-4xl">Télécharger une vidéo</h1>
        <p className="text-muted">Collez un lien, choisissez la qualité, suivez chaque étape.</p>
      </div>
      <UrlForm
        url={url}
        onChange={setUrl}
        busy={busy || adding}
        placeholder="Lien YouTube ou Facebook"
        label="Analyser"
        onSubmit={() => {
          setAnalysis(undefined);
          setNotice("");
          run(async () => setAnalysis(await downloadsService.analyze(url)));
        }}
      >
        {busy ? (
          <span className="loading loading-spinner" />
        ) : (
          <>
            <Search size={18} aria-hidden />
            Analyser
          </>
        )}
      </UrlForm>

      <Alert text={error} />
      <Alert text={notice} kind="alert-success" />
      {busy && <AnalysisSkeleton />}

      {analysis && (
        <section
          key={analysis.analysis_id}
          className="grid gap-5 md:grid-cols-[2fr_3fr] items-start rounded-box border border-base-300 bg-base-100 p-4 sm:p-5 appear"
        >
          {analysis.video.thumbnail && (
            <img
              className="rounded-field w-full aspect-video object-contain bg-base-200"
              src={analysis.video.thumbnail}
              alt=""
              referrerPolicy="no-referrer"
            />
          )}

          <div className="grid gap-3 min-w-0 md:col-start-2">
            <h2 className="text-2xl leading-tight break-words">{analysis.video.title}</h2>

            <OptionsForm
              analysis={analysis}
              label="Télécharger"
              onSubmit={async (choice) => {
                await downloadsService.start({ analysis_id: analysis.analysis_id, ...choice });
                setAnalysis(undefined);
                setUrl("");
                jobs.load();
              }}
              secondary={{
                label: "Ajouter à la liste d’attente",
                onClick: async (choice) => {
                  setAdding(true);
                  try {
                    await waitlistService.add({ analysis_id: analysis.analysis_id, ...choice });
                    setAnalysis(undefined);
                    setUrl("");
                    setNotice("Ajouté à la liste d’attente.");
                  } finally {
                    setAdding(false);
                  }
                },
              }}
            />
          </div>
        </section>
      )}

      {adding && <WaitlistSkeleton />}
      <h2 className="text-2xl mt-4">Téléchargements récents</h2>
      <Alert text={jobs.error} />
      {!jobs.data && !jobs.error && <JobSkeleton />}
      {jobs.data?.jobs.length === 0 && <p>Aucun téléchargement. Collez un lien ci-dessus.</p>}
      {!!jobs.data?.jobs.length && (
        <ul className="grid gap-3">
          {jobs.data.jobs.map((j) => (
            <li key={j.id} className={`${jobFrame(j.status)} p-4 sm:p-5`}>
              <JobCard job={j} reload={jobs.load} />
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
