import {
  Clapperboard,
  Download,
  ListVideo,
  LogOut,
  Moon,
  Settings as SettingsIcon,
  Users,
} from "lucide-react";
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
import { StatusBar } from "../components/StatusBar";
import * as authService from "../services/auth";
import { errorMessage } from "../utils/errors";
import { toggleTheme } from "../utils/theme";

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
    ["/", "Télécharger", "Télécharger", Download, can.download],
    ["/waitlist", "Liste d’attente", "Liste", ListVideo, can.download],
    ["/settings", "Paramètres", "Paramètres", SettingsIcon, true],
    ["/users", "Utilisateurs", "Comptes", Users, can.users],
  ] as const;
  const current = pathname.replace(/(.)\/$/, "$1");
  const denied = pages.some(([to, , , , allowed]) => to === current && !allowed);

  const fail = (e: unknown) => setError(errorMessage(e));
  const logout = () =>
    authService
      .logout()
      .then(() => navigate("/login"))
      .catch(fail);
  const allowedPages = pages.filter(([, , , , allowed]) => allowed);
  const initials = user.username.slice(0, 2).toUpperCase();

  return (
    <>
      <a href="#contenu" className="sr-only focus:not-sr-only focus:btn">
        Aller au contenu
      </a>

      <header className="sticky top-0 z-20 bg-base-100 border-b border-base-300">
        <div className="flex h-16 items-center gap-2 px-4 lg:gap-4 lg:px-6">
          <strong className="flex items-center gap-2 font-display text-2xl lg:mr-8">
            <span className="grid size-9 place-items-center rounded-field bg-primary text-primary-content">
              <Clapperboard size={22} aria-hidden />
            </span>
            YTMovie
          </strong>

          <nav className="hidden md:flex gap-1" aria-label="Navigation principale">
            {allowedPages.map(([to, label, , Icon]) => (
              <NavLink
                key={to}
                to={to}
                end
                className={({ isActive }) =>
                  `flex items-center gap-2 rounded-field px-2 lg:px-3 py-2 text-sm whitespace-nowrap ${
                    isActive
                      ? "bg-base-200 font-semibold shadow-[inset_0_-2px_0_var(--color-primary)] [&>svg]:text-primary"
                      : "font-medium text-muted hover:bg-base-200 hover:text-base-content"
                  }`
                }
              >
                <Icon size={16} className="hidden lg:block" aria-hidden />
                {label}
              </NavLink>
            ))}
          </nav>

          <button
            className="btn btn-ghost btn-sm btn-circle ml-auto md:max-lg:hidden"
            onClick={toggleTheme}
            aria-label="Changer de thème (clair ou sombre)"
          >
            <Moon size={18} aria-hidden />
          </button>

          {/* The key closes the menu after each navigation. */}
          <details key={pathname} className="dropdown dropdown-end md:max-lg:ml-auto">
            <summary className="flex cursor-pointer list-none items-center gap-2 [&::-webkit-details-marker]:hidden">
              <span className="grid size-9 place-items-center rounded-full border border-base-300 bg-base-200 text-xs font-semibold">
                {initials}
              </span>
              <span className="sr-only lg:not-sr-only text-sm font-medium">{user.username}</span>
            </summary>
            <ul className="dropdown-content menu z-30 mt-2 w-52 rounded-box border border-base-300 bg-base-100 shadow-lg">
              <li className="menu-title break-all">{user.username}</li>
              <li className="hidden md:max-lg:block">
                <button onClick={toggleTheme}>
                  <Moon size={16} aria-hidden />
                  Changer de thème
                </button>
              </li>
              <li>
                <button onClick={logout}>
                  <LogOut size={16} aria-hidden />
                  Déconnexion
                </button>
              </li>
            </ul>
          </details>

          <button
            className="btn btn-ghost btn-sm btn-square hidden lg:inline-flex"
            onClick={logout}
            aria-label="Déconnexion"
            title="Déconnexion"
          >
            <LogOut size={18} aria-hidden />
          </button>
        </div>
      </header>

      <main
        id="contenu"
        className="w-full max-w-5xl mx-auto px-4 pt-6 sm:pt-8 pb-32 md:pb-20 content-start grid grid-cols-[minmax(0,1fr)] gap-5"
      >
        <Alert text={error} />
        {denied ? (
          <Alert kind="alert-info" text="Votre rôle ne donne pas accès à cette page." />
        ) : (
          <Outlet context={user} />
        )}
      </main>

      <div className="fixed inset-x-0 bottom-0 z-20">
        {can.download && <StatusBar />}
        <nav
          className="flex border-t border-base-300 bg-base-100 md:hidden"
          aria-label="Navigation principale"
        >
          {allowedPages.map(([to, , label, Icon]) => (
            <NavLink
              key={to}
              to={to}
              end
              className={({ isActive }) =>
                `flex flex-1 flex-col items-center gap-1 py-2 text-xs ${
                  isActive ? "font-semibold" : "font-medium text-muted"
                }`
              }
            >
              {({ isActive }) => (
                <>
                  <span
                    className={`grid h-7 w-12 place-items-center rounded-full ${isActive ? "bg-base-200 text-primary" : ""}`}
                  >
                    <Icon size={18} aria-hidden />
                  </span>
                  {label}
                </>
              )}
            </NavLink>
          ))}
        </nav>
      </div>
    </>
  );
}
