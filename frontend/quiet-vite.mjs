// @react-router/dev 7 passe encore `envFile` à Vite, qui le signale comme obsolète.
// Seul ce message est masqué ; à supprimer lors du passage à React Router 8.
const warn = console.warn;
console.warn = (...args) => {
  if (!String(args[0]).includes("`envFile` option is deprecated")) warn(...args);
};
