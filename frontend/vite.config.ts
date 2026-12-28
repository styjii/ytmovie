import { reactRouter } from "@react-router/dev/vite";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig, loadEnv } from "vite";

// Même origine pour le navigateur : cookies de session et CSRF fonctionnent sans CORS.
// changeOrigin reste à false pour que Django compare le bon hôte.
export default defineConfig(({ mode }) => {
  // loadEnv lit aussi le fichier .env ; l'environnement du système reste prioritaire.
  const target = loadEnv(mode, process.cwd(), "").DJANGO_URL || "http://127.0.0.1:8000";
  const proxy = { "^/(api|static)/": { target, changeOrigin: false } };
  return {
    plugins: [tailwindcss(), reactRouter()],
    resolve: { tsconfigPaths: true },
    server: { proxy },
    preview: { proxy },
  };
});
