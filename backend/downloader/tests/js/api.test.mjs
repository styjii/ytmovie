import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { request, api, ApiError } from "../../static/downloader/js/api.js";

let calls, redirected, reply;
beforeEach(() => {
  calls = []; redirected = null;
  // Doublures minimales du navigateur : seuls les membres utilisés par api.js.
  Object.assign(globalThis, {
    document: { querySelector: () => ({ content: "jeton" }) },
    location: { pathname: "/waitlist/", search: "", assign: (/** @type {string} */ url) => { redirected = url; } },
  });
  globalThis.fetch = async (path, options) => { calls.push({ path, ...options }); return reply(); };
  reply = () => new Response("{}", { status: 200 });
});

test("seules les écritures envoient le jeton CSRF", async () => {
  await api.status();
  await api.analyze("u");
  assert.equal(calls[0].headers["X-CSRFToken"], undefined);
  assert.equal(calls[1].headers["X-CSRFToken"], "jeton");
  assert.equal(calls[1].body, JSON.stringify({ url: "u" }));
});

test("une session expirée renvoie à la connexion", async () => {
  reply = () => new Response('{"error":{"code":"auth_required","message":"Connectez-vous"}}', { status: 401 });
  await assert.rejects(request("/api/status/"), ApiError);
  assert.equal(redirected, "/accounts/login/?next=%2Fwaitlist%2F");
});

test("les pannes deviennent des erreurs lisibles", async () => {
  for (const [behaviour, code, retryable] of [
    [() => { throw new TypeError("réseau"); }, "unreachable", true],
    [() => new Response("<html>", { status: 502 }), "http_error", true],
    [() => new Response("<html>", { status: 200 }), "bad_response", true],
    [() => new Response('{"error":{"code":"x","message":"non"}}', { status: 400 }), "x", false],
  ]) {
    reply = behaviour;
    await assert.rejects(request("/a"), (/** @type {any} */ e) => e.code === code && e.retryable === retryable);
  }
});
