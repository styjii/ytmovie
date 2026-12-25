import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { api, useAction } from "../lib/api";
import { Alert } from "../lib/ui";

/** /forgot : demande du lien ; /reset/:uid/:token : nouveau mot de passe. */
export default function Reset() {
  const { uid, token } = useParams();
  const [message, setMessage] = useState("");
  const { busy, error, run } = useAction();
  useEffect(() => { run(() => api("auth/session/")); }, []); // jeton CSRF
  const field = (name: string, label: string, type: string) => (
    <label className="fieldset">{label}<input className="input w-full" name={name} type={type} required /></label>
  );
  return (
    <main className="max-w-sm mx-auto p-4 pt-12 appear">
      <form className="card bg-base-100 card-body" onSubmit={(e) => {
        e.preventDefault();
        const data = Object.fromEntries(new FormData(e.currentTarget));
        run(async () => {
          const path = uid ? "auth/password-reset/confirm/" : "auth/password-reset/";
          setMessage((await api(path, "POST", { ...data, uid, token })).message);
        });
      }}>
        <h1 className="card-title">{uid ? "Nouveau mot de passe" : "Mot de passe oublié"}</h1>
        {uid ? <>{field("password1", "Nouveau mot de passe", "password")}{field("password2", "Confirmation", "password")}</>
          : field("email", "Adresse e-mail du compte", "email")}
        <Alert text={error} />
        <Alert text={message} kind="alert-success" />
        <button className="btn btn-primary" disabled={busy}>{uid ? "Changer le mot de passe" : "Envoyer le lien"}</button>
        <Link className="link" to="/login">Retour à la connexion</Link>
      </form>
    </main>
  );
}
