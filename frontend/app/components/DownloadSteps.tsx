import { Check, Circle, LoaderCircle, X } from "lucide-react";
import type { JobStep, StepKey, StepStatus } from "../types/api";

const STEPS: Record<StepKey, { label: string; detail: string }> = {
  init: { label: "Initialisation", detail: "Vérification du dossier et préparation." },
  extract: { label: "Extraction des informations", detail: "Lecture de la vidéo et choix des formats." },
  subtitles: { label: "Sous-titres", detail: "Téléchargement des sous-titres demandés." },
  video: { label: "Téléchargement vidéo", detail: "Téléchargement du flux vidéo." },
  audio: { label: "Téléchargement audio", detail: "Téléchargement du flux audio." },
  media: { label: "Téléchargement", detail: "Vidéo et audio dans un seul flux." },
  merge: { label: "Fusion", detail: "Combinaison des flux audio et vidéo." },
  convert: { label: "Conversion", detail: "Conversion vers un format lisible partout." },
  finalize: { label: "Finalisation", detail: "Vérification du fichier final." },
};

const STYLES: Record<StepStatus, { status: string; icon: typeof Check; color: string; row: string }> = {
  pending: { status: "En attente", icon: Circle, color: "opacity-50", row: "border-base-300" },
  active: {
    status: "En cours",
    icon: LoaderCircle,
    color: "text-primary",
    row: "border-primary bg-base-200",
  },
  done: { status: "Terminée", icon: Check, color: "text-success", row: "border-success" },
  failed: { status: "Échouée", icon: X, color: "text-error", row: "border-error bg-base-200" },
};

export function DownloadSteps({ steps }: { steps: JobStep[] }) {
  if (!steps.length) return null;

  return (
    <ol aria-label="Étapes du téléchargement" className="grid gap-1 text-sm">
      {steps.map(({ key, status, progress }) => {
        const { label, detail } = STEPS[key];
        const { status: text, icon: Icon, color, row } = STYLES[status];
        const active = status === "active";

        return (
          <li
            key={key}
            aria-current={active ? "step" : undefined}
            className={`grid gap-1 rounded-field border-l-4 px-3 py-1.5 ${row}`}
          >
            <p className="flex items-center gap-2">
              <Icon
                size={16}
                className={`shrink-0 ${color} ${active ? "motion-safe:animate-spin" : ""}`}
                aria-hidden
              />
              <span className={`min-w-0 ${active ? "font-semibold" : ""}`}>{label}</span>
              <span className={`ml-auto shrink-0 tabular-nums ${color}`}>
                {text}
                {active && progress !== null && ` · ${Math.floor(progress)} %`}
              </span>
            </p>
            {active && (
              <>
                <p className="opacity-70">{detail}</p>
                {/* Without a value, the bar is indeterminate: no percentage is invented. */}
                <progress
                  className="progress progress-primary w-full h-2"
                  value={progress ?? undefined}
                  max={100}
                  aria-label={label}
                />
              </>
            )}
          </li>
        );
      })}
    </ol>
  );
}
