import { type RouteConfig, index, layout, route } from "@react-router/dev/routes";

export default [
  layout("layouts/AuthLayout.tsx", [
    route("login", "pages/login.tsx"),
    route("forgot", "pages/reset.tsx", { id: "forgot" }),
    route("reset/:uid/:token", "pages/reset.tsx"),
  ]),
  layout("layouts/AppLayout.tsx", [
    index("pages/home.tsx"),
    route("waitlist", "pages/waitlist.tsx"),
    route("settings", "pages/settings.tsx"),
    route("users", "pages/users.tsx"),
  ]),
] satisfies RouteConfig;
