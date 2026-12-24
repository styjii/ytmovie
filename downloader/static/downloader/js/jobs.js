// Logique de suivi des téléchargements, sans DOM : états visuels, libellés, registre des tâches
// et cadence de synchronisation. Isolée de main.js pour pouvoir être testée avec Node.

// Phases où des octets sont reçus : seules elles ont une taille, une vitesse et un temps restant.
export const DOWNLOAD_PHASES = new Set(["video", "audio", "media", "subtitles"]);
// Post-traitements après le téléchargement (fusion, extraction, conversion, finalisation).
export const POST_PHASES = new Set(["merging", "extracting_audio", "recoding", "converting", "processing"]);
// Doit rester égal à RECENT_JOBS dans downloader/views.py.
export const RECENT_LIMIT = 12;

export const POST_INFO = {
  merging: { label: "Fusion", title: "Fusion de la vidéo et de l'audio", detail: "Les flux téléchargés sont assemblés en un seul fichier." },
  extracting_audio: { label: "Extraction audio", title: "Extraction de l'audio", detail: "La piste audio est extraite du téléchargement." },
  recoding: { label: "Conversion", title: "Conversion du format", detail: "Le fichier est converti dans le format demandé." },
  converting: { label: "Conversion", title: "Conversion en MP4 (H.264 + AAC)", detail: "Le fichier est converti pour être lisible partout." },
  processing: { label: "Finalisation", title: "Finalisation du fichier", detail: "Dernières opérations sur le fichier téléchargé." },
};

const BASE_LABELS = { pending: "En attente", cancelling: "Annulation...", done: "Terminé", failed: "Échec", cancelled: "Annulé" };

export const isPostProcessing = (job) => Boolean(job.active && job.status === "running" && POST_PHASES.has(job.phase));

// État visuel : le statut du serveur, sauf annulation en cours et post-traitement (couleur propre).
export function uiState(job) {
  if (job.active && job.phase === "cancelling") return "cancelling";
  if (isPostProcessing(job)) return "merging";
  return job.status;
}

// Libellé court de l'étape en cours (pastille de la carte).
export function pillLabel(job) {
  const ui = uiState(job);
  if (ui === "merging") return (POST_INFO[job.phase] || POST_INFO.processing).label;
  if (ui === "running") return job.phase === "starting" ? "Préparation" : "Téléchargement";
  return BASE_LABELS[ui] || job.status;
}

// Libellé de la ligne dans la liste des récents : le pourcentage n'a de sens que pendant le transfert.
export function listLabel(job) {
  if (uiState(job) === "running" && DOWNLOAD_PHASES.has(job.phase)) return `Téléchargement ${Math.round(job.progress || 0)} %`;
  return pillLabel(job);
}

// Durée écoulée au format m:ss ou h:mm:ss.
export function formatClock(ms) {
  const total = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(total / 3600), m = Math.floor((total % 3600) / 60), s = total % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

// Registre des tâches connues du navigateur : source de vérité unique de l'interface.
// Chaque requête reçoit un numéro à l'ENVOI (ticket()). Une réponse plus ancienne que ce que l'on
// connaît déjà d'une tâche est ignorée : les réponses peuvent arriver dans le désordre, mais
// jamais faire revenir une tâche en arrière. Une charge identique conserve le même objet, ce
// qui permet de ne rien redessiner quand rien n'a changé.
export class JobStore {
  constructor(limit = RECENT_LIMIT) {
    this.limit = limit;
    this.seq = 0;
    this.entries = new Map(); // id -> { job, sig, ticket }
    this.order = [];          // ids affichés dans les récents, du plus récent au plus ancien
    this.listTicket = 0;
  }

  ticket() { return ++this.seq; }

  get(id) { return this.entries.get(id)?.job ?? null; }

  apply(job, ticket) {
    const prev = this.entries.get(job.id);
    if (prev && ticket < prev.ticket) return { stale: true, changed: false, job: prev.job };
    const sig = JSON.stringify(job);
    const changed = !prev || prev.sig !== sig;
    const kept = changed ? job : prev.job;
    this.entries.set(job.id, { job: kept, sig, ticket });
    return { stale: false, changed, job: kept };
  }

  // Applique une réponse « liste » : met à jour chaque tâche (avec la garde ci-dessus) puis, si
  // cette liste est la plus récente reçue, fixe l'ordre d'affichage. Les tâches apprises APRÈS
  // l'envoi de cette requête (création, réponse plus récente) n'y figurent pas encore : on les
  // garde plutôt que de les faire disparaître.
  /** @param {any[]} jobs @param {number} ticket @param {string | null} [keepId] */
  applyList(jobs, ticket, keepId = null) {
    const changedIds = [];
    for (const job of jobs) if (this.apply(job, ticket).changed) changedIds.push(job.id);
    if (ticket < this.listTicket) return { stale: true, changedIds, order: this.order };
    this.listTicket = ticket;
    const listed = new Set(jobs.map((j) => j.id));
    const newer = [...this.entries].filter(([id, e]) => !listed.has(id) && e.ticket > ticket).map(([, e]) => e.job);
    const unique = new Map(); // une tâche n'apparaît qu'une fois, même si la réponse la répète
    for (const j of [...jobs.map((x) => this.get(x.id)), ...newer]) unique.set(j.id, j);
    const merged = [...unique.values()]
      .sort((a, b) => (b.created_at || "").localeCompare(a.created_at || ""))
      .slice(0, this.limit);
    this.order = merged.map((j) => j.id);
    const shown = new Set(this.order);
    for (const id of [...this.entries.keys()]) if (!shown.has(id) && id !== keepId) this.entries.delete(id);
    return { stale: false, changedIds, order: this.order };
  }

  listed() { return this.order.map((id) => this.get(id)).filter(Boolean); }
}

// Délai avant la prochaine synchronisation, ou null : rien à surveiller, on s'arrête.
// Actif : 1 s (4 s si l'onglet est masqué). Au repos : 15 s, onglet visible seulement (le retour
// d'un onglet masqué relance tout de suite). En cas d'échec : 1, 2, 4, 8 s, sans insister davantage.
/** @param {{ openActive?: boolean, othersActive?: boolean, hidden: boolean, failures?: number }} state */
export function nextDelay({ openActive, othersActive, hidden, failures = 0 }) {
  if (failures > 0) return Math.min(1000 * 2 ** (failures - 1), 8000);
  if (openActive || othersActive) return hidden ? 4000 : 1000;
  return hidden ? null : 15000;
}

// La liste doit-elle être relue ? La tâche ouverte met sa propre ligne à jour via son détail :
// la liste n'est relue que pour les AUTRES tâches actives, après un changement important
// (démarrage, fin), et de temps en temps pour voir ce qui se passe dans un autre onglet.
export function listDue({ now, lastListAt, dirty, openActive, othersActive, hidden }) {
  if (dirty || lastListAt == null) return true;
  const age = now - lastListAt;
  if (othersActive) return age >= (hidden ? 4000 : 2000);
  if (openActive) return age >= 10000;
  return age >= 15000;
}
