// Converts cookies (chrome.cookies / browser.cookies API) to the Netscape "cookies.txt" format.
export function toNetscape(cookies) {
  const lines = ["# Netscape HTTP Cookie File"];
  for (const c of cookies) {
    if (!c.domain || /[\t\r\n]/.test(c.name + c.value + c.path + c.domain))
      continue; // never a corrupted line
    const domain = (c.httpOnly ? "#HttpOnly_" : "") + c.domain;
    const expires =
      c.session || !c.expirationDate ? 0 : Math.floor(c.expirationDate);
    lines.push(
      [
        domain,
        c.domain.startsWith(".") ? "TRUE" : "FALSE",
        c.path || "/",
        c.secure ? "TRUE" : "FALSE",
        expires,
        c.name,
        c.value,
      ].join("\t"),
    );
  }
  return lines.join("\n") + "\n";
}

// HTTPS required, except to the local machine or with the user's explicit consent.
export function checkServerUrl(raw, allowInsecure) {
  let url;
  try {
    url = new URL(raw);
  } catch {
    throw new Error(
      "Adresse du serveur invalide (exemple : https://mon-serveur:8100).",
    );
  }
  if (!["http:", "https:"].includes(url.protocol))
    throw new Error("L'adresse doit commencer par https:// ou http://.");
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if (url.protocol === "http:" && !local && !allowInsecure) {
    throw new Error(
      "Connexion non chiffrée : vos cookies de session circuleraient en clair. Utilisez HTTPS, ou cochez l'accord pour un réseau de confiance.",
    );
  }
  return url.origin;
}
