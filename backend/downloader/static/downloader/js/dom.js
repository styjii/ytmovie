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

// Liste de remarques (un <li> par note, texte ou { message }) ; la liste est masquée quand il n'y en a pas.
export function listNotes(list, notes) {
  list.replaceChildren(...notes.map((note) => h("li", { text: typeof note === "string" ? note : note.message })));
  list.hidden = notes.length === 0;
}

// Icône du jeu d'icônes inclus dans base.html (<symbol id="i-...">).
const SVG_NS = "http://www.w3.org/2000/svg";
export function icon(name) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

const MAX_TOASTS = 4;
const TOAST_ICONS = { info: "info", success: "check", error: "alert" };

function dismissToast(item) {
  if (item.classList.contains("is-leaving")) return;
  item.classList.add("is-leaving");
  setTimeout(() => item.remove(), 220);
}

// Un message d'erreur reste affiché jusqu'à ce que l'utilisateur le ferme : il ne doit pas
// disparaître avant d'avoir été lu. Les autres messages s'effacent seuls (le survol ou le
// focus suspend le compte à rebours) et peuvent aussi être fermés à la main.
export function toast(message, kind = "info", ms = 6000) {
  const box = document.getElementById("toasts");
  if (!box) return;
  const item = h("div", { class: "toast", "data-kind": kind, role: kind === "error" ? "alert" : "status" },
    h("span", { class: "toast__icon" }, icon(TOAST_ICONS[kind] || "info")),
    h("span", { class: "toast__text", text: message }),
    h("button", { type: "button", class: "toast__close", "aria-label": "Fermer ce message", onclick: () => dismissToast(item) }, icon("x")));
  if (kind !== "error") {
    item.style.setProperty("--ms", `${ms}ms`);
    item.append(h("span", { class: "toast__timer", "aria-hidden": "true" }));
    let remaining = ms, startedAt = Date.now(), timer = setTimeout(() => dismissToast(item), remaining);
    const pause = () => { clearTimeout(timer); remaining -= Date.now() - startedAt; item.classList.add("is-paused"); };
    const resume = () => { startedAt = Date.now(); timer = setTimeout(() => dismissToast(item), Math.max(remaining, 1000)); item.classList.remove("is-paused"); };
    item.addEventListener("mouseenter", pause);
    item.addEventListener("mouseleave", resume);
    item.addEventListener("focusin", pause);
    item.addEventListener("focusout", resume);
  }
  box.append(item);
  while (box.children.length > MAX_TOASTS) box.firstElementChild?.remove();
}

// Confirmation modale (remplace window.confirm) : renvoie une promesse « oui / non ».
export function confirmDialog({ title, message = "", confirmLabel = "Confirmer", cancelLabel = "Annuler", danger = false }) {
  return new Promise((resolve) => {
    const dialog = h("dialog", { class: "dialog", "aria-labelledby": "cd-title", "aria-describedby": "cd-message" },
      h("form", { method: "dialog", class: "dialog__body" },
        h("header", { class: "dialog__head" },
          h("span", { class: `dialog__icon${danger ? " dialog__icon--danger" : ""}`, "aria-hidden": "true" }, icon(danger ? "trash" : "info")),
          h("div", {}, h("h2", { id: "cd-title", text: title }), message ? h("p", { class: "dialog__video", id: "cd-message", text: message }) : null)),
        h("div", { class: "dialog__actions" },
          h("button", { type: "submit", value: "cancel", class: "btn btn--ghost", text: cancelLabel }),
          h("button", { type: "submit", value: "ok", class: `btn ${danger ? "btn--danger" : "btn--primary"}`, text: confirmLabel }))));
    dialog.addEventListener("close", () => { const ok = dialog.returnValue === "ok"; dialog.remove(); resolve(ok); });
    dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close("cancel"); });
    document.body.append(dialog);
    dialog.showModal();
  });
}

// Affiche une erreur : la phrase lisible, puis (repliés) le code et le texte technique d'origine.
/** @param {HTMLElement} box @param {ErrorInfo} [error] */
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
/** @param {any} error @returns {ErrorInfo} */
export function describeError(error, fallback = "Erreur inattendue.") {
  if (error && typeof error === "object" && "message" in error && ("code" in error || "detail" in error)) return error;
  return { message: fallback, code: "client_error", detail: `${error?.name || "Erreur"}: ${error?.message || error}` };
}
