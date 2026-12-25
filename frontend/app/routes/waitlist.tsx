import { ArrowDown, ArrowUp, Pencil, Play, Trash2 } from "lucide-react";
import { useState } from "react";
import { api, useAction, usePoll } from "../lib/api";
import { Alert, JobCard, OptionsForm } from "../lib/ui";

export default function Waitlist() {
  const list = usePoll<any>("waitlist/", (d) => d.scheduled_count > 0 || d.items.some((i: any) => i.job?.active));
  const [url, setUrl] = useState("");
  const [edit, setEdit] = useState<any>();
  const { busy, error, run } = useAction();
  const act = (path: string, method = "POST", body?: object) => run(async () => { await api(`waitlist/${path}`, method, body); await list.load(); });
  const items: any[] = list.data?.items ?? [];
  const move = (i: number, step: number) => {
    const order = items.map((x) => x.id);
    [order[i], order[i + step]] = [order[i + step], order[i]];
    act("reorder/", "POST", { order });
  };
  return (
    <>
      <form className="join w-full" onSubmit={(e) => { e.preventDefault(); act("", "POST", { url }).then((ok) => ok && setUrl("")); }}>
        <input className="input join-item w-full" type="url" required value={url} onChange={(e) => setUrl(e.target.value)} aria-label="Adresse de la vidéo" placeholder="Lien à ajouter" />
        <button className="btn btn-primary join-item" disabled={busy}>Ajouter</button>
      </form>
      <div className="flex flex-wrap gap-2">
        <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => act("start-all/")}>Tout lancer</button>
        <button className="btn btn-sm" disabled={busy} onClick={() => act("stop/")}>Arrêter la planification</button>
        <button className="btn btn-sm" disabled={busy} onClick={() => act("clear-finished/")}>Retirer les terminés</button>
      </div>
      <Alert text={error || list.error} />
      {list.data && items.length === 0 && <p>La liste est vide. Ajoutez un lien ci-dessus.</p>}
      {items.map((item, i) => (
        <article key={item.id} className="card bg-base-100 p-4 gap-2 appear">
          {item.job ? <JobCard job={item.job} reload={list.load} /> : (
            <><p className="font-medium break-words">{item.video.title}</p>
              {item.scheduled && <span className="badge badge-info">Planifié</span>}</>
          )}
          <Alert text={item.start_error?.message ?? (item.start_error && String(item.start_error))} />
          <div className="flex flex-wrap gap-1">
            <button className="btn btn-sm" aria-label="Monter" disabled={busy || i === 0} onClick={() => move(i, -1)}><ArrowUp size={16} aria-hidden /></button>
            <button className="btn btn-sm" aria-label="Descendre" disabled={busy || i === items.length - 1} onClick={() => move(i, 1)}><ArrowDown size={16} aria-hidden /></button>
            {!item.job && <>
              <button className="btn btn-sm btn-primary" disabled={busy} onClick={() => act(`${item.id}/start/`)}><Play size={16} aria-hidden />Lancer</button>
              <button className="btn btn-sm" disabled={busy} aria-expanded={edit?.item.id === item.id} onClick={() => edit?.item.id === item.id ? setEdit(undefined) : run(async () => setEdit(await api(`waitlist/${item.id}/`)))}><Pencil size={16} aria-hidden />{edit?.item.id === item.id ? "Fermer" : "Modifier"}</button>
            </>}
            <button className="btn btn-sm btn-error btn-outline" disabled={busy} onClick={() => act(`${item.id}/`, "DELETE")}><Trash2 size={16} aria-hidden />Retirer</button>
          </div>
          {!item.job && edit?.item.id === item.id && (
            <OptionsForm analysis={edit.analysis} values={edit.values} label="Enregistrer" onSubmit={async (choice) => {
              await api(`waitlist/${item.id}/`, "PATCH", choice);
              setEdit(undefined); await list.load();
            }} />
          )}
        </article>
      ))}
    </>
  );
}
