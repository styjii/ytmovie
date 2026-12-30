import { Clapperboard, Download, ListVideo, LogOut, Settings as SettingsIcon, Users } from "lucide-react";
import { useState } from "react";
import {
  NavLink,
  Outlet,
  redirect,
  useLoaderData,
  useLocation,
  useNavigate,
  useRouteError,
} from "react-router";
import { Alert } from "../components/Alert";
import * as authService from "../services/auth";
import { errorMessage } from "../utils/errors";

export async function clientLoader() {
  const { user } = await authService.session();
  if (!user) throw redirect("/login");
  return user;
}

// Roles may change at any time: read the session again on every navigation.
export const shouldRevalidate = () => true;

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
  const { pathname } = useLocation();
  const { can } = user;
  const pages = [
    ["/", "Télécharger", Download, can.download],
    ["/waitlist", "Liste d’attente", ListVideo, can.download],
    ["/settings", "Paramètres", SettingsIcon, true],
    ["/users", "Utilisateurs", Users, can.users],
  ] as const;
  const current = pathname.replace(/(.)\/$/, "$1");
  const denied = pages.some(([to, , , allowed]) => to === current && !allowed);

  const fail = (e: unknown) => setError(errorMessage(e));

  return (
    <>
      <a href="#contenu" className="sr-only focus:not-sr-only focus:btn">
        Aller au contenu
      </a>

      <header className="sticky top-0 z-10 bg-base-100 border-b border-base-300">
        <div className="max-w-4xl mx-auto px-4 flex flex-wrap items-center gap-x-8">
          <strong className="flex items-center gap-2 py-3 mr-auto sm:mr-0 font-display text-2xl">
            <Clapperboard className="text-primary" aria-hidden />
            YTMovie
          </strong>
          <button
            className="btn btn-ghost btn-sm sm:order-last sm:ml-auto"
            onClick={() =>
              authService
                .logout()
                .then(() => navigate("/login"))
                .catch(fail)
            }
          >
            <LogOut size={16} aria-hidden />
            Déconnexion<span className="hidden md:inline">({user.username})</span>
          </button>
          <nav className="flex w-full sm:w-auto" aria-label="Navigation principale">
            {pages
              .filter(([, , , allowed]) => allowed)
              .map(([to, label, Icon]) => (
                <NavLink
                  key={to}
                  to={to}
                  end
                  className={({ isActive }) =>
                    `flex flex-1 sm:flex-none items-center justify-center gap-2 border-b-2 px-3 py-3 font-medium ${
                      isActive ? "border-primary" : "border-transparent opacity-70 hover:opacity-100"
                    }`
                  }
                >
                  <Icon size={16} className="hidden sm:block" aria-hidden />
                  {label}
                </NavLink>
              ))}
          </nav>
        </div>
      </header>

      <main
        id="contenu"
        className="w-full max-w-4xl mx-auto px-4 py-6 sm:py-8 content-start grid grid-cols-[minmax(0,1fr)] gap-5"
      >
        <Alert text={error} />
        {denied ? (
          <Alert kind="alert-info" text="Votre rôle ne donne pas accès à cette page." />
        ) : (
          <Outlet context={user} />
        )}
      </main>
    </>
  );
}
