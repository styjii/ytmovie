import js from "@eslint/js";
import globals from "globals";

export default [
  js.configs.recommended,
  { files: ["downloader/static/**/*.js"], languageOptions: { globals: globals.browser } },
  { files: ["downloader/static/downloader/js/theme-init.js"], languageOptions: { sourceType: "script" } },
  { files: ["downloader/extension/**/*.js"], languageOptions: { globals: { ...globals.browser, ...globals.webextensions } } },
  { files: ["downloader/tests/js/**/*.mjs", "eslint.config.js"], languageOptions: { globals: { ...globals.node, ...globals.browser } } },
];
