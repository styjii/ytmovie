// @react-router/dev 7 still passes `envFile` to Vite, which reports it as deprecated.
// Only that message is hidden; remove when moving to React Router 8.
const warn = console.warn;
console.warn = (...args) => {
  if (!String(args[0]).includes("`envFile` option is deprecated")) warn(...args);
};
