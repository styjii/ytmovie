import { useState } from "react";
import { Link, useParams } from "react-router";
import { Alert } from "../components/Alert";
import { Field } from "../components/Field";
import { useAction } from "../hooks/useAction";
import * as authService from "../services/auth";

/** /forgot: request the link; /reset/:uid/:token: new password. */
export const clientLoader = () => authService.session().catch(() => null); // CSRF token

export default function Reset() {
  const { uid, token } = useParams();
  const [message, setMessage] = useState("");
  const { busy, error, run } = useAction();
  const field = (name: string, label: string, type: string) => (
    <Field name={name} label={label} type={type} />
  );

  return (
    <>
      <form
        className="card bg-base-100 card-body"
        onSubmit={(e) => {
          e.preventDefault();
          const data = Object.fromEntries(new FormData(e.currentTarget));

          run(async () => {
            const send = uid ? authService.confirmReset : authService.requestReset;
            setMessage((await send({ ...data, uid, token })).message);
          });
        }}
      >
        <h1 className="card-title">{uid ? "Nouveau mot de passe" : "Mot de passe oublié"}</h1>
        {uid ? (
          <>
            {field("password1", "Nouveau mot de passe", "password")}
            {field("password2", "Confirmation", "password")}
          </>
        ) : (
          field("email", "Adresse e-mail du compte", "email")
        )}

        <Alert text={error} />
        <Alert text={message} kind="alert-success" />
        <button className="btn btn-primary" disabled={busy}>
          {uid ? "Changer le mot de passe" : "Envoyer le lien"}
        </button>
        <Link className="link" to="/login">
          Retour à la connexion
        </Link>
      </form>
    </>
  );
}
