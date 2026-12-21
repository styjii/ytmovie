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
  const menu = document.getElementById("theme-menu");
  const trigger = document.getElementById("theme-trigger");
  apply(document.documentElement.getAttribute("data-theme") || "dark");
  const choose = (theme) => {
    apply(theme);
    try { localStorage.setItem("ytmovie-theme", theme); } catch (e) { /* stockage indisponible */ }
  };

  // Sous-menu (en dessous de 1024 px, le CSS n'affiche le groupe qu'ouvert ; au-dessus il est toujours déplié).
  const isOpen = () => menu.dataset.open === "true";
  const setOpen = (open) => {
    menu.dataset.open = String(open);
    trigger.setAttribute("aria-expanded", String(open));
  };
  trigger.addEventListener("click", () => {
    const open = !isOpen();
    setOpen(open);
    if (open) group.querySelector('[aria-checked="true"]')?.focus({ preventScroll: true });
  });
  document.addEventListener("click", (event) => { if (isOpen() && !menu.contains(event.target)) setOpen(false); });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && isOpen()) { setOpen(false); trigger.focus(); }
  });

  group.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-theme-choice]");
    if (!btn) return;
    choose(btn.dataset.themeChoice);
    setOpen(false);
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

  // Menu du compte (<details>) : se ferme au clic en dehors et à Échap, comme le sous-menu des thèmes.
  const account = document.getElementById("account-menu");
  if (account) {
    document.addEventListener("click", (event) => { if (account.open && !account.contains(event.target)) account.open = false; });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && account.open) { account.open = false; account.querySelector("summary")?.focus(); }
    });
  }
}
