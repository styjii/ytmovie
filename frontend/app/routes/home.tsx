import { Search } from "lucide-react";
import { useState } from "react";
import { api, useAction, usePoll } from "../lib/api";
import { Alert, JobCard, OptionsForm } from "../lib/ui";

export default function Home() {
  const [url, setUrl] = useState("");
  const [analysis, setAnalysis] = useState<any>();
  const [notice, setNotice] = useState("");
  const { busy, error, run } = useAction();
  const jobs = usePoll<{ jobs: any[] }>("downloads/", (d) => d.jobs.some((j) => j.active));

  return (
    <>
      <form className="join w-full" onSubmit={(e) => {
        e.preventDefault();
        setAnalysis(undefined); setNotice("");
        run(async () => setAnalysis(await api("analyze/", "POST", { url })));
      }}>
        <input className="input join-item w-full" type="url" required value={url} onChange={(e) => setUrl(e.target.value)}
          aria-label="Adresse de la vidéo" placeholder="Lien YouTube ou Facebook" />
        <button className="btn btn-primary join-item" disabled={busy} aria-label="Analyser">{busy ? <span className="loading loading-spinner" /> : <><Search size={18} aria-hidden />Analyser</>}</button>
      </form>
      <Alert text={error} />
      <Alert text={notice} kind="alert-success" />
      {analysis && (
        <section key={analysis.analysis_id} className="card bg-base-100 card-body appear">
          {analysis.video.thumbnail && <img className="rounded-box w-full max-w-sm" src={analysis.video.thumbnail} alt="" referrerPolicy="no-referrer" />}
          <h2 className="card-title break-words">{analysis.video.title}</h2>
          <OptionsForm analysis={analysis} label="Télécharger" onSubmit={async (choice) => {
            await api("downloads/", "POST", { analysis_id: analysis.analysis_id, ...choice });
            setAnalysis(undefined); setUrl(""); jobs.load();
          }} secondary={{ label: "Ajouter à la liste d’attente", onClick: async (choice) => {
            await api("waitlist/", "POST", { analysis_id: analysis.analysis_id, ...choice });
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
