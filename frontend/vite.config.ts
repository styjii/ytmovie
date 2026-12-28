import { reactRouter } from "@react-router/dev/vite";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig, loadEnv } from "vite";

// Same origin for the browser: session and CSRF cookies work without CORS.
// changeOrigin stays false so that Django compares the right host.
export default defineConfig(({ mode }) => {
  // loadEnv also reads the .env file; the system environment still takes precedence.
  const target = loadEnv(mode, process.cwd(), "").DJANGO_URL || "http://127.0.0.1:8000";
  const proxy = { "^/api/": { target, changeOrigin: false } };
  return {
    plugins: [tailwindcss(), reactRouter()],
    resolve: { tsconfigPaths: true },
    server: { proxy },
    preview: { proxy },
  };
});
