// Estado, navegación y acciones generales.
// El servidor guarda la verdad de cada experimento; aquí solo hay una copia
// para pintar y el borrador del diseño hasta que se confirma.
import { art } from "./art.js";
import { loadColors, pickColor, resetColors, savePng, savePngCharts, saveSvg, tableMarkup } from "./charts.js";
import { changed, designActs, designChanges, designPage, enterDesign, uploadDesign } from "./design.js";
import { openHelp } from "./help.js";
import { checkActs, checkChanges, checkPage, effectCells, enterCheck, enterResults, resultActs, resultChanges, resultsPage } from "./results.js";
import { $, $$, api, closeDialog, download, esc, fmt, int, openDialog, plural, shown, toast } from "./util.js";

export const S = {
  sid: null, filename: "", nRows: 0, nCols: 0, columns: [], history: [],
  exps: {}, order: [], active: null, step: "data", values: {}, overview: null,
  label(name) {
    const c = this.columns.find((k) => k.name === name);
    return c && c.label !== c.name ? `${c.label} (${c.name})` : name;
  },
};
export const active = () => S.exps[S.active] || null;
export const base = (x) => `/api/experiments/${S.sid}/${x.info.id}`;
export const optionList = (pairs, selected) => pairs.map(([v, t]) => `<option value="${esc(v)}"${v === selected ? " selected" : ""}>${esc(t)}</option>`).join("");
export const columnOptions = (selected, none) => optionList([["", none], ...S.columns.map((c) => [c.name, S.label(c.name)])], selected || "");

// ---------- Sincronizar con el servidor ----------
export async function hydrate(id) {
  const s = await api("GET", `/api/experiments/${S.sid}/${id}/state`);
  const old = S.exps[id];
  // Se conservan las preferencias de la vista; los cálculos se rehacen.
  const keep = old ? { tab: old.tab, off: old.off, baselines: old.baselines, method: old.method, outcomes: old.outcomes, many: old.many, multi: old.multi, multiGroup: old.multiGroup } : {};
  S.exps[id] = { ...keep, info: s.experiment, draft: s.mapping, summary: s.summary, issues: s.issues, design: s.design ?? null };
  if (old?.draft?.outcome_column !== s.mapping?.outcome_column) { S.exps[id].outcomes = undefined; S.exps[id].many = undefined; }
}

async function loadSession(p) {
  Object.assign(S, { sid: p.session_id, filename: p.filename, nRows: p.n_rows, nCols: p.n_cols, columns: p.columns, history: p.history, overview: null, values: {} });
  const ids = p.experiments.map((e) => e.id);
  for (const id of S.order) if (!ids.includes(id)) delete S.exps[id];
  S.order = ids;
  await Promise.all(ids.map(hydrate));
  if (!S.exps[S.active]) S.active = ids[0] || null;
}
// Tras un cambio: historial, columnas y lista de experimentos al día.
export async function refresh() {
  const p = await api("GET", `/api/session/${S.sid}`);
  S.history = p.history;
  if (p.columns.length !== S.columns.length) S.overview = null;
  S.columns = p.columns;
}

export async function setStep(step) {
  S.step = step;
  scrollTo(0, 0);
  render();
  const x = active();
  if (step === "data" && !S.overview) S.overview = (await api("GET", `/api/columns/${S.sid}/overview`)).columns;
  if (step === "design") await enterDesign(x);
  if (step === "check") await enterCheck(x);
  if (step === "results") await enterResults(x);
  if (S.step === step) render();
}

