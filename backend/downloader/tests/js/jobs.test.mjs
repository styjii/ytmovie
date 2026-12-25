// Tests de la logique de suivi (downloader/static/downloader/js/jobs.js) : `node --test`.
import test from "node:test";
import assert from "node:assert/strict";
import { JobStore, formatClock, isPostProcessing, listDue, listLabel, nextDelay, pillLabel, uiState } from "../../static/downloader/js/jobs.js";

const job = (over = {}) => ({
  id: "a", status: "running", phase: "video", active: true, progress: 40, created_at: "2026-01-01T10:00:00",
  video: { title: "T" }, options: {}, files: [], ...over,
});

test("états visuels : chaque statut et chaque phase a son état", () => {
  assert.equal(uiState(job({ status: "pending", phase: "starting" })), "pending");
  assert.equal(uiState(job()), "running");
  assert.equal(uiState(job({ phase: "merging" })), "merging");
  assert.equal(uiState(job({ phase: "extracting_audio" })), "merging");
  assert.equal(uiState(job({ phase: "cancelling" })), "cancelling");
  assert.equal(uiState(job({ status: "done", active: false, phase: "" })), "done");
  assert.equal(uiState(job({ status: "failed", active: false })), "failed");
  assert.equal(uiState(job({ status: "cancelled", active: false })), "cancelled");
});

test("une tâche terminée n'est jamais en post-traitement, même si sa phase est restée « merging »", () => {
  assert.equal(isPostProcessing(job({ status: "failed", active: false, phase: "merging" })), false);
  assert.equal(uiState(job({ status: "failed", active: false, phase: "merging" })), "failed");
});

test("libellés : téléchargement avec pourcentage, fusion sans pourcentage", () => {
  assert.equal(listLabel(job({ progress: 42.4 })), "Téléchargement 42 %");
  assert.equal(listLabel(job({ phase: "merging", progress: 100 })), "Fusion");
  assert.equal(pillLabel(job({ phase: "merging" })), "Fusion");
  assert.equal(pillLabel(job({ status: "pending", phase: "starting" })), "En attente");
  assert.equal(pillLabel(job({ phase: "starting" })), "Préparation");
  assert.equal(pillLabel(job({ phase: "cancelling" })), "Annulation...");
  assert.equal(listLabel(job({ status: "done", active: false })), "Terminé");
  assert.equal(listLabel(job({ status: "failed", active: false })), "Échec");
  assert.equal(listLabel(job({ status: "cancelled", active: false })), "Annulé");
});

test("durée écoulée", () => {
  assert.equal(formatClock(0), "00:00");
  assert.equal(formatClock(75_000), "01:15");
  assert.equal(formatClock(3_725_000), "1:02:05");
  assert.equal(formatClock(-5), "00:00");
});

test("une réponse plus ancienne n'écrase jamais une réponse plus récente", () => {
  const store = new JobStore();
  const t1 = store.ticket(), t2 = store.ticket();
  assert.equal(store.apply(job({ progress: 80 }), t2).changed, true);
  const late = store.apply(job({ progress: 10 }), t1); // arrive après, mais envoyée avant
  assert.equal(late.stale, true);
  assert.equal(store.get("a").progress, 80);
});

test("une terminaison n'est pas annulée par une réponse « en cours » plus ancienne", () => {
  const store = new JobStore();
  const old = store.ticket(), recent = store.ticket();
  store.apply(job({ status: "done", active: false, phase: "", progress: 100 }), recent);
  assert.equal(store.apply(job({ phase: "merging" }), old).stale, true);
  assert.equal(store.get("a").status, "done");
});

test("une charge identique ne change rien et conserve le même objet", () => {
  const store = new JobStore();
  const first = store.apply(job(), store.ticket());
  const again = store.apply(job(), store.ticket());
  assert.equal(first.changed, true);
  assert.equal(again.changed, false);
  assert.equal(again.job, first.job);
});

test("une nouvelle tentative (progression à 0) est acceptée si elle est plus récente", () => {
  const store = new JobStore();
  store.apply(job({ status: "failed", active: false, progress: 40 }), store.ticket());
  const retry = store.apply(job({ status: "pending", phase: "starting", progress: 0, attempts: 2 }), store.ticket());
  assert.equal(retry.changed, true);
  assert.equal(store.get("a").progress, 0);
});

