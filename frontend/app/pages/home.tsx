import { Search } from "lucide-react";
import { useState } from "react";
import { Alert } from "../components/Alert";
import { JobCard } from "../components/JobCard";
import { OptionsForm } from "../components/OptionsForm";
import { UrlForm } from "../components/UrlForm";
import { useAction } from "../hooks/useAction";
import { usePoll } from "../hooks/usePoll";
import * as downloadsService from "../services/downloads";
import * as waitlistService from "../services/waitlist";

export default function Home() {
  const [url, setUrl] = useState("");
  const [analysis, setAnalysis] = useState<any>();
  const [notice, setNotice] = useState("");
  const { busy, error, run } = useAction();
  const jobs = usePoll<{ jobs: any[] }>("downloads/", (d) => d.jobs.some((j) => j.active));

  return (
    <>
      <UrlForm url={url} onChange={setUrl} busy={busy} placeholder="Lien YouTube ou Facebook" label="Analyser" onSubmit={() => {
        setAnalysis(undefined); setNotice("");
        run(async () => setAnalysis(await downloadsService.analyze(url)));
      }}>
        {busy ? <span className="loading loading-spinner" /> : <><Search size={18} aria-hidden />Analyser</>}
      </UrlForm>
      <Alert text={error} />
      <Alert text={notice} kind="alert-success" />
      {analysis && (
        <section key={analysis.analysis_id} className="card bg-base-100 card-body appear">
          {analysis.video.thumbnail && <img className="rounded-box w-full max-w-sm" src={analysis.video.thumbnail} alt="" referrerPolicy="no-referrer" />}
          <h2 className="card-title break-words">{analysis.video.title}</h2>
          <OptionsForm analysis={analysis} label="Télécharger" onSubmit={async (choice) => {
            await downloadsService.start({ analysis_id: analysis.analysis_id, ...choice });
            setAnalysis(undefined); setUrl(""); jobs.load();
          }} secondary={{ label: "Ajouter à la liste d’attente", onClick: async (choice) => {
            await waitlistService.add({ analysis_id: analysis.analysis_id, ...choice });
            setAnalysis(undefined); setUrl(""); setNotice("Ajouté à la liste d’attente.");
          } }} />
        </section>
      )}
      <h2 className="text-lg font-bold">Téléchargements récents</h2>
      <Alert text={jobs.error} />
      {jobs.data?.jobs.length === 0 && <p>Aucun téléchargement. Collez un lien ci-dessus.</p>}
      {jobs.data?.jobs.map((j) => <div key={j.id} className="card bg-base-100 p-4"><JobCard job={j} reload={jobs.load} /></div>)}
    </>
  );
}