// ---------- Páginas generales ----------
const SAMPLES = [["conjoint", "Elección: un café"], ["vignette", "Viñeta: un anuncio"], ["conjoint_design", "Elección con el diseño en otro archivo: un viaje"]];
function homePage() {
  return `<div class="home"><h1>¿Qué hace que se elija un perfil u otro?</h1>
    <p>Sube los datos de tu experimento. La aplicación reconoce el diseño, comprueba los datos y calcula los efectos.</p>
    <label class="drop" data-drop="data">${art.file}<span><strong>Elige tu archivo o arrástralo aquí</strong><span class="muted">Excel, CSV, SPSS o Stata, hasta 50 MB. No sale de tu ordenador.</span></span><input class="sr" type="file" data-chg="data-file" accept=".xlsx,.xls,.csv,.dta,.sav"></label>
    <p class="muted" style="margin-top:14px">¿Ya tenías algo empezado? <label class="link">Abrir un proyecto guardado<input class="sr" type="file" data-chg="project-file" accept=".cojoint"></label></p>
    <div class="samples"><h2>¿Quieres probar antes?</h2><p class="muted">Abre un ejemplo ya preparado. Los datos son inventados.</p><div class="row">${SAMPLES.map(([kind, title]) => `<button type="button" class="btn" data-act="sample" data-v="${kind}">${title}</button>`).join("")}</div></div>
    <p id="homeStatus" class="muted" role="status"></p>
    <div class="home__kinds"><div>${art.choice}<h3>Elección entre perfiles</h3><p class="muted">Cada persona compara perfiles y elige uno. También se llama conjoint.</p></div>
      <div>${art.vignette}<h3>Viñeta</h3><p class="muted">Cada persona ve un solo texto, foto o perfil y lo valora.</p></div>
      <div>${art.effects}<h3>Efectos claros</h3><p class="muted">Cuánto pesa cada característica, con su explicación y listo para descargar.</p></div></div></div>`;
}

function newPage() {
  const n = (S.draftNew ??= { shape: null, where: null });
  const opt = (key, v, picture, title, text) => `<button type="button" data-act="pick" data-key="${key}" data-v="${v}" aria-pressed="${n[key] === v}">${picture}<strong>${title}</strong><small>${text}</small></button>`;
  const ready = n.shape === "vignette" || (n.shape === "choice" && n.where);
  return `<div class="page-head"><div><h1>Nuevo experimento</h1><p class="muted">Dos preguntas para saber cómo analizarlo.</p></div></div>
    <h2>¿Qué hacía cada persona?</h2><div class="pick">
      ${opt("shape", "choice", art.choice, "Elegía entre varios perfiles", "Veía dos o más a la vez y se quedaba con uno.")}
      ${opt("shape", "vignette", art.vignette, "Valoraba uno solo", "Veía un texto, una foto o un perfil y respondía preguntas.")}</div>
    ${n.shape === "choice" ? `<h2>¿Dónde están las características de los perfiles?</h2><div class="pick">
      ${opt("where", "same", art.oneFile, "En este mismo archivo", "Hay columnas con lo que se veía en cada perfil.")}
      ${opt("where", "other", art.twoFiles, "En otro archivo", "Aquí solo está la respuesta y la versión que vio cada persona.")}</div>` : ""}
    ${ready ? `<div class="row"><label class="field"><span>Nombre del experimento</span><input type="text" id="newName" value="Experimento ${S.order.length + 1}"></label><button type="button" class="btn btn--main" data-act="create">Crear y buscar el diseño</button></div>` : ""}
    ${S.order.length ? "" : `<p class="muted" style="margin-top:26px">¿Tienes una configuración guardada de este mismo archivo? <label class="link">Cargarla<input class="sr" type="file" data-chg="config-file" accept=".json"></label></p>`}`;
}

