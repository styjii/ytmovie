import { isRouteErrorResponse, Links, Meta, Outlet, Scripts, ScrollRestoration } from "react-router";
import type { Route } from "./+types/root";
import "@fontsource/barlow/400.css";
import "@fontsource/barlow/500.css";
import "@fontsource/barlow/600.css";
import "@fontsource/barlow-condensed/600.css";
import "./app.css";

export function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr" suppressHydrationWarning>
      <head>
        <meta charSet="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <title>YTMovie</title>
        <Meta />
        <Links />
        <script
          dangerouslySetInnerHTML={{
            __html:
              "try{var t=localStorage.theme,n={dark:'dracula',nord:'synthwave'}[t];if(n)localStorage.theme=t=n;if(t)document.documentElement.dataset.theme=t}catch(e){}",
          }}
        />
      </head>
      <body className="min-h-screen bg-base-200">
        {children}
        <ScrollRestoration />
        <Scripts />
      </body>
    </html>
  );
}

export default function App() {
  return <Outlet />;
}

export function HydrateFallback() {
  return <span className="loading loading-spinner m-8" />;
}

export function ErrorBoundary({ error }: Route.ErrorBoundaryProps) {
  const message = isRouteErrorResponse(error)
    ? error.status === 404
      ? "Page introuvable."
      : error.statusText
    : error instanceof Error
      ? error.message
      : "Erreur inconnue.";
  return (
    <main className="p-6">
      <div role="alert" className="alert alert-error">
        {message}
      </div>
      <a className="btn mt-4" href="/">
        Retour à l’accueil
      </a>
    </main>
  );
}
