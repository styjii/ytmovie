// Construction DOM sûre : tout texte passe par textContent (jamais innerHTML).
export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "text") el.textContent = value;
    else if (key.startsWith("on") && typeof value === "function") el.addEventListener(key.slice(2), value);
    else if (key in el && key !== "list") el[key] = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

export const $ = (selector, root = document) => root.querySelector(selector);
export const clear = (el) => el.replaceChildren();

const MAX_TOASTS = 4;

// Un message d'erreur reste affiché jusqu'à ce que l'utilisateur le ferme : il ne doit pas
// disparaître avant d'avoir été lu. Les autres messages s'effacent seuls.
export function toast(message, kind = "info", ms = 6000) {
  const box = document.getElementById("toasts");
  const item = h("div", { class: "toast", "data-kind": kind, role: kind === "error" ? "alert" : "status" },
    h("span", { class: "toast__text", text: message }));
  if (kind === "error") {
    item.append(h("button", { type: "button", class: "toast__close", "aria-label": "Fermer ce message", text: "×", onclick: () => item.remove() }));
  } else {
    setTimeout(() => item.remove(), ms);
  }
  box.append(item);
  while (box.children.length > MAX_TOASTS) box.firstElementChild.remove();
}

// Affiche une erreur : la phrase lisible, puis (repliés) le code et le texte technique d'origine.
export function fillError(box, { message, code, status, detail } = {}) {
  const technical = [code ? `Code : ${code}` : "", status ? `Statut HTTP : ${status}` : ""].filter(Boolean).join("   ");
  box.replaceChildren(h("p", { class: "error-box__message", text: message || "Erreur inconnue." }));
  if (technical || detail) {
    box.append(h("details", { class: "error-box__more" },
      h("summary", { text: "Détails techniques" }),
      technical ? h("p", { class: "error-box__meta", text: technical }) : null,
      detail ? h("pre", { class: "error-box__detail", text: detail }) : null));
  }
}

// Erreur quelconque (ApiError ou exception JavaScript) -> contenu pour `fillError`.
export function describeError(error, fallback = "Erreur inattendue.") {
  if (error && typeof error === "object" && "message" in error && ("code" in error || "detail" in error)) return error;
  return { message: fallback, code: "client_error", detail: `${error?.name || "Erreur"}: ${error?.message || error}` };
}