function dataPage() {
  if (!S.overview) return `<p class="busy">Leyendo las variables…</p>`;
  const q = (S.search || "").toLowerCase();
  const detail = (c) => (c.range ? `De ${shown(c.range[0])} a ${shown(c.range[1])}, media ${fmt(c.mean, 2)}` : c.top.map((t) => `${shown(t.value)} (${int(t.n)})`).join(", ") + (c.n_levels > 3 ? "…" : ""));
  return `<div class="page-head"><div><h1>Datos</h1><p class="muted">${esc(S.filename)} · ${plural(S.nRows, "fila", "filas")} · ${plural(S.columns.length, "variable", "variables")}</p></div>
      <div class="row"><label class="btn">Añadir de otro archivo<input class="sr" type="file" data-chg="other-file" accept=".xlsx,.xls,.csv,.dta,.sav"></label><button type="button" class="btn" data-act="recode">Crear variable</button>${S.order.length ? "" : `<button type="button" class="btn btn--main" data-act="new">Configurar el experimento</button>`}</div></div>
    <label class="field" style="max-width:340px;margin-bottom:12px"><span>Buscar variable</span><input type="search" data-input="search" value="${esc(S.search || "")}"></label>
    <div class="card scroll scroll--tall" style="padding:0 12px"><table><thead><tr><th>Variable</th><th class="left">Tipo</th><th class="left">Contenido</th><th>Sin dato</th></tr></thead><tbody>${S.overview.map((c) => {
      const text = `${c.name} ${c.label}`.toLowerCase();
      return `<tr data-search="${esc(text)}"${text.includes(q) ? "" : " hidden"}><td><strong>${esc(c.label)}</strong>${c.label !== c.name ? `<br><span class="muted">${esc(c.name)}</span>` : ""}</td><td class="left">${c.kind}</td><td class="left">${esc(detail(c))}</td><td>${c.n_missing ? `${int(c.n_missing)} (${fmt(100 * c.n_missing / S.nRows, 0)}%)` : "—"}</td></tr>`;
    }).join("")}</tbody></table></div>`;
}

// ---------- Marco: cabecera y menú de pasos ----------
const STEPS = [["design", "Diseño"], ["check", "Comprobar"], ["results", "Resultados"]];
function sideHtml() {
  const stepBtn = (step, n, label, { current, done, disabled }) => `<button type="button" class="step${done ? " is-done" : ""}" data-act="goto-step" data-step="${step}"${current ? ' aria-current="step"' : ""}${disabled ? " disabled" : ""}><span class="step__n">${done && !current ? "✓" : n}</span>${label}</button>`;
  const exps = S.order.map((id) => {
    const x = S.exps[id];
    const on = id === S.active && S.step !== "new";
    const steps = on ? STEPS.map(([step, label], i) => stepBtn(step, i + 2, label, { current: S.step === step, done: !!x.summary && (step !== "results" || !!x.effects), disabled: step !== "design" && !x.summary })).join("") : "";
    return `<div class="exp${on ? " is-active" : ""}"><div class="exp__head"><button type="button" class="exp__name" data-act="open-exp" data-id="${id}" title="${esc(x.info.name)}">${x.info.kind === "vignette" ? art.miniVignette : art.miniChoice}<span>${esc(x.info.name)}</span></button>
      <details class="menu menu--left"><summary class="btn btn--quiet btn--sm btn--icon" aria-label="Opciones de ${esc(x.info.name)}">⋯</summary><div class="menu__panel">
        <button type="button" class="menu__item" data-act="rename" data-id="${id}">Cambiar nombre</button><button type="button" class="menu__item" data-act="duplicate" data-id="${id}">Duplicar</button><button type="button" class="menu__item" data-act="delete" data-id="${id}">Eliminar</button></div></details></div>${steps}</div>`;
  }).join("");
  return `<nav class="side" aria-label="Pasos">${stepBtn("data", 1, "Datos", { current: S.step === "data", done: S.order.length > 0 })}
    <div class="side__title">Experimentos</div>${exps}
    <button type="button" class="step" data-act="new"${S.step === "new" ? ' aria-current="step"' : ""}><span class="step__n">+</span>Nuevo experimento</button></nav>`;
}

