import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../services/http";
import { errorMessage } from "../utils/errors";

/** Charge une ressource puis l'actualise : vite pendant un téléchargement, lentement sinon. */
export function usePoll<T>(path: string, isActive: (data: T) => boolean) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const latest = useRef(0);
  const load = useCallback(async () => {
    const id = ++latest.current; // une réponse en retard n'écrase pas une plus récente
    
    try { const next = await api<T>(path); if (id === latest.current) { setData(next); setError(""); } }
    catch (e) { if (id === latest.current) setError(errorMessage(e)); }
  }, [path]);
  
  const delay = data && isActive(data) ? 1000 : 8000;
  
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const id = setInterval(load, delay);
    return () => clearInterval(id);
  }, [load, delay]);
  
  return { data, error, load };
}
