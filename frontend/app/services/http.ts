let csrf = "";

const isObject = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null;

export async function api<T = unknown>(path: string, method = "GET", body?: unknown): Promise<T> {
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
  
  const data: unknown = await response.json().catch(() => null);
  
  if (!response.ok) {
    if (response.status === 401 && !/^\/(login|forgot|reset)/.test(location.pathname)) location.assign("/login");
    const e = isObject(data) && isObject(data.error) ? data.error : undefined;
    throw new Error(e ? [e.message, e.detail].filter(Boolean).join(" ") : `Erreur ${response.status} du serveur.`);
  }
  
  if (isObject(data) && typeof data.csrf === "string" && data.csrf) csrf = data.csrf; // le jeton change à la connexion
  
  return data as T; // seule frontière non vérifiée : la forme est celle du contrat (types/api.ts)
}