function topHtml() {
  const theme = `<button type="button" class="btn btn--quiet btn--icon" data-act="theme" aria-label="Cambiar entre claro y oscuro" title="Claro / oscuro">◐</button>`;
  const help = `<button type="button" class="btn btn--quiet" data-act="help">Ayuda</button>`;
  if (!S.sid) return help + theme;
  const x = active();
  const here = S.step === "results" && x;
  const chart = here && $(".chart");
  const table = here && (x.tab === "tables" ? x.tables : x.effects?.results.length);
  const item = (what, title, small, on = true) => `<button type="button" class="menu__item" data-act="download" data-v="${what}"${on ? "" : " disabled"}>${title}${small ? `<small>${small}</small>` : ""}</button>`;
  return `<button type="button" class="btn btn--quiet" data-act="history"${S.history.length ? "" : " disabled"}>Historial</button>
    <details class="menu"><summary class="btn">Descargar</summary><div class="menu__panel">
      <div class="menu__group">Gráfico${here ? "" : " (en Resultados)"}</div>${item("png", "Imagen (.png)", "", chart)}${item("svg", "Vectorial (.svg)", "", chart)}
      <div class="menu__group">Tablas${here ? "" : " (en Resultados)"}</div>${item("table-xlsx", "Excel (.xlsx)", "", table)}${item("table-csv", "CSV (.csv)", "", table)}${item("table-png", "Imagen (.png)", "", table && x.tab !== "tables")}
      <div class="menu__group">Datos preparados${x?.summary ? ` de «${esc(x.info.name)}»` : ""}</div>${[["xlsx", "Excel (.xlsx)"], ["sav", "SPSS (.sav)"], ["dta", "Stata (.dta)"], ["csv", "CSV (.csv)"]].map(([f, t]) => item(`data-${f}`, t, "", !!x?.summary)).join("")}
      <div class="menu__group">Seguir otro día</div>${item("project", "Proyecto completo (.cojoint)", "Incluye tus datos: guárdalo en un lugar seguro")}${item("config", "Solo la configuración (.json)", "Sin datos")}</div></details>
    <button type="button" class="btn btn--quiet" data-act="close">Cerrar archivo</button>${help}${theme}`;
}

export function render() {
  const x = active();
  if (!S.sid) $("#root").innerHTML = homePage();
  else {
    const page = S.step === "data" ? dataPage() : S.step === "new" || !x ? newPage() : S.step === "design" ? designPage(x) : S.step === "check" ? checkPage(x) : resultsPage(x);
    const tall = new Map($$(".scroll--tall").map((n, i) => [i, n.scrollTop]));
    const samePage = $("#root").dataset.page === `${S.active}/${S.step}`;
    $("#root").innerHTML = `<div class="layout">${sideHtml()}<div class="main">${page}</div></div>`;
    if (samePage) $$(".scroll--tall").forEach((n, i) => { n.scrollTop = tall.get(i) || 0; });
    $("#root").dataset.page = `${S.active}/${S.step}`;
  }
  $("#fileMeta").textContent = S.sid ? `${S.filename} · ${plural(S.nRows, "fila", "filas")}` : "Experimentos de elección y de viñeta";
  $("#topActions").innerHTML = topHtml();
}

// ---------- Entrada de archivos ----------
function reportText(r) {
  const out = [];
  if (r.restored.length) out.push(`Recuperado: ${r.restored.join(", ")}.`);
  if (r.pending_design.length) out.push(`Falta volver a subir el fichero de diseño de: ${r.pending_design.join(", ")}.`);
  if (r.failed.length) out.push(`No se ha podido recuperar: ${r.failed.join(" ")}`);
  return out.join("\n");
}
async function openFile(url, file) {
  $("#homeStatus").textContent = "Leyendo el archivo…";
  const form = new FormData();
  form.append("file", file);
  try {
    const p = await api("POST", url, form);
    await loadSession(p);
    if (p.report) toast(reportText(p.report));
    await setStep(S.active ? (active().summary ? "results" : "design") : "new");
  } catch (err) {
    if ($("#homeStatus")) $("#homeStatus").textContent = "";
    throw err;
  }
}
async function loadConfig(file) {
  let config;
  try { config = JSON.parse(await file.text()); } catch (_e) { throw new Error("Este archivo no es una configuración válida."); }
  if (!Array.isArray(config.experiments)) throw new Error("Este archivo no es una configuración de Cojoint Analyzer.");
  const p = await api("POST", `/api/session/${S.sid}/config`, { experiments: config.experiments, recodes: config.recodes || [] });
  await loadSession(p);
  toast(reportText(p.report));
  await setStep(S.active ? "design" : "new");
}

