export function saveTheme(value: string) {
  if (value) {
    localStorage.theme = value;
    document.documentElement.dataset.theme = value;
  } else {
    localStorage.removeItem("theme");
    delete document.documentElement.dataset.theme;
  }
}
