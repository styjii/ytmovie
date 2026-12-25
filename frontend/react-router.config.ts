import type { Config } from "@react-router/dev/config";

export default {
  ssr: false,
  // Comportements de React Router v8 activés dès maintenant.
  future: {
    v8_middleware: true,
    v8_splitRouteModules: true,
    v8_viteEnvironmentApi: true,
    v8_passThroughRequests: true,
    v8_trailingSlashAwareDataRequests: true,
  },
} satisfies Config;
