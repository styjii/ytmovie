import { type RouteConfig, index, layout, route } from "@react-router/dev/routes";

export default [
  route("login", "routes/login.tsx"),
  route("forgot", "routes/reset.tsx", { id: "forgot" }),
  route("reset/:uid/:token", "routes/reset.tsx"),
  layout("routes/layout.tsx", [
    index("routes/home.tsx"),
    route("waitlist", "routes/waitlist.tsx"),
    route("settings", "routes/settings.tsx"),
  ]),
] satisfies RouteConfig;