test("liste : ordre du serveur, aucun doublon", () => {
  const store = new JobStore();
  const jobs = [job({ id: "c", created_at: "2026-01-03" }), job({ id: "b", created_at: "2026-01-02" }), job({ id: "a", created_at: "2026-01-01" })];
  store.applyList(jobs, store.ticket());
  assert.deepEqual(store.order, ["c", "b", "a"]);
  store.applyList([...jobs, jobs[0]], store.ticket()); // doublon renvoyé par erreur
  assert.deepEqual(store.order, ["c", "b", "a"]);
});

test("liste : plafonnée comme le serveur", () => {
  const store = new JobStore(3);
  const jobs = Array.from({ length: 5 }, (_, i) => job({ id: `j${i}`, created_at: `2026-01-0${5 - i}` }));
  store.applyList(jobs, store.ticket());
  assert.equal(store.order.length, 3);
});

test("liste : une tâche créée après l'envoi de la requête ne disparaît pas", () => {
  const store = new JobStore();
  const listTicket = store.ticket();                       // la liste part...
  const created = job({ id: "new", created_at: "2026-02-01" });
  store.apply(created, store.ticket());                    // ...la création répond avant elle
  store.applyList([job({ id: "a" })], listTicket);         // cliché antérieur : sans « new »
  assert.deepEqual(store.order, ["new", "a"]);
});

test("liste : une réponse plus ancienne ne remplace pas l'ordre déjà affiché", () => {
  const store = new JobStore();
  const t1 = store.ticket(), t2 = store.ticket();
  store.applyList([job({ id: "x", created_at: "2026-03-01" }), job({ id: "a" })], t2);
  const res = store.applyList([job({ id: "a" })], t1);
  assert.equal(res.stale, true);
  assert.deepEqual(store.order, ["x", "a"]);
});

test("liste : une tâche sortie de la liste est oubliée, sauf celle qui est ouverte", () => {
  const store = new JobStore();
  store.applyList([job({ id: "a" }), job({ id: "b", created_at: "2026-01-02" })], store.ticket());
  store.applyList([job({ id: "b", created_at: "2026-01-02" })], store.ticket(), "a");
  assert.ok(store.get("a"), "la tâche ouverte reste connue");
  store.applyList([job({ id: "b", created_at: "2026-01-02" })], store.ticket());
  assert.equal(store.get("a"), null);
});

test("cadence : rapide si actif, lente au repos, arrêt si masqué, recul en cas d'échec", () => {
  assert.equal(nextDelay({ openActive: true, othersActive: false, hidden: false }), 1000);
  assert.equal(nextDelay({ openActive: false, othersActive: true, hidden: false }), 1000);
  assert.equal(nextDelay({ openActive: true, othersActive: false, hidden: true }), 4000);
  assert.equal(nextDelay({ openActive: false, othersActive: false, hidden: false }), 15000);
  assert.equal(nextDelay({ openActive: false, othersActive: false, hidden: true }), null);
  assert.deepEqual([1, 2, 3, 4, 5, 9].map((failures) => nextDelay({ openActive: true, hidden: false, failures })), [1000, 2000, 4000, 8000, 8000, 8000]);
});

test("liste relue seulement quand c'est utile", () => {
  const base = { now: 100_000, lastListAt: 99_500, dirty: false, openActive: true, othersActive: false, hidden: false };
  assert.equal(listDue(base), false, "seule la tâche ouverte bouge : son détail suffit");
  assert.equal(listDue({ ...base, dirty: true }), true);
  assert.equal(listDue({ ...base, lastListAt: null }), true);
  assert.equal(listDue({ ...base, othersActive: true }), false);
  assert.equal(listDue({ ...base, othersActive: true, lastListAt: 97_900 }), true);
  assert.equal(listDue({ ...base, lastListAt: 89_000 }), true, "une relecture périodique voit les autres onglets");
  assert.equal(listDue({ ...base, openActive: false, lastListAt: 90_000 }), false);
  assert.equal(listDue({ ...base, openActive: false, lastListAt: 84_000 }), true);
});
