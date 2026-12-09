// Appliqué avant l'affichage de la page, pour éviter un flash de thème.
(function () {
  var theme = "dark";
  try {
    var saved = localStorage.getItem("ytmovie-theme");
    if (saved === "dark" || saved === "light" || saved === "nord") {
      theme = saved;
    } else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches) {
      theme = "light";
    }
  } catch (e) {
    /* stockage indisponible : thème par défaut */
  }
  document.documentElement.setAttribute("data-theme", theme);
})();
