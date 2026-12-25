// Longueur d'un nom de fichier, comptée comme le système de fichiers du serveur :
// en octets UTF-8 (Linux, macOS) ou en unités UTF-16 (Windows). Le serveur reste
// l'autorité : il revalide et raccourcit de la même façon.
const encoder = new TextEncoder();

export function measure(text, unit = "bytes") {
  return unit === "utf16" ? text.length : encoder.encode(text).length;
}

// Coupe le texte pour qu'il tienne dans `limit`, sans jamais couper un caractère en deux.
export function fit(text, limit, unit = "bytes") {
  if (!Number.isFinite(limit) || measure(text, unit) <= limit) return text;
  let kept = "";
  let used = 0;
  for (const char of text) { // itère par caractère (point de code), pas par unité UTF-16
    const width = measure(char, unit);
    if (used + width > limit) break;
    kept += char;
    used += width;
  }
  return kept.replace(/(?: |\.|\u200d|\ufe0f)+$/u, "");
}

export const unitLabel = (unit) => (unit === "utf16" ? "unités" : "octets");
