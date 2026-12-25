import { useCallback, useEffect, useRef, useState } from "react";

let csrf = "";

export async function api<T = any>(path: string, method = "GET", body?: unknown): Promise<T> {
  const form = body instanceof FormData;
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, {
      method,
      headers: { "X-CSRFToken": csrf, ...(body && !form ? { "Content-Type": "application/json" } : {}) },
      body: form ? body : body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new Error("Serveur injoignable. Vérifiez que Django est démarré.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && !/^\/(login|forgot|reset)/.test(location.pathname)) location.assign("/login");
    const e = data?.error;
    throw new Error(e ? [e.message, e.detail].filter(Boolean).join(" ") : `Erreur ${response.status} du serveur.`);
  }
  if (data?.csrf) csrf = data.csrf; // le jeton change à la connexion
  return data as T;
}

/** Exécute une action en suivant son état et son erreur. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = useCallback(async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try { await action(); return true; }
    catch (e) { setError((e as Error).message); return false; }
    finally { setBusy(false); }
  }, []);
  return { busy, error, run };
}

/** Charge une ressource puis l'actualise : vite pendant un téléchargement, lentement sinon. */
export function usePoll<T>(path: string, isActive: (data: T) => boolean) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const latest = useRef(0);
  const load = useCallback(async () => {
    const id = ++latest.current; // une réponse en retard n'écrase pas une plus récente
    try { const next = await api<T>(path); if (id === latest.current) { setData(next); setError(""); } }
    catch (e) { if (id === latest.current) setError((e as Error).message); }
  }, [path]);
  const delay = data && isActive(data) ? 1000 : 8000;
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const id = setInterval(load, delay);
    return () => clearInterval(id);
  }, [load, delay]);
  return { data, error, load };
}
