import type { Config } from "@react-router/dev/config";

export default {
  ssr: false,
  // React Router v8 behaviours enabled ahead of time.
  future: {
    v8_middleware: true,
    v8_splitRouteModules: true,
    v8_viteEnvironmentApi: true,
    v8_passThroughRequests: true,
    v8_trailingSlashAwareDataRequests: true,
  },
} satisfies Config;
