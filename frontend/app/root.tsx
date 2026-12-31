import { isRouteErrorResponse, Links, Meta, Outlet, Scripts, ScrollRestoration } from "react-router";
import type { Route } from "./+types/root";
import "@fontsource/barlow/400.css";
import "@fontsource/barlow/500.css";
import "@fontsource/barlow/600.css";
import "@fontsource/barlow-condensed/600.css";
import "./app.css";
import logo from "./assets/logo.svg";

const NAME = "ytmovie";
const DESCRIPTION =
  "Téléchargez des vidéos YouTube et Facebook : collez un lien, choisissez la qualité, suivez chaque étape.";
/** Dark background of the logo. */
const THEME_COLOR = "#0f0114";
// Link previews need absolute addresses: set VITE_SITE_URL (see .env.example) before building.
const SITE_URL = (import.meta.env.VITE_SITE_URL ?? "").replace(/\/$/, "");
const OG_IMAGE = `${SITE_URL}/og-image.png`;

export function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="fr" suppressHydrationWarning>
      <head>
        <meta charSet="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <title>{NAME}</title>
        <meta name="application-name" content={NAME} />
        <meta name="apple-mobile-web-app-title" content={NAME} />
        <meta name="description" content={DESCRIPTION} />
        <meta name="theme-color" content={THEME_COLOR} />

        <meta property="og:type" content="website" />
        <meta property="og:site_name" content={NAME} />
        <meta property="og:locale" content="fr_FR" />
        <meta property="og:title" content={NAME} />
        <meta property="og:description" content={DESCRIPTION} />
        <meta property="og:image" content={OG_IMAGE} />
        <meta property="og:image:width" content="1200" />
        <meta property="og:image:height" content="630" />
        <meta property="og:image:alt" content="Logo ytmovie" />
        {SITE_URL && <meta property="og:url" content={`${SITE_URL}/`} />}
        <meta name="twitter:card" content="summary_large_image" />
        <meta name="twitter:title" content={NAME} />
        <meta name="twitter:description" content={DESCRIPTION} />
        <meta name="twitter:image" content={OG_IMAGE} />
        <meta name="twitter:image:alt" content="Logo ytmovie" />

        <link rel="icon" href="/favicon.ico" sizes="48x48" />
        <link rel="icon" type="image/svg+xml" href="/favicon.svg" />
        <link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png" />
        <link rel="manifest" href="/site.webmanifest" />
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
  return (
    <div className="grid justify-items-center gap-4 p-8 pt-24">
      <img src={logo} alt={NAME} width={256} height={256} className="size-28" />
      <span className="loading loading-spinner" />
    </div>
  );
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
