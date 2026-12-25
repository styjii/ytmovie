// Logique de la liste d'attente, sans DOM : classement des éléments, ordre, textes de synthèse.
// Isolée de waitlist.js pour pouvoir être testée avec Node (tests/js/waitlist.test.mjs).

// État d'affichage d'un élément : en attente, planifié, ou l'état de sa tâche une fois lancé.
export function kindOf(item) {
  if (!item.job) return item.scheduled ? "scheduled" : "waiting";
  if (item.job.active) return "active";
  return item.job.status; // done, failed, cancelled
}

// Les vidéos qui attendent (réordonnables) et celles dont le téléchargement est lancé.
export function splitItems(items) {
  const queue = [], launched = [];
  for (const item of items) (item.job ? launched : queue).push(item);
  return { queue, launched };
}

// Déplace `id` à la position `target` (0 = premier), bornée à la liste. Renvoie un nouveau tableau.
export function moveTo(ids, id, target) {
  const from = ids.indexOf(id);
  if (from === -1) return [...ids];
  const next = ids.filter((x) => x !== id);
  next.splice(Math.max(0, Math.min(target, next.length)), 0, id);
  return next;
}

// Décale `id` de `delta` rangs (-1 : monter, +1 : descendre). Sans effet aux extrémités.
export function shiftId(ids, id, delta) {
  const from = ids.indexOf(id);
  if (from === -1) return [...ids];
  return moveTo(ids, id, from + delta);
}

export const sameOrder = (a, b) => a.length === b.length && a.every((id, i) => id === b[i]);

// Les compteurs affichés dans la barre d'outils.
export function counts(items, scheduledCount = 0) {
  const { queue, launched } = splitItems(items);
  const by = (kind) => launched.filter((i) => kindOf(i) === kind).length;
  return {
    total: items.length,
    waiting: queue.length,
    scheduled: scheduledCount,
    // Éléments qu'« Lancer toute la liste » peut encore planifier.
    startable: queue.filter((i) => !i.scheduled).length,
    active: by("active"),
    done: by("done"),
    failed: by("failed") + by("cancelled"),
  };
}

const plural = (n, one, many) => `${n} ${n > 1 ? many : one}`;

// Phrase de synthèse de la barre d'outils.
export function summaryText(c, capacity) {
  if (!c.total) return "";
  const parts = [];
  // Les vidéos planifiées sont des vidéos qui attendent encore : on les compte une seule fois.
  if (c.waiting) {
    const planned = c.scheduled ? ` (dont ${plural(c.scheduled, "planifiée", "planifiées")})` : "";
    parts.push(`${plural(c.waiting, "vidéo attend", "vidéos attendent")}${planned}`);
  }
  if (c.active) parts.push(`${plural(c.active, "en cours", "en cours")}`);
  if (c.done) parts.push(`${plural(c.done, "terminée", "terminées")}`);
  if (c.failed) parts.push(`${plural(c.failed, "à relancer", "à relancer")}`);
  const places = capacity ? ` Places de téléchargement : ${capacity.running} utilisée${capacity.running > 1 ? "s" : ""} sur ${capacity.max}.` : "";
  return `${parts.join(", ").replace(/^./, (ch) => ch.toUpperCase())}.${places}`;
}

// Faut-il surveiller la liste de près ? Oui dès qu'un téléchargement ou une planification est en cours.
export const isBusy = (items) => items.some((i) => i.scheduled || (i.job && i.job.active));

// Libellé de la pastille d'un élément qui n'a pas (encore) de tâche.
export const waitingLabel = (item) => (item.scheduled ? "Planifié" : "En attente");
