const UNITS = ["o", "Ko", "Mo", "Go", "To"];

export function formatBytes(n) {
  if (!Number.isFinite(n) || n <= 0) return "0 o";
  const i = Math.min(UNITS.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
  const v = n / 1024 ** i;
  return `${v >= 100 || i === 0 ? Math.round(v) : v.toFixed(1).replace(".", ",")} ${UNITS[i]}`;
}

export function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "";
  const s = Math.round(seconds);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60;
  const mm = h ? String(m).padStart(2, "0") : String(m);
  return (h ? `${h}:` : "") + `${mm}:${String(r).padStart(2, "0")}`;
}

export function formatEta(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "";
  if (seconds < 60) return `${Math.round(seconds)} s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ${String(Math.round(seconds % 60)).padStart(2, "0")} s`;
  return `${Math.floor(seconds / 3600)} h ${String(Math.floor((seconds % 3600) / 60)).padStart(2, "0")} min`;
}

export function formatDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });
}

export function formatViews(n) {
  return Number.isFinite(n) ? `${n.toLocaleString("fr-FR")} vues` : "";
}

let names = null;
export function languageName(code, fallback) {
  try {
    names = names || new Intl.DisplayNames(["fr"], { type: "language" });
    const label = names.of(code);
    if (label && label !== code) return label.charAt(0).toUpperCase() + label.slice(1);
  } catch (e) { /* code non reconnu */ }
  return fallback || code;
}
