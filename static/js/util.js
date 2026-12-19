// Utilidades comunes: texto, números, peticiones, ventanas y avisos.

export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const fmt = (n, d = 2) => (n === null || n === undefined || Number.isNaN(n)
  ? "—" : Number(n).toLocaleString("es-ES", { minimumFractionDigits: d, maximumFractionDigits: d, useGrouping: "always" }).replace("-", "−"));
export const int = (n) => fmt(n, 0);
export const fmtP = (p) => (p === null || p === undefined ? "—" : p < 0.001 ? "< 0,001" : fmt(p, 3));
export const plural = (n, one, many) => `${int(n)} ${n === 1 ? one : many}`;
// Los decimales enteros ("1.0") y los huecos ("nan") se muestran como los leería una persona.
export const shown = (v) => (v === "nan" ? "(sin dato)" : String(v).replace(/^(-?\d+)\.0+$/, "$1"));

function errorText(detail) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return "Falta algún dato o no es válido. Revisa lo que has elegido.";
  return "Ha ocurrido un error inesperado.";
}

export async function api(method, url, body) {
  const options = { method };
  if (body instanceof FormData) options.body = body;
  else if (body !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(url, options);
  } catch (_e) {
    throw new Error("No hay conexión con la aplicación. Comprueba que sigue abierta.");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(errorText(data.detail));
  return data;
}

// ---------- Aviso dentro de la página ----------
const ICONS = { warning: "!", info: "i", ok: "✓", error: "!" };
export const noticeHtml = (it, side = "") => `<div class="notice notice--${it.severity}"><span class="notice__icon" aria-hidden="true">${ICONS[it.severity]}</span>
    <div><strong>${esc(it.title)}</strong>${it.detail ? `<p>${esc(it.detail)}</p>` : ""}${it.how ? `<p>${esc(it.how)}</p>` : ""}</div>
    ${side ? `<div class="notice__side">${side}</div>` : ""}</div>`;

// ---------- Ventana ----------
const dialog = $("#dialog");
export function openDialog({ title, body, foot = "", wide = false, onSubmit }) {
  dialog.className = wide ? "wide" : "";
  dialog.innerHTML = `<form method="dialog">
    <div class="dlg__head"><h2>${esc(title)}</h2><button type="button" class="btn btn--quiet btn--icon" data-close aria-label="Cerrar">✕</button></div>
    <div class="dlg__body">${body}<p class="dlg__error" role="alert" hidden></p></div>
    ${foot ? `<div class="dlg__foot"><button type="button" class="btn" data-close>Cancelar</button><button class="btn btn--main">${esc(foot)}</button></div>` : ""}
  </form>`;
  $$("[data-close]", dialog).forEach((b) => b.addEventListener("click", () => dialog.close()));
  $("form", dialog).addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!onSubmit) return dialog.close();
    try {
      await onSubmit(dialog);
      dialog.close();
    } catch (err) {
      const box = $(".dlg__error", dialog);
      box.hidden = false;
      box.textContent = err.message;
    }
  });
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
}
export const closeDialog = () => dialog.close();
dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });

// ---------- Aviso breve ----------
const toastBox = $("#toast");
let toastTimer;
export function toast(text, action) {
  clearTimeout(toastTimer);
  toastBox.innerHTML = `<span>${esc(text)}</span>${action ? `<button type="button">${esc(action.label)}</button>` : ""}`;
  if (action) $("button", toastBox).addEventListener("click", () => { toastBox.hidden = true; action.run(); });
  toastBox.hidden = false;
  toastTimer = setTimeout(() => { toastBox.hidden = true; }, action ? 9000 : 6000);
}

// ---------- Etiqueta al pasar el ratón: cualquier elemento con data-tip ----------
const tip = $("#tip");
document.addEventListener("pointermove", (e) => {
  const target = e.target.closest?.("[data-tip]");
  tip.hidden = !target;
  if (!target) return;
  tip.textContent = target.dataset.tip;
  tip.style.left = `${Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8)}px`;
  tip.style.top = `${Math.min(e.clientY + 16, innerHeight - tip.offsetHeight - 8)}px`;
});

export function download(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// «**así**» -> negrita, escapando todo lo demás.
export const rich = (text) => esc(text).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
