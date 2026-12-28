import type { ReactNode } from "react";

// Each skeleton follows the layout of the card it replaces.
const Bone = ({ className }: { className: string }) => (
  <div className={`skeleton ${className}`} aria-hidden />
);

const Card = ({ label, className, children }: { label: string; className: string; children: ReactNode }) => (
  <div role="status" className={`card bg-base-100 appear ${className}`}>
    <span className="sr-only">{label}</span>
    {children}
  </div>
);

export const AnalysisSkeleton = () => (
  <Card label="Analyse de la vidéo en cours" className="card-body">
    <Bone className="w-full max-w-sm aspect-video" />
    <Bone className="h-6 w-3/4" />
    <div className="grid gap-3 sm:grid-cols-2">
      <Bone className="h-16" />
      <Bone className="h-16" />
      <Bone className="h-16" />
      <Bone className="h-10 sm:col-span-2" />
      <Bone className="h-10 sm:col-span-2" />
    </div>
  </Card>
);

export const WaitlistSkeleton = ({ label = "Ajout à la liste d’attente" }) => (
  <Card label={label} className="p-4 gap-2">
    <Bone className="h-6 w-2/3" />
    <div className="flex flex-wrap gap-1">
      {["w-10", "w-10", "w-24", "w-24", "w-24"].map((w, i) => (
        <Bone key={i} className={`h-8 ${w}`} />
      ))}
    </div>
  </Card>
);

export const JobSkeleton = () => (
  <Card label="Chargement des téléchargements" className="p-4 gap-2">
    <div className="flex justify-between gap-2">
      <Bone className="h-6 w-2/3" />
      <Bone className="h-6 w-20" />
    </div>
    <Bone className="h-8 w-full" />
  </Card>
);
