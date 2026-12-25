import { reactRouter } from "@react-router/dev/vite";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vite";

// Même origine pour le navigateur : cookies de session et CSRF fonctionnent sans CORS.
// changeOrigin reste à false pour que Django compare le bon hôte.
const target = process.env.DJANGO_URL ?? "http://127.0.0.1:8000";
const proxy = { "^/(api|downloads|accounts|static|settings/cookies)/": { target, changeOrigin: false } };

export default defineConfig({
  plugins: [tailwindcss(), reactRouter()],
  resolve: { tsconfigPaths: true },
  server: { proxy },
  preview: { proxy },
});