async function undo(entry) {
  const p = await api("POST", `/api/session/${S.sid}/undo${entry ? `?entry_id=${entry}` : ""}`);
  await loadSession(p);
  let step = S.step;
  if (!active()) step = "new";
  else if (step === "new") step = active().summary ? "results" : "design";
  else if (["check", "results"].includes(step) && !active().summary) step = "design";
  await setStep(step);
  toast(`Deshecho: ${p.undone}.`);
}
// El botón deshace ese cambio concreto, aunque después haya habido otros.
export const undoLast = () => { const id = S.history[0]?.id; return { label: "Deshacer", run: () => guard(() => undo(id)) }; };

// ---------- Descargas ----------
const stem = () => S.filename.replace(/\.[^.]+$/, "") || "cojoint";
function exportRows(x) {
  if (x.tab === "tables") {
    return $$("table[data-export]").flatMap((t) => {
      const heads = $$("thead th", t).map((h) => h.textContent);
      const name = t.closest(".card")?.querySelector("h2")?.textContent || "Respuesta múltiple";
      return $$("tbody tr", t).map((tr) => ({ Tabla: name, ...Object.fromEntries([...tr.children].map((c, i) => [heads[i] || `Columna ${i + 1}`, c.textContent])) }));
    });
  }
  // Los números van como números, en la unidad original del modelo.
  return x.effects.results.flatMap((r) => r.plot_rows.map((row) => {
    const c = r.coefficients.find((k) => k.attribute === row.attribute && k.level === row.level);
    return {
      ...(r.scale === "outcome" || r.scale === "share" ? { Resultado: r.outcome_label } : {}), ...(r.scale === "share" ? { "Respuesta que cuenta": r.outcome_coding.positive } : {}), Atributo: row.attribute_label, Nivel: row.level,
      Referencia: !c ? "(es la referencia)" : c.continuous ? "(atributo numérico)" : c.baseline, [r.scale === "logodds" ? "Log-odds" : "AMCE"]: row.estimate,
      ...(r.scale === "logodds" ? { OR: row.odds_ratio ?? 1 } : {}),
      "Error estándar": c?.std_err ?? null, "IC 95% inferior": row.ci_low, "IC 95% superior": row.ci_high, p: row.p_value,
      ...(r.weight ? { "Ponderado con": r.weight.label } : {}),
    };
  }));
}
const go = (url) => { const a = Object.assign(document.createElement("a"), { href: url, download: "" }); document.body.append(a); a.click(); a.remove(); };
async function doDownload(what) {
  const x = active();
  const name = x ? `${stem()}_${x.info.name}_${x.tab === "tables" ? "descriptivos" : "efectos"}`.replace(/[\\/:*?"<>|]+/g, "-") : stem();
  if (what === "project") return go(`/api/session/${S.sid}/project`);
  if (what === "config") return download(new Blob([JSON.stringify(await api("GET", `/api/session/${S.sid}/config`), null, 2)], { type: "application/json" }), `${stem()}_configuracion.json`);
  if (what.startsWith("data-")) return go(`/api/${x.info.kind === "vignette" ? "vignette" : "reshape"}/${S.sid}/${x.info.id}/download?format=${what.slice(5)}`);
  if (what === "png") return savePngCharts($$(".main .chart"), name);
  if (what === "svg") return saveSvg($$(".main .chart"), name);
  if (what === "table-png") {
    for (const r of x.effects.results) {
      const t = effectCells(r);
      await savePng(tableMarkup(t.headers, t.rows), `${name}_tabla${x.effects.results.length > 1 ? `_${r.outcome_label}` : ""}`);
    }
    return undefined;
  }
  const format = what.slice(6);
  const res = await fetch("/api/export/table", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ rows: exportRows(x), filename: name, format }) });
  if (!res.ok) throw new Error("No se ha podido crear la tabla.");
  return download(await res.blob(), `${name}.${format}`);
}

