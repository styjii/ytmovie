import { Outlet } from "react-router";
import logo from "../assets/logo.svg";

export default function AuthLayout() {
  return (
    <main className="max-w-sm mx-auto p-4 pt-6 sm:pt-10 appear">
      <img src={logo} alt="ytmovie" width={256} height={256} className="mx-auto mb-4 size-32 sm:size-40" />
      <Outlet />
    </main>
  );
}
