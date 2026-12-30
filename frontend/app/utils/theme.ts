import { useSyncExternalStore } from "react";

const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};

/** Chosen theme ("" = system), shared by the header button and the settings page. */
export const useTheme = () =>
  useSyncExternalStore(
    subscribe,
    () => localStorage.getItem("theme") ?? "",
    () => "",
  );

export function saveTheme(value: string) {
  if (value) {
    localStorage.theme = value;
    document.documentElement.dataset.theme = value;
  } else {
    localStorage.removeItem("theme");
    delete document.documentElement.dataset.theme;
  }
  listeners.forEach((listener) => listener());
}

/** Switch between the light and dark themes; "Nord" stays available in the settings. */
export function toggleTheme() {
  const current = localStorage.getItem("theme") ?? "";
  const dark = current ? current !== "light" : matchMedia("(prefers-color-scheme: dark)").matches;
  saveTheme(dark ? "light" : "dracula");
}
