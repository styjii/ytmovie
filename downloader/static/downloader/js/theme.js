const THEMES = ["dark", "light", "nord"];

function apply(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  // La barre du navigateur mobile suit la couleur de fond du thème.
  const meta = document.querySelector('meta[name="theme-color"]');
  const bg = getComputedStyle(document.documentElement).getPropertyValue("--bg").trim();
  if (meta && bg) meta.setAttribute("content", bg);
  document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
    btn.setAttribute("aria-checked", String(btn.dataset.themeChoice === theme));
    btn.tabIndex = btn.dataset.themeChoice === theme ? 0 : -1;
  });
}

export function initTheme() {
  const group = document.getElementById("theme-switch");
  apply(document.documentElement.getAttribute("data-theme") || "dark");
  const choose = (theme) => {
    apply(theme);
    try { localStorage.setItem("ytmovie-theme", theme); } catch (e) { /* stockage indisponible */ }
  };
  group.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-theme-choice]");
    if (btn) choose(btn.dataset.themeChoice);
  });
  group.addEventListener("keydown", (event) => {  // flèches : comportement d'un groupe radio
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!step) return;
    const current = THEMES.indexOf(document.documentElement.getAttribute("data-theme"));
    const next = THEMES[(current + step + THEMES.length) % THEMES.length];
    choose(next);
    group.querySelector(`[data-theme-choice="${next}"]`).focus();
    event.preventDefault();
  });
}
