import { useCallback, useState } from "react";
import { errorMessage } from "../utils/errors";

/** Asynchronous action triggered by the UI; its result is ignored. */
export type Action = () => Promise<unknown>;

/** Run an action while tracking its state and error. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = useCallback(async (action: Action) => {
    setBusy(true);
    setError("");
    try {
      await action();
      return true;
    } catch (e) {
      setError(errorMessage(e));
      return false;
    } finally {
      setBusy(false);
    }
  }, []);

  return { busy, error, run };
}
