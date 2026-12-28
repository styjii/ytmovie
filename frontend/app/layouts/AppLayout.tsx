import { Clapperboard, Download, ListVideo, LogOut, Settings as SettingsIcon } from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet, redirect, useLoaderData, useNavigate, useRouteError } from "react-router";
import { Alert } from "../components/Alert";
import * as authService from "../services/auth";
import { errorMessage } from "../utils/errors";

export async function clientLoader() {
  const { user } = await authService.session();
  if (!user) throw redirect("/login");
  return user;
}

export const ErrorBoundary = () => {
  const error = useRouteError();
  return (
    <div className="p-4">
      <Alert text={errorMessage(error)} />
    </div>
  );
};

export default function AppLayout() {
  const navigate = useNavigate();
  const user = useLoaderData<typeof clientLoader>();
  const [error, setError] = useState("");

  const fail = (e: unknown) => setError(errorMessage(e));

  return (
    <>
      <a href="#contenu" className="sr-only focus:not-sr-only focus:btn">
        Aller au contenu
      </a>

      <header className="navbar sticky top-0 z-10 bg-base-100 border-b border-base-300 flex-wrap gap-2 px-4">
        <strong className="mr-auto flex items-center gap-2 text-lg">
          <Clapperboard className="text-primary" aria-hidden />
          YTMovie
        </strong>
        <button
          className="btn btn-ghost btn-sm"
          onClick={() =>
            authService
              .logout()
              .then(() => navigate("/login"))
              .catch(fail)
          }
        >
          <LogOut size={16} aria-hidden />
          Déconnexion<span className="hidden sm:inline">({user.username})</span>
        </button>

        <nav className="tabs tabs-border w-full">
          {(
            [
              ["/", "Télécharger", Download],
              ["/waitlist", "Liste d’attente", ListVideo],
              ["/settings", "Paramètres", SettingsIcon],
            ] as const
          ).map(([to, label, Icon]) => (
            <NavLink
              key={to}
              to={to}
              end
              className={({ isActive }) => `tab flex-1 sm:flex-none gap-2 ${isActive ? "tab-active" : ""}`}
            >
              <Icon size={16} className="hidden sm:block" aria-hidden />
              {label}
            </NavLink>
          ))}
        </nav>
      </header>

      <main id="contenu" className="w-full max-w-3xl mx-auto p-4 grid grid-cols-[minmax(0,1fr)] gap-4">
        <Alert text={error} />
        <Outlet context={user} />
      </main>
    </>
  );
}
