import { Outlet } from "react-router";

export default function AuthLayout() {
  return (
    <main className="max-w-sm mx-auto p-4 pt-12 appear">
      <Outlet />
    </main>
  );
}
