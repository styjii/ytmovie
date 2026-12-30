import { ArrowDown, ArrowUp, Pencil, Play, Save, Trash2 } from "lucide-react";
import { useState } from "react";
import { Alert } from "../components/Alert";
import { jobFrame, JobCard } from "../components/JobCard";
import { OptionsForm } from "../components/OptionsForm";
import { WaitlistSkeleton } from "../components/Skeletons";
import { UrlForm } from "../components/UrlForm";
import { type Action, useAction } from "../hooks/useAction";
import { usePoll } from "../hooks/usePoll";
import * as waitlistService from "../services/waitlist";
import type { Waitlist as WaitlistData, WaitingItemEditData } from "../types/api";

export default function Waitlist() {
  const list = usePoll<WaitlistData>("waitlist/", (d) => {
    return d.scheduled_count > 0 || d.items.some((i) => i.job?.active === true);
  });
  const [url, setUrl] = useState("");
  const [edit, setEdit] = useState<WaitingItemEditData>();
  const [adding, setAdding] = useState(false);
  const { busy, error, run } = useAction();

  const act = (action: Action) =>
    run(async () => {
      await action();
      await list.load();
    });
  const items = list.data?.items ?? [];
  const move = (i: number, step: number) => {
    const order = items.map((x) => x.id);
    [order[i], order[i + step]] = [order[i + step], order[i]];
    act(() => waitlistService.reorder(order));
  };

  return (
    <>
      <h1 className="text-4xl">Liste d’attente</h1>
      <UrlForm
        url={url}
        onChange={setUrl}
        busy={busy}
        placeholder="Lien à ajouter"
        label="Ajouter"
        onSubmit={() => {
          setAdding(true);
          act(() => waitlistService.add({ url })).then((ok) => {
            if (ok) setUrl("");
            setAdding(false);
          });
        }}
      >
        Ajouter
      </UrlForm>

      <div className="flex flex-wrap gap-2">
        <button
          className="btn btn-sm btn-primary"
          disabled={busy}
          onClick={() => act(waitlistService.startAll)}
        >
          Tout lancer
        </button>
        <button className="btn btn-sm" disabled={busy} onClick={() => act(waitlistService.stop)}>
          Arrêter la planification
        </button>
        <button className="btn btn-sm" disabled={busy} onClick={() => act(waitlistService.clearFinished)}>
          Retirer les terminés
        </button>
      </div>

      <Alert text={error || list.error} />
      {!list.data && !list.error && <WaitlistSkeleton label="Chargement de la liste" />}
      {!adding && list.data && items.length === 0 && <p>La liste est vide. Ajoutez un lien ci-dessus.</p>}

      {items.map((item, i) => (
        <article key={item.id} className={`${jobFrame(item.job?.status)} grid gap-2 p-4 appear`}>
          {item.job ? (
            <JobCard job={item.job} reload={list.load} />
          ) : (
            <>
              <p className="font-medium break-words">{item.video.title}</p>
              {item.scheduled && <span className="badge badge-info">Planifié</span>}
            </>
          )}

          <Alert text={item.start_error?.message} />

          <div className="flex flex-wrap gap-1">
            <button
              className="btn btn-sm"
              aria-label="Monter"
              disabled={busy || i === 0}
              onClick={() => move(i, -1)}
            >
              <ArrowUp size={16} aria-hidden />
            </button>
            <button
              className="btn btn-sm"
              aria-label="Descendre"
              disabled={busy || i === items.length - 1}
              onClick={() => move(i, 1)}
            >
              <ArrowDown size={16} aria-hidden />
            </button>

            {!item.job && (
              <>
                <button
                  className="btn btn-sm btn-primary"
                  disabled={busy}
                  onClick={() => act(() => waitlistService.start(item.id))}
                >
                  <Play size={16} aria-hidden />
                  Lancer
                </button>
                <button
                  className="btn btn-sm"
                  disabled={busy}
                  aria-expanded={edit?.item.id === item.id}
                  onClick={() =>
                    edit?.item.id === item.id
                      ? setEdit(undefined)
                      : run(async () => setEdit(await waitlistService.get(item.id)))
                  }
                >
                  <Pencil size={16} aria-hidden />
                  {edit?.item.id === item.id ? "Fermer" : "Modifier"}
                </button>
              </>
            )}
            <button
              className="btn btn-sm btn-error btn-outline"
              disabled={busy}
              onClick={() => act(() => waitlistService.remove(item.id))}
            >
              <Trash2 size={16} aria-hidden />
              Retirer
            </button>
          </div>

          {!item.job && edit?.item.id === item.id && (
            <OptionsForm
              analysis={edit.analysis}
              values={edit.values}
              label="Enregistrer"
              icon={Save}
              onSubmit={async (choice) => {
                await waitlistService.update(item.id, choice);
                setEdit(undefined);
                await list.load();
              }}
            />
          )}
        </article>
      ))}
      {adding && <WaitlistSkeleton />}
    </>
  );
}
