import { Check, X } from "lucide-react";
import type { JobStep, StepKey, StepStatus } from "../types/api";

const STEPS: Record<StepKey, string> = {
  init: "Initialisation",
  extract: "Extraction",
  subtitles: "Sous-titres",
  video: "Vidéo",
  audio: "Audio",
  media: "Téléchargement",
  merge: "Fusion",
  convert: "Conversion",
  finalize: "Finalisation",
};

const STYLES: Record<StepStatus, { text: string; circle: string; label: string }> = {
  pending: { text: "En attente", circle: "border-2 border-base-300", label: "text-muted" },
  active: { text: "En cours", circle: "border-[3px] border-primary", label: "font-semibold" },
  done: { text: "Terminée", circle: "bg-success text-success-content", label: "text-muted" },
  failed: { text: "Échouée", circle: "bg-error text-error-content", label: "font-semibold text-error" },
};

/** Vertical list in a narrow card, horizontal stepper as soon as there is room. */
export function DownloadSteps({ steps }: { steps: JobStep[] }) {
  if (!steps.length) return null;

  return (
    <div className="@container">
      <ol
        aria-label="Étapes du téléchargement"
        className="grid gap-1.5 text-sm @xl:flex @xl:gap-0 @xl:text-xs"
      >
        {steps.map(({ key, status, progress }, i) => {
          const { text, circle, label } = STYLES[status];
          const active = status === "active";

          return (
            <li
              key={key}
              aria-current={active ? "step" : undefined}
              className="relative flex items-center gap-2 @xl:min-w-0 @xl:flex-1 @xl:flex-col @xl:gap-1 @xl:text-center"
            >
              {i < steps.length - 1 && (
                <span
                  className={`absolute top-3 left-[calc(50%+1rem)] right-[calc(-50%+1rem)] hidden h-0.5 @xl:block ${
                    status === "done" ? "bg-success" : "bg-base-300"
                  }`}
                  aria-hidden
                />
              )}
              <span
                className={`grid size-5 @xl:size-6 shrink-0 place-items-center rounded-full ${circle}`}
                aria-hidden
              >
                {status === "done" && <Check size={14} />}
                {status === "failed" && <X size={14} />}
                {active && <span className="size-2 rounded-full bg-primary motion-safe:animate-pulse" />}
                {status === "pending" && <span className="hidden @xl:block text-muted">{i + 1}</span>}
              </span>
              <span className={`min-w-0 break-words ${label}`}>
                {STEPS[key]}
                {active && progress !== null && (
                  <span className="hidden @xl:inline"> · {Math.floor(progress)} %</span>
                )}
              </span>
              <span
                className={`ml-auto shrink-0 tabular-nums @xl:sr-only ${
                  active ? "text-primary" : status === "failed" ? "text-error" : "text-muted"
                }`}
              >
                {active && progress !== null ? `${Math.floor(progress)} %` : text}
              </span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
