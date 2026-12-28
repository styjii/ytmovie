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
    <ol aria-label="Étapes du téléchargement" className="grid gap-2 text-sm">
      {steps.map((step, i) => {
        const Icon = i < current ? Check : i === current ? LoaderCircle : Circle;
        const color =
          i < current ? "text-success" : i === current ? "text-primary animate-spin" : "opacity-40";

        return (
          <li key={step.label} aria-current={i === current ? "step" : undefined} className="flex gap-2">
            <Icon size={18} className={`shrink-0 ${color}`} aria-hidden />
            <div className={i > current ? "opacity-50" : ""}>
              <p className={i === current ? "font-medium" : ""}>
                {step.label}
                <span className="sr-only">
                  {i < current ? " (terminée)" : i === current ? " (en cours)" : " (à venir)"}
                </span>
              </p>
              {i === current && <p className="opacity-70">{step.detail}</p>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
