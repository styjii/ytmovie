import { useEffect, useState } from "react";
import { useOutletContext } from "react-router";
import { Alert } from "../components/Alert";
import { useAction } from "../hooks/useAction";
import { Cookies } from "../components/Cookies";
import * as settingsService from "../services/settings";
import { saveTheme } from "../utils/theme";
import type { ServerStatus, User } from "../types/api";

export default function Settings() {
  const user = useOutletContext<User>();
  const [status, setStatus] = useState<ServerStatus>();
  const [theme, setTheme] = useState("");
  const { error, run } = useAction();

  useEffect(() => {
    setTheme(localStorage.getItem("theme") ?? "");
    run(async () => setStatus(await settingsService.status()));
  }, []);

  const choose = (value: string) => {
    setTheme(value);
    saveTheme(value);
  };

  return (
    <>
      <section className="card bg-base-100 card-body">
        <label className="fieldset">
          Thème
          <select className="select w-full" value={theme} onChange={(e) => choose(e.target.value)}>
            <option value="">Système</option>
            <option value="light">Clair</option>
            <option value="dracula">Sombre</option>
            <option value="synthwave">Nord</option>
          </select>
        </label>
      </section>

      <section className="card bg-base-100 card-body">
        <h2 className="card-title">Serveur</h2>
        <Alert text={error} />

        {status && (
          <ul className="text-sm break-all">
            <li>FFmpeg : {status.ffmpeg ? "disponible" : "introuvable"}</li>
            <li>Moteur JavaScript : {status.js_runtime ?? "introuvable"}</li>
            <li>
              Dossier : {status.download_dir} {!status.download_dir_writable && "(non inscriptible)"}
            </li>
            <li>Téléchargements simultanés : {status.max_concurrent_downloads} (réglable dans .env)</li>
          </ul>
        )}
      </section>

      {user.cookie_admin ? (
        <Cookies />
      ) : (
        <Alert kind="alert-info" text="La gestion des cookies est réservée à un administrateur autorisé." />
      )}
    </>
  );
}
