import { useEffect, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router";
import { api } from "../lib/api";
import { Alert } from "../lib/ui";

export default function AppLayout() {
  const navigate = useNavigate();
  const [user, setUser] = useState<any>();
  const [error, setError] = useState("");
  const fail = (e: Error) => setError(e.message);
  useEffect(() => {
    api("auth/session/").then((s) => (s.user ? setUser(s.user) : navigate("/login", { replace: true }))).catch(fail);
  }, []);
  if (!user) return error ? <div className="p-4"><Alert text={error} /></div> : <span className="loading loading-spinner m-8" />;
  return (
    <>
      <header className="navbar bg-base-100 flex-wrap gap-2 px-4">
        <strong className="mr-auto">YTMovie</strong>
        <button className="btn btn-ghost btn-sm" onClick={() => api("auth/logout/", "POST").then(() => navigate("/login")).catch(fail)}>
          Déconnexion ({user.username})
        </button>
        <nav className="tabs tabs-border w-full">
          {[["/", "Télécharger"], ["/waitlist", "Liste d’attente"], ["/settings", "Paramètres"]].map(([to, label]) => (
            <NavLink key={to} to={to} end className={({ isActive }) => `tab ${isActive ? "tab-active" : ""}`}>{label}</NavLink>
          ))}
        </nav>
      </header>
      <main className="max-w-3xl mx-auto p-4 grid grid-cols-[minmax(0,1fr)] gap-4">
        <Alert text={error} />
        <Outlet context={user} />
      </main>
    </>
  );
}