function recodeDialog() {
  openDialog({
    title: "Crear variable", foot: "Crear",
    body: `<p class="muted">Divide una escala en dos grupos. Por ejemplo, «buena» si la puntuación es 8 o más.</p>
      <label class="field"><span>A partir de</span><select id="rcFrom">${columnOptions("", "Elige una variable")}</select></label>
      <div class="row"><label class="field"><span>Condición</span><select id="rcOp" style="min-width:150px">${optionList([[">=", "es mayor o igual que"], [">", "es mayor que"], ["<=", "es menor o igual que"], ["<", "es menor que"], ["==", "es igual a"]], ">=")}</select></label>
      <label class="field"><span>Valor</span><input type="number" id="rcValue" step="any" style="width:110px" required></label></div>
      <div class="row"><label class="field"><span>Si se cumple</span><input type="text" id="rcYes" value="Sí"></label><label class="field"><span>Si no</span><input type="text" id="rcNo" value="No"></label></div>
      <label class="field"><span>Nombre de la variable nueva</span><input type="text" id="rcName" required></label>`,
    onSubmit: async (d) => {
      const v = (id) => $(`#${id}`, d).value.trim();
      if (!v("rcFrom")) throw new Error("Elige la variable de partida.");
      if (v("rcValue") === "") throw new Error("Escribe un valor.");
      if (!v("rcName")) throw new Error("Escribe un nombre.");
      await api("POST", `/api/columns/${S.sid}/recode`, { source_column: v("rcFrom"), new_column: v("rcName"), new_label: v("rcName"), operator: v("rcOp"), threshold: Number(v("rcValue")), true_label: v("rcYes") || "Sí", false_label: v("rcNo") || "No" });
      await refresh();
      for (const x of Object.values(S.exps)) x.extra = null;
      await setStep("data");
      toast("Variable creada.");
    },
  });
}

// Trae variables de otro archivo, emparejando a cada persona por su identificador.
async function otherFileDialog(x, file, forWeight) {
  const send = () => { const form = new FormData(); form.append("file", file); return form; };
  const other = await api("POST", `/api/columns/${S.sid}/other-file`, send());
  const there = other.columns.map((c) => [c.name, c.label !== c.name ? `${c.label} (${c.name})` : c.name]);
  openDialog({
    title: "Añadir de otro archivo", foot: "Añadir",
    body: `<p class="muted">«${esc(file.name)}» tiene ${plural(other.n_rows, "fila", "filas")}. Indica qué columna identifica a la misma persona en los dos archivos.</p>
      <div class="row"><label class="field"><span>En tus datos</span><select id="ofHere">${columnOptions(other.key_here, "Sin elegir")}</select></label>
      <label class="field"><span>En el otro archivo</span><select id="ofThere">${optionList([["", "Sin elegir"], ...there], other.key_there || "")}</select></label></div>
      <div class="field"><span>${forWeight ? "Columna del peso" : "Variables que quieres traer"}</span><div class="checks">${there.filter(([v]) => v !== other.key_there).map(([v, t]) => `<label class="check"><input type="${forWeight ? "radio" : "checkbox"}" name="ofCol" value="${esc(v)}">${esc(t)}</label>`).join("")}</div></div>`,
    onSubmit: async (d) => {
      const picked = $$("[name=ofCol]:checked", d).map((c) => c.value);
      if (!$("#ofHere", d).value || !$("#ofThere", d).value) throw new Error("Elige la columna que identifica a cada persona en los dos archivos.");
      if (!picked.length) throw new Error("Marca al menos una variable.");
      const form = send();
      form.append("key_here", $("#ofHere", d).value);
      form.append("key_there", $("#ofThere", d).value);
      form.append("columns", JSON.stringify(picked));
      const r = await api("POST", `/api/columns/${S.sid}/add`, form);
      await refresh();
      for (const e of Object.values(S.exps)) if (e.info.kind !== "conjoint_design") e.extra = null;
      if (forWeight) {
        if (!x.extra) await enterDesign(x);
        x.draft.weight_column = r.added[0];
        await changed(x);
      } else await setStep("data");
      toast(`Añadido. Coinciden ${int(r.n_matched)} de ${int(r.n_rows)} filas.`, undoLast());
    },
  });
}

