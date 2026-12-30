import { Check, Download, Folder, X } from "lucide-react";
import { useEffect, useState } from "react";
import { usePoll } from "../hooks/usePoll";
import * as settingsService from "../services/settings";
import type { JobList, ServerStatus } from "../types/api";
import { mo } from "../utils/format";

const DOWNLOADING = ["video", "audio", "media"];
const shortPath = (path: string) => {
  const parts = path.split(/[\\/]/).filter(Boolean);
  return parts.length > 2 ? `…/${parts.slice(-2).join("/")}` : path;
};

const Tool = ({ ok, label }: { ok: boolean; label: string }) => (
  <span className="hidden md:flex items-center gap-1 whitespace-nowrap">
    {ok ? (
      <Check size={14} className="text-success" aria-hidden />
    ) : (
      <X size={14} className="text-error" aria-hidden />
    )}
    {label}
    <span className="sr-only">{ok ? "disponible" : "introuvable"}</span>
  </span>
);

/** Server state and running downloads; only rendered for accounts allowed to download. */
export function StatusBar() {
  const [status, setStatus] = useState<ServerStatus>();
  const [offline, setOffline] = useState(false);
  const jobs = usePoll<JobList>("downloads/", (d) => d.jobs.some((j) => j.active));
  const { load } = jobs;

  useEffect(() => {
    const refresh = () => {
      settingsService.status().then(
        (next) => {
          setStatus(next);
          setOffline(false);
        },
        () => setOffline(true),
      );
    };
    refresh();
    const id = setInterval(refresh, 30000);
    window.addEventListener("ytmovie:changed", load);
    return () => {
      clearInterval(id);
      window.removeEventListener("ytmovie:changed", load);
    };
  }, [load]);

  const active = jobs.data?.jobs.filter((j) => j.active) ?? [];
  const speed = active.reduce((sum, j) => sum + (j.speed ?? 0), 0);
  // A global percentage only when every running download has a measured total.
  const measured = active.length > 0 && active.every((j) => DOWNLOADING.includes(j.phase) && !!j.total_bytes);
  const percent = measured
    ? Math.floor(
        (100 * active.reduce((s, j) => s + j.downloaded_bytes, 0)) /
          active.reduce((s, j) => s + (j.total_bytes ?? 0), 0),
      )
    : null;

  const down = offline || !!jobs.error;
  const incomplete = status && (!status.ffmpeg || !status.download_dir_writable);
  const [state, dot] = down
    ? ["Serveur injoignable", "bg-error"]
    : !status
      ? ["Connexion…", "bg-base-300"]
      : incomplete
        ? ["À vérifier", "bg-warning"]
        : ["Serveur prêt", "bg-success"];

  return (
    <footer
      aria-label="Barre d’état"
      className="flex h-10 items-center gap-4 border-t border-base-300 bg-base-100 px-4 text-xs"
    >
      <span className="flex items-center gap-2 font-semibold whitespace-nowrap">
        <span className={`size-2 rounded-full ${dot}`} aria-hidden />
        {state}
      </span>
      {status && (
        <>
          <Tool ok={status.ffmpeg} label="FFmpeg" />
          <Tool
            ok={!!status.js_runtime}
            label={status.js_runtime ? `JavaScript : ${status.js_runtime}` : "JavaScript"}
          />
          <span className="hidden md:flex min-w-0 items-center gap-1 opacity-70" title={status.download_dir}>
            <Folder size={14} className="shrink-0" aria-hidden />
            <span className="truncate">{shortPath(status.download_dir)}</span>
            {!status.download_dir_writable && <span className="text-error">(non inscriptible)</span>}
          </span>
        </>
      )}
      <span className="ml-auto flex items-center gap-2 whitespace-nowrap tabular-nums">
        {active.length > 0 ? (
          <>
            <Download size={14} className="text-info" aria-hidden />
            {active.length} en cours{speed > 0 && ` · ${mo(speed)}/s`}
            {percent !== null && (
              <>
                <progress
                  className="progress progress-primary hidden sm:block w-20"
                  value={percent}
                  max={100}
                  aria-label="Progression globale"
                />
                <span className="font-semibold text-primary">{percent} %</span>
              </>
            )}
          </>
        ) : (
          <span className="opacity-70">Aucun téléchargement en cours</span>
        )}
      </span>
    </footer>
  );
}
