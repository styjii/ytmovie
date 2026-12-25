import test from "node:test";
import assert from "node:assert/strict";
import { counts, isBusy, kindOf, moveTo, sameOrder, shiftId, splitItems, summaryText, waitingLabel } from "../../static/downloader/js/waitlist-logic.js";

const item = (id, extra = {}) => ({ id, scheduled: false, job: null, ...extra });
const job = (status, active = false) => ({ id: `j-${status}`, status, active });

test("kindOf : en attente, planifié, puis l'état de la tâche", () => {
  assert.equal(kindOf(item("a")), "waiting");
  assert.equal(kindOf(item("a", { scheduled: true })), "scheduled");
  assert.equal(kindOf(item("a", { job: job("running", true) })), "active");
  assert.equal(kindOf(item("a", { job: job("pending", true) })), "active");
  assert.equal(kindOf(item("a", { job: job("done") })), "done");
  assert.equal(kindOf(item("a", { job: job("failed") })), "failed");
  assert.equal(kindOf(item("a", { job: job("cancelled") })), "cancelled");
});

test("splitItems sépare la file des vidéos lancées, en gardant l'ordre", () => {
  const items = [item("a"), item("b", { job: job("done") }), item("c"), item("d", { job: job("running", true) })];
  const { queue, launched } = splitItems(items);
  assert.deepEqual(queue.map((i) => i.id), ["a", "c"]);
  assert.deepEqual(launched.map((i) => i.id), ["b", "d"]);
});

test("moveTo et shiftId : déplacement borné, sans modifier l'entrée", () => {
  const ids = ["a", "b", "c", "d"];
  assert.deepEqual(moveTo(ids, "d", 0), ["d", "a", "b", "c"]);
  assert.deepEqual(moveTo(ids, "a", 99), ["b", "c", "d", "a"]);
  assert.deepEqual(moveTo(ids, "b", -5), ["b", "a", "c", "d"]);
  assert.deepEqual(shiftId(ids, "c", -1), ["a", "c", "b", "d"]);
  assert.deepEqual(shiftId(ids, "c", 1), ["a", "b", "d", "c"]);
  assert.deepEqual(shiftId(ids, "a", -1), ids, "premier : sans effet");
  assert.deepEqual(shiftId(ids, "d", 1), ids, "dernier : sans effet");
  assert.deepEqual(moveTo(ids, "inconnu", 1), ids);
  assert.deepEqual(ids, ["a", "b", "c", "d"], "l'entrée n'est pas modifiée");
});

test("sameOrder compare deux listes d'identifiants", () => {
  assert.ok(sameOrder(["a", "b"], ["a", "b"]));
  assert.ok(!sameOrder(["a", "b"], ["b", "a"]));
  assert.ok(!sameOrder(["a"], ["a", "b"]));
});

test("counts : ce que « Lancer toute la liste » peut encore planifier", () => {
  const items = [
    item("a"), item("b", { scheduled: true }), item("c", { job: job("running", true) }),
    item("d", { job: job("done") }), item("e", { job: job("failed") }), item("f", { job: job("cancelled") }),
  ];
  assert.deepEqual(counts(items, 1), { total: 6, waiting: 2, scheduled: 1, startable: 1, active: 1, done: 1, failed: 2 });
  assert.equal(counts([]).total, 0);
});

test("summaryText : phrase lisible avec les places utilisées, vide si la liste est vide", () => {
  const items = [item("a"), item("b", { job: job("running", true) })];
  const text = summaryText(counts(items), { running: 1, max: 2 });
  assert.match(text, /^1 vidéo attend, 1 en cours\./);
  assert.match(text, /1 utilisée sur 2/);
  const planned = summaryText(counts([item("a", { scheduled: true }), item("b", { scheduled: true })], 2), null);
  assert.equal(planned, "2 vidéos attendent (dont 2 planifiées).");
  assert.equal(summaryText(counts([]), null), "");
  assert.match(summaryText(counts([item("a"), item("b")]), null), /^2 vidéos attendent\.$/);
});

test("isBusy : surveillance rapprochée dès qu'il y a de l'activité", () => {
  assert.ok(!isBusy([item("a"), item("b", { job: job("done") })]));
  assert.ok(isBusy([item("a", { scheduled: true })]));
  assert.ok(isBusy([item("a", { job: job("running", true) })]));
});

test("waitingLabel", () => {
  assert.equal(waitingLabel(item("a")), "En attente");
  assert.equal(waitingLabel(item("a", { scheduled: true })), "Planifié");
});
