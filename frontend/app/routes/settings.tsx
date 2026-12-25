import { useEffect, useState } from "react";
import { useOutletContext } from "react-router";
import { api, useAction } from "../lib/api";
import { Alert } from "../lib/ui";

export default function Settings() {
  const user = useOutletContext<{ cookie_admin: boolean }>();
  const [status, setStatus] = useState<any>();
  const [theme, setTheme] = useState("");
  const { error, run } = useAction();
  useEffect(() => { setTheme(localStorage.theme ?? ""); run(async () => setStatus(await api("status/"))); }, []);
  const choose = (value: string) => {
    setTheme(value);
    if (value) { localStorage.theme = value; document.documentElement.dataset.theme = value; }
    else { localStorage.removeItem("theme"); delete document.documentElement.dataset.theme; }
  };
  return (
    <>
      <section className="card bg-base-100 card-body">
        <label className="fieldset">Thème
          <select className="select w-full" value={theme} onChange={(e) => choose(e.target.value)}>
            <option value="">Système</option><option value="light">Clair</option><option value="dark">Sombre</option><option value="nord">Nord</option>
          </select>
        </label>
      </section>
      <section className="card bg-base-100 card-body">
        <h2 className="card-title">Serveur</h2>
        <Alert text={error} />
        {status && <ul className="text-sm break-all">
          <li>FFmpeg : {status.ffmpeg ? "disponible" : "introuvable"}</li>
          <li>Moteur JavaScript : {status.js_runtime ?? "introuvable"}</li>
          <li>Dossier : {status.download_dir} {!status.download_dir_writable && "(non inscriptible)"}</li>
          <li>Téléchargements simultanés : {status.max_concurrent_downloads} (réglable dans .env)</li>
        </ul>}
      </section>
      {user.cookie_admin ? <Cookies /> : <Alert kind="alert-info" text="La gestion des cookies est réservée à un administrateur autorisé." />}
    </>
  );
}

function Cookies() {
  const [data, setData] = useState<any>();
  const [browsers, setBrowsers] = useState<any[]>([]);
  const [mode, setMode] = useState("auto");
  const [browser, setBrowser] = useState("");
  const [message, setMessage] = useState("");
  const [token, setToken] = useState("");
  const { busy, error, run } = useAction();
  const load = async () => {
    const d = await api("cookies/");
    setData(d); setMode(d.mode); setBrowser(d.browser);
  };
  useEffect(() => { run(async () => { await load(); setBrowsers((await api("cookies/browsers/")).supported); }); }, []);
  const act = (action: () => Promise<unknown>) => run(async () => { setMessage(""); await action(); await load(); });
  return (
    <section className="card bg-base-100 card-body">
      <h2 className="card-title">Cookies</h2>
      <Alert text={error || data?.problem?.message} />
      {data && <p className="text-sm">Source utilisée : {data.active.label}</p>}
      <form className="grid gap-2" onSubmit={(e) => { e.preventDefault(); act(() => api("cookies/config/", "POST", { mode, browser })); }}>
        <select aria-label="Mode" className="select w-full" value={mode} onChange={(e) => setMode(e.target.value)}>
          <option value="auto">Automatique</option><option value="browser">Navigateur choisi</option>
          <option value="file">Fichier importé</option><option value="none">Aucun cookie</option>
        </select>
        {mode === "browser" && (
          <select aria-label="Navigateur" className="select w-full" required value={browser} onChange={(e) => setBrowser(e.target.value)}>
            <option value="">Choisir un navigateur</option>
            {browsers.map((b) => <option key={b.key} value={b.key}>{b.label}</option>)}
          </select>
        )}
        <button className="btn btn-primary" disabled={busy}>Enregistrer</button>
      </form>
      <label className="fieldset">Importer un fichier cookies.txt
        <input type="file" accept=".txt" className="file-input w-full" disabled={busy} onChange={(e) => {
          const input = e.target, file = input.files?.[0];
          if (!file) return;
          const form = new FormData();
          form.append("file", file);
          act(async () => { await api("cookies/import/", "POST", form); setMessage("Cookies importés."); }).then(() => (input.value = ""));
        }} />
      </label>
      <div className="flex flex-wrap gap-2">
        <button className="btn btn-sm" disabled={busy} onClick={() => act(async () => {
          const { check } = await api("cookies/check/", "POST", { live: true });
          setMessage(check.message ?? JSON.stringify(check));
        })}>Vérifier</button>
        {data?.imported && <button className="btn btn-sm" disabled={busy} onClick={() => act(() => api("cookies/import/", "DELETE"))}>Supprimer le fichier importé</button>}
        <a className="btn btn-sm" href="/settings/cookies/extension.zip">Télécharger l’extension</a>
        <button className="btn btn-sm" disabled={busy} onClick={() => act(async () => setToken((await api("cookies/tokens/", "POST", { label: "extension" })).token))}>Créer un jeton</button>
      </div>
      <Alert kind="alert-info" text={message} />
      {token && <Alert kind="alert-warning" text={`Jeton affiché une seule fois : ${token}`} />}
      {data?.tokens.map((t: any) => (
        <div key={t.id} className="flex justify-between gap-2 text-sm">
          <span>{t.label}, expire le {new Date(t.expires_at).toLocaleDateString("fr")}</span>
          <button className="link" onClick={() => act(() => api(`cookies/tokens/${t.id}/`, "DELETE"))}>Révoquer</button>
        </div>
      ))}
    </section>
  );
}
