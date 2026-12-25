import { LogIn } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, useAction } from "../lib/api";
import { Alert } from "../lib/ui";

export default function Login() {
  const navigate = useNavigate();
  const [signup, setSignup] = useState(false);
  const [open, setOpen] = useState(false);
  const { busy, error, run } = useAction();
  useEffect(() => {
    run(async () => {
      const s = await api("auth/session/");
      if (s.user) navigate("/", { replace: true });
      setOpen(s.signup_open);
    });
  }, []);
  const field = (name: string, label: string, type = "text", auto = name) => (
    <label className="fieldset">{label}
      <input className="input w-full" name={name} type={type} autoComplete={auto} required />
    </label>
  );
  return (
    <main className="max-w-sm mx-auto p-4 pt-12 appear">
      <h1 className="text-3xl font-bold mb-4">YTMovie</h1>
      <form key={String(signup)} className="card bg-base-100 card-body" onSubmit={(e) => {
        e.preventDefault();
        const data = Object.fromEntries(new FormData(e.currentTarget));
        run(async () => { await api(`auth/${signup ? "signup" : "login"}/`, "POST", data); navigate("/"); });
      }}>
        {field("username", "Identifiant")}
        {signup && field("email", "Adresse e-mail", "email")}
        {field(signup ? "password1" : "password", "Mot de passe", "password", signup ? "new-password" : "current-password")}
        {signup && field("password2", "Confirmation", "password", "new-password")}
        {!signup && <label className="flex gap-2"><input type="checkbox" name="remember" className="checkbox checkbox-sm" defaultChecked />Rester connecté</label>}
        <Alert text={error} />
        <button className="btn btn-primary" disabled={busy}><LogIn size={18} aria-hidden />{signup ? "Créer le compte" : "Se connecter"}</button>
        {open && <button type="button" className="link" onClick={() => setSignup(!signup)}>{signup ? "J’ai déjà un compte" : "Créer un compte"}</button>}
        {!signup && <Link className="link text-sm text-center" to="/forgot">Mot de passe oublié ?</Link>}
      </form>
    </main>
  );
}