// ---------- Acciones ----------
const acts = {
  ...designActs, ...checkActs, ...resultActs,
  "goto-step": (_x, el) => setStep(el.dataset.step),
  "open-exp": (_x, el) => { S.active = el.dataset.id; return setStep(active().summary ? (["check", "results", "design"].includes(S.step) ? S.step : "results") : "design"); },
  new: () => { S.draftNew = null; return setStep("new"); },
  pick: (_x, el) => { S.draftNew[el.dataset.key] = el.dataset.v; render(); },
  create: async () => {
    const n = S.draftNew;
    const kind = n.shape === "vignette" ? "vignette" : n.where === "other" ? "conjoint_design" : "conjoint";
    const e = await api("POST", `/api/experiments/${S.sid}`, { name: $("#newName").value.trim() || `Experimento ${S.order.length + 1}`, kind });
    await hydrate(e.id);
    S.order.push(e.id);
    S.active = e.id;
    S.draftNew = null;
    await refresh();
    await setStep("design");
  },
  rename: (_x, el) => {
    const t = S.exps[el.dataset.id];
    openDialog({
      title: "Cambiar nombre", foot: "Guardar", body: `<label class="field"><span>Nombre</span><input type="text" id="expName" value="${esc(t.info.name)}" required></label>`,
      onSubmit: async (d) => {
        const name = $("#expName", d).value.trim();
        if (!name) throw new Error("Escribe un nombre.");
        t.info = await api("PATCH", base(t), { name });
        await refresh();
        render();
      },
    });
  },
  duplicate: async (_x, el) => {
    const t = S.exps[el.dataset.id];
    const e = await api("POST", `${base(t)}/duplicate`, { name: `${t.info.name} (copia)` });
    await hydrate(e.id);
    S.order.push(e.id);
    S.active = e.id;
    await refresh();
    await setStep("design");
  },
  delete: async (_x, el) => {
    const t = S.exps[el.dataset.id];
    await api("DELETE", base(t));
    S.order = S.order.filter((id) => id !== t.info.id);
    delete S.exps[t.info.id];
    await refresh();
    if (S.active === t.info.id) { S.active = S.order[0] || null; await setStep(S.active ? "design" : "new"); } else render();
    toast(`«${t.info.name}» eliminado.`, undoLast());
  },
  sample: async (_x, el) => {
    await loadSession(await api("POST", `/api/sample/${el.dataset.v}`));
    await setStep("design");
  },
  recode: recodeDialog,
  help: () => openHelp({ data: 1, new: 0, design: 2, check: 3, results: 4 }[S.sid ? S.step : "new"]),
  history: () => {
    const rows = S.history.map((h) => `<li><span>${esc(h.label)}<time>${new Date(h.time * 1000).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" })}</time></span><button type="button" class="btn btn--sm" data-act="undo" data-v="${h.id}">Volver a antes</button></li>`).join("");
    openDialog({ title: "Historial", body: `<p class="muted">Los cambios, del último al primero. Al volver atrás se deshacen también los posteriores.</p><ul class="history">${rows}</ul>` });
  },
  undo: async (_x, el) => { closeDialog(); await undo(el.dataset.v); },
  download: (_x, el) => doDownload(el.dataset.v),
  color: (_x, el) => pickColor(el.dataset.v),
  "reset-colors": () => resetColors(),
  theme: () => {
    const now = document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    document.documentElement.dataset.theme = now === "dark" ? "light" : "dark";
    localStorage.setItem("cojoint-theme", document.documentElement.dataset.theme);
  },
  close: () => openDialog({
    title: "Cerrar el archivo", foot: "Cerrar sin guardar",
    body: `<p>Se borrarán los datos y los experimentos de esta sesión. Si quieres seguir otro día, descarga antes el proyecto completo desde «Descargar».</p>`,
    onSubmit: async () => { await api("DELETE", `/api/session/${S.sid}`); S.sid = null; location.reload(); },
  }),
};
const changes = {
  ...designChanges, ...checkChanges, ...resultChanges,
  "data-file": (_x, el) => (el.files[0] ? openFile("/api/upload", el.files[0]) : undefined),
  "project-file": (_x, el) => (el.files[0] ? openFile("/api/project/open", el.files[0]) : undefined),
  "other-file": (x, el) => (el.files[0] ? otherFileDialog(x, el.files[0], el.dataset.for === "weight") : undefined),
  "config-file": (_x, el) => (el.files[0] ? loadConfig(el.files[0]) : undefined),
};

