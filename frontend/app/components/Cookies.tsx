import { useEffect, useState } from "react";
import { type Action, useAction } from "../hooks/useAction";
import * as settingsService from "../services/settings";
import { Alert } from "./Alert";
import type { BrowserOption, CookieOverview } from "../types/api";

export function Cookies() {
  const [data, setData] = useState<CookieOverview>();
  const [browsers, setBrowsers] = useState<BrowserOption[]>([]);
  const [mode, setMode] = useState("auto");
  const [browser, setBrowser] = useState("");
  const [message, setMessage] = useState("");
  const [token, setToken] = useState("");
  const { busy, error, run } = useAction();

  const load = async () => {
    const d = await settingsService.cookies();
    setData(d);
    setMode(d.mode);
    setBrowser(d.browser);
  };

  useEffect(() => {
    run(async () => {
      await load();
      setBrowsers((await settingsService.browsers()).supported);
    });
  }, []);

  const act = (action: Action) =>
    run(async () => {
      setMessage("");
      await action();
      await load();
    });

  return (
    <section className="card bg-base-100 card-body">
      <h2 className="card-title">Cookies</h2>
      <Alert text={error || data?.problem?.message} />
      {data && <p className="text-sm">Source utilisée : {data.active.label}</p>}

      <form
        className="grid gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          act(() => settingsService.configure({ mode, browser }));
        }}
      >
        <select
          aria-label="Mode"
          className="select w-full"
          value={mode}
          onChange={(e) => setMode(e.target.value)}
        >
          <option value="auto">Automatique</option>
          <option value="browser">Navigateur choisi</option>
          <option value="file">Fichier importé</option>
          <option value="none">Aucun cookie</option>
        </select>

        {mode === "browser" && (
          <select
            aria-label="Navigateur"
            className="select w-full"
            required
            value={browser}
            onChange={(e) => setBrowser(e.target.value)}
          >
            <option value="">Choisir un navigateur</option>
            {browsers.map((b) => (
              <option key={b.key} value={b.key}>
                {b.label}
              </option>
            ))}
          </select>
        )}

        <button className="btn btn-primary" disabled={busy}>
          Enregistrer
        </button>
      </form>

      <label className="fieldset">
        Importer un fichier cookies.txt
        <input
          type="file"
          accept=".txt"
          className="file-input w-full"
          disabled={busy}
          onChange={(e) => {
            const input = e.target,
              file = input.files?.[0];

            if (!file) return;

            const form = new FormData();
            form.append("file", file);

            act(async () => {
              await settingsService.importFile(form);
              setMessage("Cookies importés.");
            }).then(() => (input.value = ""));
          }}
        />
      </label>

      <div className="flex flex-wrap gap-2">
        <button
          className="btn btn-sm"
          disabled={busy}
          onClick={() =>
            act(async () => {
              const { check } = await settingsService.check();
              setMessage(check.message ?? JSON.stringify(check));
            })
          }
        >
          Vérifier
        </button>

        {data?.imported && (
          <button
            className="btn btn-sm"
            disabled={busy}
            onClick={() => act(() => settingsService.removeFile())}
          >
            Supprimer le fichier importé
          </button>
        )}

        <a className="btn btn-sm" href="/api/cookies/extension.zip">
          Télécharger l’extension
        </a>

        <button
          className="btn btn-sm"
          disabled={busy}
          onClick={() => act(async () => setToken((await settingsService.createToken()).token))}
        >
          Créer un jeton
        </button>
      </div>

      <Alert kind="alert-info" text={message} />

      {token && <Alert kind="alert-warning" text={`Jeton affiché une seule fois : ${token}`} />}

      {data?.tokens.map((t) => (
        <div key={t.id} className="flex justify-between gap-2 text-sm">
          <span>
            {t.label}, expire le {new Date(t.expires_at).toLocaleDateString("fr")}
          </span>
          <button className="link" onClick={() => act(() => settingsService.revokeToken(t.id))}>
            Révoquer
          </button>
        </div>
      ))}
    </section>
  );
}
