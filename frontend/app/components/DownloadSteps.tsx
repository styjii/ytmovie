import { Check, Circle, LoaderCircle } from "lucide-react";

interface Step {
  label: string;
  detail: string;
  phases: string[];
}

function stepsFor(streams: string[]): Step[] {
  const known = streams.some((kind) => kind !== "subtitle");
  const has = (kind: string) => !known || streams.includes(kind);
  // A "media" stream is a single file that already holds picture and sound: nothing to merge.
  const single = streams.includes("media");

  return [
    {
      label: "Préparation",
      detail: "Initialisation et vérification des informations.",
      phases: ["starting", "subtitles"],
    },
    (single || has("video")) && {
      label: single ? "Téléchargement" : "Téléchargement vidéo",
      detail: single ? "Vidéo et audio dans un seul flux." : "Téléchargement du flux vidéo.",
      phases: ["video", "media"],
    },
    !single &&
      has("audio") && {
        label: "Téléchargement audio",
        detail: "Téléchargement du flux audio.",
        phases: ["audio"],
      },
    !single &&
      has("video") &&
      has("audio") && {
        label: "Fusion",
        detail: "Combinaison des flux audio et vidéo.",
        phases: ["merging"],
      },
    {
      label: "Finalisation",
      detail: "Vérification et préparation du fichier final.",
      phases: ["processing", "converting", "recoding", "extracting_audio"],
    },
  ].filter((step): step is Step => !!step);
}

export function DownloadSteps({ phase, streams }: { phase: string; streams: string[] }) {
  const steps = stepsFor(streams);
  const current = steps.findIndex((step) => step.phases.includes(phase));
  // Cancelling (or an unknown phase) has no place in the sequence.
  if (current < 0) return null;

  return (
    <ol aria-label="Étapes du téléchargement" className="grid sm:grid-flow-col sm:auto-cols-fr gap-2 text-sm">
      {steps.map((step, i) => {
        const done = i < current;
        const active = i === current;
        const Icon = done ? Check : active ? LoaderCircle : Circle;

        return (
          <li
            key={step.label}
            aria-current={active ? "step" : undefined}
            className={`border-l-4 pl-3 sm:border-l-0 sm:border-t-4 sm:pl-0 sm:pt-2 ${
              done ? "border-success" : active ? "border-primary" : "border-base-300"
            }`}
          >
            <p className={`flex items-center gap-1.5 ${active ? "font-semibold" : done ? "" : "opacity-60"}`}>
              <Icon
                size={15}
                className={`shrink-0 ${active ? "text-primary motion-safe:animate-spin" : ""}`}
                aria-hidden
              />
              {step.label}
              <span className="sr-only">{done ? " (terminée)" : active ? " (en cours)" : " (à venir)"}</span>
            </p>
            {active && <p className="opacity-70">{step.detail}</p>}
          </li>
        );
      })}
    </ol>
  );
}