async function guard(run) {
  document.body.style.cursor = "progress";
  try { await run(); } catch (err) { console.error(err); toast(err.message); } finally { document.body.style.cursor = ""; }
}
document.addEventListener("click", (e) => {
  $$("details.menu[open]").forEach((m) => { if (!m.contains(e.target) || e.target.closest(".menu__item")) m.open = false; });
  const el = e.target.closest("[data-act]");
  if (el && !el.disabled) guard(() => acts[el.dataset.act](active(), el));
});
document.addEventListener("change", (e) => {
  const el = e.target.closest("[data-chg]");
  if (el) guard(async () => { await changes[el.dataset.chg](active(), el); if (el.type === "file") el.value = ""; });
});
document.addEventListener("input", (e) => {
  if (e.target.dataset.input !== "search") return;
  const q = e.target.value.toLowerCase();
  if (S.step === "data") S.search = e.target.value; else active().search = e.target.value;
  $$("[data-search]").forEach((n) => { n.hidden = !n.dataset.search.includes(q); });
});
// Los apartados recuerdan si están abiertos aunque la página se vuelva a pintar.
document.addEventListener("toggle", (e) => {
  const key = e.target.dataset?.fold, x = active();
  if (key && x && e.target.isConnected) x.folds = { ...x.folds, [key]: e.target.open };
}, true);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $$("details.menu[open]").forEach((m) => { m.open = false; }); });
for (const type of ["dragover", "dragleave", "drop"]) {
  document.addEventListener(type, (e) => {
    const zone = e.target.closest?.("[data-drop]");
    e.preventDefault();
    zone?.classList.toggle("is-over", type === "dragover");
    const file = type === "drop" && zone && e.dataTransfer.files[0];
    if (file) guard(() => (zone.dataset.drop === "design" ? uploadDesign(file) : openFile(/\.cojoint$/i.test(file.name) ? "/api/project/open" : "/api/upload", file)));
  });
}
addEventListener("beforeunload", (e) => { if (S.sid && S.order.length) e.preventDefault(); });

const savedTheme = localStorage.getItem("cojoint-theme");
if (savedTheme) document.documentElement.dataset.theme = savedTheme;
loadColors();
render();
