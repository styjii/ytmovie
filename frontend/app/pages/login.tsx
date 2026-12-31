import { LogIn } from "lucide-react";
import { useState } from "react";
import { Link, redirect, useNavigate } from "react-router";
import { Alert } from "../components/Alert";
import { Field } from "../components/Field";
import { useAction } from "../hooks/useAction";
import * as authService from "../services/auth";
import type { Session } from "../types/api";
import { errorMessage } from "../utils/errors";
import type { Route } from "./+types/login";

type LoginData = Pick<Session, "user" | "signup_open"> & { error?: string };

export async function clientLoader(): Promise<LoginData> {
  const s: LoginData = await authService
    .session()
    .catch((e: unknown) => ({ error: errorMessage(e), user: null, signup_open: false }));

  if (s.user) throw redirect("/");
  return s;
}

export default function Login({ loaderData }: Route.ComponentProps) {
  const navigate = useNavigate();
  const open = loaderData.signup_open;
  const [signup, setSignup] = useState(false);
  const { busy, error, run } = useAction();
  
  const field = (name: string, label: string, type = "text", auto = name) => (
    <Field name={name} label={label} type={type} autoComplete={auto} />
  );
  
  return (
    <>
      <h1 className="sr-only">{signup ? "Créer un compte ytmovie" : "Connexion à ytmovie"}</h1>
      <Alert text={loaderData.error} />
      
      <form key={String(signup)} className="card bg-base-100 card-body" onSubmit={(e) => {
        e.preventDefault();
        const data = Object.fromEntries(new FormData(e.currentTarget));
        run(async () => { await (signup ? authService.signup : authService.login)(data); navigate("/"); });
      }}>
        {field("username", "Identifiant")}
        {signup && field("email", "Adresse e-mail", "email")}
        {field(signup ? "password1" : "password", "Mot de passe", "password", signup ? "new-password" : "current-password")}
        {signup && field("password2", "Confirmation", "password", "new-password")}
        
        {!signup && <label className="flex gap-2">
          <input type="checkbox" name="remember" className="checkbox checkbox-sm" defaultChecked />Rester connecté
        </label>}
        <Alert text={error} />
        <button className="btn btn-primary" disabled={busy}><LogIn size={18} aria-hidden />
          {signup ? "Créer le compte" : "Se connecter"}
        </button>
        {open && <button type="button" className="link" onClick={() => setSignup(!signup)}>
          {signup ? "J’ai déjà un compte" : "Créer un compte"}
        </button>}
        {!signup && <Link className="link text-sm text-center" to="/forgot">Mot de passe oublié ?</Link>}
      </form>
    </>
  );
}
