import { useCallback, useState } from "react";
import { errorMessage } from "../utils/errors";

/** Action asynchrone déclenchée par l'interface ; son résultat est ignoré. */
export type Action = () => Promise<unknown>;

/** Exécute une action en suivant son état et son erreur. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = useCallback(async (action: Action) => {
    setBusy(true);
    setError("");
    try { await action(); return true; }
    catch (e) { setError(errorMessage(e)); return false; }
    finally { setBusy(false); }
  }, []);
  
  return { busy, error, run };
}
