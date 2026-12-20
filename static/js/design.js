// Paso «Diseño»: enseña lo detectado con un ejemplo real y deja corregirlo.
import { art } from "./art.js";
import { $, $$, api, esc, fmt, int, noticeHtml, openDialog, plural, shown, toast } from "./util.js";
import { S, active, base, columnOptions, hydrate, optionList, refresh, render, setStep } from "./app.js";

const ID_NAMES = ["id", "id_encuesta", "caseid", "case_id", "respondent", "respondent_id", "folio", "idnum", "uuid"];
const isChoice = (x) => x.info.kind !== "vignette";

// ---------- Carga de la sugerencia inicial ----------
export async function loadSuggestion(x) {
  const id = x.info.id;
  if (x.info.kind === "conjoint") {
    const s = await api("GET", `/api/mapping/${S.sid}/${id}/suggest`);
    x.extra = { tasks: s.candidate_tasks, profiles: s.candidate_profiles, unused: s.unmatched_columns };
    x.draft ??= {
      respondent_id: s.respondent_id, tasks: s.tasks, profiles: s.profiles.length ? s.profiles : ["A", "B"],
      attributes: s.attributes, choice_columns: s.choice_columns, choice_value_map: s.choice_value_map,
    };
  } else if (x.info.kind === "vignette") {
    const s = await api("GET", `/api/vignette/${S.sid}/${id}/suggest`);
    x.extra = { outcomes: s.candidate_outcome_columns, attributes: s.candidate_attribute_columns };
    x.draft ??= {
      respondent_id: S.columns.find((c) => ID_NAMES.includes(c.name.toLowerCase()))?.name ?? null,
      outcome_column: null, outcome_label: "", attributes: [],
    };
  } else {
    x.extra = {};
    x.draft ??= { respondent_id: S.columns.find((c) => ID_NAMES.includes(c.name.toLowerCase()))?.name ?? null, tasks: [], profiles: [], attributes: [], join_keys: [], choice_columns: {}, choice_value_map: {} };
  }
}

const ready = (x) => {
  const d = x.draft;
  return d.attributes.length > 0 && (x.info.kind === "vignette" || (d.tasks.length > 0 && Object.keys(d.choice_columns).length > 0));
};

// Cada cambio en el diseño refresca el ejemplo; se descarta la respuesta si llega tarde.
let glimpseTurn = 0;
async function loadGlimpse(x) {
  const turn = ++glimpseTurn;
  const g = x.draft.attributes.length && (x.info.kind === "vignette" || x.draft.tasks.length)
    ? await api("POST", `${base(x)}/glimpse`, x.draft) : { attributes: [], examples: [], choices: [], n_people: 0, notices: [], weight: null };
  if (turn !== glimpseTurn) return;
  x.glimpse = g;
  x.example = 0;
}
export async function changed(x) {
  x.dirty = true;
  await loadGlimpse(x);
  render();
}

// ---------- Partes de la página ----------
function screenHtml(x) {
  const g = x.glimpse;
  const ex = g.examples[x.example || 0];
  if (!ex) return "";
  const head = isChoice(x)
    ? `<thead><tr><th></th>${ex.profiles.map((p) => `<th class="${p.chosen ? "is-chosen" : ""}">Perfil ${esc(shown(p.id))}${p.chosen ? '<span class="screen__pick">✓ Elegido</span>' : ""}</th>`).join("")}</tr></thead>` : "";
  const rows = g.attributes.map((a, i) => `<tr><th>${esc(a.label)}</th>${ex.profiles.map((p) => `<td class="${p.chosen ? "is-chosen" : ""}">${esc(p.values[i] || "—")}</td>`).join("")}</tr>`).join("");
  const title = isChoice(x) ? `Ejemplo real: tarea ${esc(shown(ex.title))}` : "Ejemplo real: una persona";
  return `<div class="screen">
    <div class="screen__bar"><span>${title}</span><span>
      <button type="button" class="btn btn--quiet btn--sm btn--icon" data-act="example" data-d="-1" aria-label="Ejemplo anterior">‹</button>
      <button type="button" class="btn btn--quiet btn--sm btn--icon" data-act="example" data-d="1" aria-label="Ejemplo siguiente">›</button></span></div>
    <div class="screen__scroll"><table>${head}<tbody>${rows}${ex.outcome !== null && ex.outcome !== undefined ? `<tr><th>Valoración</th><td class="is-chosen"><strong>${esc(ex.outcome)}</strong></td></tr>` : ""}</tbody></table></div></div>`;
}

function foundCard(x) {
  const d = x.draft;
  const ok = ready(x);
  if (!ok || !x.glimpse.examples.length) {
    if (x.info.kind === "vignette") return "";
    return `<section class="card"><h2>No hemos reconocido el diseño completo</h2>
      <p class="muted">${x.info.kind === "conjoint"
        ? "Las columnas del archivo no siguen la forma <code>tarea_perfil_atributo</code> (por ejemplo, <code>cj1_A_color</code>), o falta la columna de elección. Indícalo abajo."
        : "Completa los apartados de abajo: la elección de cada tarea, los atributos y la clave de cruce."}</p></section>`;
  }
  const counts = isChoice(x)
    ? `<div><strong>${int(d.tasks.length)}</strong>${d.tasks.length === 1 ? "tarea" : "tareas"}</div><div><strong>${int(d.profiles.length)}</strong>perfiles</div><div><strong>${int(d.attributes.length)}</strong>${d.attributes.length === 1 ? "atributo" : "atributos"}</div><div><strong>${int(x.glimpse.n_people)}</strong>personas</div>`
    : `<div><strong>${int(d.attributes.length)}</strong>${d.attributes.length === 1 ? "atributo" : "atributos"}</div><div><strong>${int(x.glimpse.n_people)}</strong>filas</div>`;
  return `<section class="card found"><div>
      <h2>${isChoice(x) ? "Esto es lo que hemos encontrado" : "Así queda tu experimento"}</h2>
      <div class="found__counts">${counts}</div>
      <p class="muted">¿Se parece el ejemplo a lo que vio la gente? Si algo no cuadra, corrígelo más ${isChoice(x) ? "abajo" : "arriba"}.</p>
      <div class="actions"><button type="button" class="btn btn--main" data-act="apply-design">${x.summary && !x.dirty ? "Continuar" : "Sí, es correcto"}</button></div>
    </div>${screenHtml(x)}</section>`;
}

function attributesCard(x) {
  const g = x.glimpse;
  if (!g.attributes.length) return "";
  const rows = g.attributes.map((a) => {
    const chips = a.levels.slice(0, 6).map((l) => `<span class="chip">${esc(l.value)} <small>${int(l.n)}</small></span>`).join("");
    return `<tr><td><input type="text" value="${esc(a.label)}" data-chg="attr-label" data-name="${esc(a.name)}" aria-label="Nombre visible de ${esc(a.name)}"></td>
      <td class="left"><div class="chips">${chips}${a.levels.length > 6 ? `<span class="chip">+${a.levels.length - 6}</span>` : ""}</div></td>
      <td>${a.n_missing ? int(a.n_missing) : "—"}</td>
      <td><button type="button" class="btn btn--quiet btn--sm" data-act="remove-attr" data-name="${esc(a.name)}" aria-label="Quitar ${esc(a.label)}">Quitar</button></td></tr>`;
  }).join("");
  const lost = x.draft.attributes.filter((a) => !g.attributes.some((b) => b.name === a.name));
  const choices = g.choices.length ? `<h3 class="group-title">Qué perfil se elige</h3><table style="max-width:460px"><tbody>${g.choices.map((c) => {
    const total = g.choices.reduce((s, q) => s + q.n, 0) || 1;
    return `<tr><td>${esc(c.label.replace(/(\d+)\.0$/, "$1"))}</td><td class="left" style="width:55%"><span class="bar" style="width:${(100 * c.n / total).toFixed(1)}%"></span></td><td>${int(c.n)}</td></tr>`;
  }).join("")}</tbody></table>` : "";
  return `<section class="card"><h2>Atributos y niveles</h2><p class="muted">Escribe el nombre que quieres ver en los gráficos. El orden y los nombres de los niveles se cambian en el paso siguiente.</p>
    <div class="scroll"><table><thead><tr><th>Nombre visible</th><th class="left">Niveles y casos</th><th>Sin dato</th><th><span class="sr">Acciones</span></th></tr></thead><tbody>${rows}</tbody></table></div>
    ${lost.length ? `<p class="muted">Falta elegir las columnas de: ${lost.map((a) => esc(a.label)).join(", ")}.</p>` : ""}${choices}</section>`;
}

const fold = (key, title, hint, body, x) => `<details class="fold" data-fold="${key}"${x.folds?.[key] ? " open" : ""}><summary>${title}${hint ? `<span>${hint}</span>` : ""}</summary><div class="fold__body">${body}</div></details>`;

function idFold(x) {
  const d = x.draft;
  return fold("identifier", "Identificador de la persona", d.respondent_id ? esc(d.respondent_id) : "número de fila", `
    <p class="muted">La columna que distingue a cada persona. ${x.info.kind === "vignette" ? "Si alguien valoró varias viñetas, en filas distintas, sirve para calcular bien los errores." : "Sirve para calcular bien los errores, porque cada una responde varias tareas."}</p>
    <label class="field"><span>Columna</span><select data-chg="draft" data-key="respondent_id">${columnOptions(d.respondent_id, "Usar el número de fila")}</select></label>`, x);
}

// Nombres habituales de una variable de peso, en cualquier parte del nombre.
const WEIGHT_NAME = /(^|[^a-z])(peso|pesos|pond|ponderaci[oó]n|ponderador|weight|weights|wgt|wt|factor_?exp\w*)([^a-z]|$)/i;
function weightFold(x) {
  const chosen = x.draft.weight_column, w = x.glimpse.weight;
  const ideas = S.columns.filter((c) => c.name !== chosen && (WEIGHT_NAME.test(c.name) || WEIGHT_NAME.test(c.label))).slice(0, 5);
  return fold("weight", "Peso", chosen ? esc(S.label(chosen)) : "sin ponderar", `
    <p class="muted">Si la muestra se ponderó (por edad, sexo, región…), elige la columna con el peso de cada persona. Se aplica a los efectos y a los descriptivos.</p>
    ${!chosen && ideas.length ? `<div class="chips" style="margin-bottom:12px">${ideas.map((c) => `<button type="button" class="chip" data-act="use-weight" data-v="${esc(c.name)}">Usar ${esc(S.label(c.name))}</button>`).join("")}</div>` : ""}
    <div class="row"><label class="field"><span>Columna</span><select data-chg="draft" data-key="weight_column">${columnOptions(chosen, "Sin ponderar")}</select></label>
      <label class="btn">Traerlo de otro archivo<input class="sr" type="file" data-chg="other-file" data-for="weight" accept=".xlsx,.xls,.csv,.dta,.sav"></label></div>
    ${w ? `<p class="muted" style="margin-top:10px">De ${fmt(w.min, 2)} a ${fmt(w.max, 2)}, media ${fmt(w.mean, 2)}.${w.n_missing ? ` ${plural(w.n_missing, "fila no tiene peso y queda", "filas no tienen peso y quedan")} fuera.` : ""}</p>` : ""}`, x);
}

function sampleFold(x) {
  const f = x.filter ?? { column: x.info.sample_filter?.column || "", values: x.info.sample_filter?.values || [] };
  const values = f.column ? S.values[f.column] : null;
  return fold("sample", "Submuestra", x.info.sample_filter ? `${esc(x.info.sample_filter.column)}: ${x.info.sample_filter.values.map((v) => esc(shown(v))).join(", ")}` : "todo el archivo", `
    <p class="muted">Úsalo si el archivo reúne varios experimentos hechos a personas distintas. Elige la columna que los separa y los valores de este.</p>
    <label class="field"><span>Columna</span><select data-chg="filter-column">${columnOptions(f.column, "Todo el archivo")}</select></label>
    ${values ? `<div class="checks" style="margin-top:12px;max-width:420px">${values.map((v) => `<label class="check"><input type="checkbox" data-filter-value value="${esc(v.value)}"${f.values.includes(v.value) ? " checked" : ""}>${esc(shown(v.value))}<small>${int(v.n)}</small></label>`).join("")}</div>` : ""}
    <div class="actions"><button type="button" class="btn" data-act="apply-filter">Aplicar submuestra</button></div>`, x);
}

function choiceFold(x) {
  const d = x.draft;
  const cols = [...new Set(Object.values(d.choice_columns))];
  const values = [...new Set(cols.flatMap((c) => (S.values[c] || []).map((v) => v.value)))].filter((v) => v !== "nan");
  const unassigned = values.filter((v) => !d.choice_value_map[v]);
  return fold("choice", "Columna de elección", `${Object.keys(d.choice_columns).length} de ${d.tasks.length} tareas`, `
    <p class="muted">Dónde está guardado qué perfil eligió la persona en cada tarea.</p>
    <div class="scroll scroll--tall"><table class="grid-table"><thead><tr><th>Tarea</th><th>Columna de elección</th></tr></thead><tbody>${d.tasks.map((t) => `<tr><th>${esc(shown(t))}</th><td><select class="${d.choice_columns[t] ? "" : "is-empty"}" data-chg="choice-col" data-task="${esc(t)}" aria-label="Columna de elección de la tarea ${esc(t)}">${columnOptions(d.choice_columns[t], "Sin elegir")}</select></td></tr>`).join("")}</tbody></table></div>
    ${values.length ? `<h3 class="group-title">Qué significa cada valor</h3><div class="row">${d.profiles.map((p) => {
      const current = Object.entries(d.choice_value_map).find(([, v]) => v === p)?.[0] ?? "";
      return `<label class="field"><span>Perfil ${esc(shown(p))}</span><select data-chg="choice-value" data-profile="${esc(p)}">${optionList([["", "Sin asignar"], ...values.map((v) => [v, shown(v)])], current)}</select></label>`;
    }).join("")}</div>${unassigned.length ? `<p class="muted" style="margin-top:10px">Cuentan como sin respuesta: ${unassigned.slice(0, 12).map((v) => esc(shown(v))).join(", ")}.</p>` : ""}` : ""}`, x);
}

// ---------- Elección con los atributos en el mismo archivo ----------
function conjointFolds(x) {
  const d = x.draft;
  const chips = (items, act) => `<div class="chips">${items.map((t) => `<span class="chip">${esc(t)}<button type="button" data-act="${act}" data-v="${esc(t)}" aria-label="Quitar ${esc(t)}">✕</button></span>`).join("")}</div>`;
  const add = (kind, all, used) => {
    const left = all.filter((t) => !used.includes(t));
    return `<div class="actions">${left.length ? `<select data-chg="add-${kind}" aria-label="Añadir">${optionList([["", "Añadir…"], ...left.map((t) => [t, t])], "")}</select>` : ""}<button type="button" class="btn btn--sm" data-act="name-${kind}">Escribir otro nombre</button></div>`;
  };
  let filled = 0;
  d.attributes.forEach((a) => d.tasks.forEach((t) => d.profiles.forEach((p) => { if (a.columns[t]?.[p]) filled += 1; })));
  const total = d.attributes.length * d.tasks.length * d.profiles.length;
  const grid = d.tasks.length && d.attributes.length ? `<div class="scroll scroll--tall"><table class="grid-table"><thead>
      <tr><th>Tarea</th><th>Perfil</th>${d.attributes.map((a) => `<th>${esc(a.label)}</th>`).join("")}</tr></thead><tbody>
      ${d.tasks.flatMap((t) => d.profiles.map((p, i) => `<tr>${i === 0 ? `<th rowspan="${d.profiles.length}">${esc(t)}</th>` : ""}<th>${esc(p)}</th>${d.attributes.map((a) => {
        const v = a.columns[t]?.[p];
        return `<td><select class="${v ? "" : "is-empty"}" data-chg="cell" data-attr="${esc(a.name)}" data-task="${esc(t)}" data-profile="${esc(p)}" aria-label="${esc(a.label)}, tarea ${esc(t)}, perfil ${esc(p)}">${columnOptions(v, "Sin elegir")}</select></td>`;
      }).join("")}</tr>`)).join("")}</tbody></table></div>` : `<p class="muted">${d.attributes.length ? `Atributos: ${d.attributes.map((a) => esc(a.label)).join(", ")}. ` : ""}Para ver la tabla hacen falta al menos una tarea y un atributo.</p>`;
  return fold("tasks", "Tareas y perfiles", `${plural(d.tasks.length, "tarea", "tareas")}, ${d.profiles.length} perfiles`, `
      <h3 class="group-title" style="margin-top:0">Tareas</h3>${chips(d.tasks, "remove-task")}${add("task", x.extra.tasks, d.tasks)}
      <h3 class="group-title">Perfiles</h3>${chips(d.profiles, "remove-profile")}${add("profile", x.extra.profiles, d.profiles)}`, x)
    + fold("attributes", "Columnas de cada atributo", `${filled} de ${total} elegidas`, `
      <p class="muted">Qué columna guarda cada atributo en cada tarea y perfil. Las que faltan tienen el borde naranja.</p>${grid}
      <div class="actions"><button type="button" class="btn" data-act="add-attr">Añadir atributo</button></div>`, x)
    + choiceFold(x) + idFold(x) + weightFold(x) + sampleFold(x)
    + (x.extra.unused.length ? fold("unused", "Columnas sin usar", String(x.extra.unused.length), `<p class="muted">No parecen parte del experimento. Puedes ignorarlas.</p><div class="chips">${x.extra.unused.slice(0, 200).map((c) => `<span class="chip">${esc(c)}</span>`).join("")}</div>`, x) : "");
}

// ---------- Viñeta ----------
function vignetteCards(x) {
  const d = x.draft;
  const used = new Set([...d.attributes.map((a) => a.column), d.outcome_column, d.respondent_id]);
  const ideas = x.extra.attributes.filter((c) => !used.has(c)).slice(0, 10);
  const outcomes = [["", "Ninguna: compararé varias a la vez"], ...x.extra.outcomes.map((c) => [c, S.label(c)]), ...S.columns.filter((c) => !x.extra.outcomes.includes(c.name)).map((c) => [c.name, S.label(c.name)])];
  return `<section class="card"><h2>¿Qué cambiaba de una persona a otra?</h2>
      <p class="muted">Elige las columnas que dicen qué versión vio cada una: el texto, la foto, el color del envase…</p>
      ${ideas.length ? `<div class="chips" style="margin:12px 0">${ideas.map((c) => `<button type="button" class="chip" data-act="add-vattr" data-v="${esc(c)}">+ ${esc(S.label(c))}</button>`).join("")}</div>` : ""}
      <label class="field"><span>Otra columna</span><select data-chg="add-vattr">${columnOptions("", "Añadir…")}</select></label></section>
    <section class="card"><h2>¿Qué valoraba?</h2><p class="muted">La pregunta que se respondía después, normalmente una escala. Primero aparecen las más probables.</p>
      <label class="field" style="margin-top:12px"><span>Variable de resultado</span><select data-chg="draft" data-key="outcome_column">${optionList(outcomes, d.outcome_column || "")}</select></label></section>`;
}

// ---------- Elección con fichero de diseño ----------
function externalCards(x) {
  const d = x.draft;
  const file = x.design;
  const drop = `<label class="drop" data-drop="design">${art.file}<span><strong>${file ? esc(file.filename) : "Sube el fichero de diseño"}</strong><span class="muted">${file ? `${int(file.n_rows)} filas. Pulsa para cambiarlo.` : "Dice qué características tenía cada perfil en cada versión. Excel, CSV, SPSS o Stata."}</span></span><input class="sr" type="file" data-chg="design-file" accept=".xlsx,.xls,.csv,.dta,.sav"></label>`;
  if (!file) return `<section class="card"><h2>¿Dónde está el diseño?</h2><p class="muted" style="margin-bottom:14px">Es el archivo que generó el sorteo de versiones.</p>${drop}</section>`;
  const opts = (sel) => optionList([["", "Sin elegir"], ...file.columns.map((c) => [c, c])], sel || "");
  return `<section class="card">${drop}<div class="row" style="margin-top:16px">
    <label class="field"><span>Columna de la tarea o pantalla</span><select data-chg="design-col" data-key="design_task_column">${opts(d.design_task_column)}</select></label>
    <label class="field"><span>Columna del perfil</span><select data-chg="design-col" data-key="design_profile_column">${opts(d.design_profile_column)}</select></label></div></section>`;
}

function joinFold(x) {
  const d = x.draft;
  const rest = x.design.columns.filter((c) => c !== d.design_task_column && c !== d.design_profile_column);
  const roleOf = (c) => (d.join_keys.some((j) => j.design_column === c) ? "join" : d.attributes.some((a) => a.design_column === c) ? "attr" : "off");
  const tables = d.join_keys.map((jk) => {
    const observed = jk.respondent_column ? (S.values[jk.respondent_column] || []).filter((v) => v.value !== "nan") : [];
    const options = x.extra.designValues?.[jk.design_column] || [];
    const mapped = (v) => jk.value_map[v] ?? "";
    return `<h3 class="group-title">Cruce por «${esc(jk.design_column)}»</h3>
      <div class="row"><label class="field"><span>Columna equivalente en las respuestas</span><select data-chg="join-col" data-v="${esc(jk.design_column)}">${columnOptions(jk.respondent_column, "Sin elegir")}</select></label>
      <label class="field"><span>Para los valores sin pareja, usar</span><select data-chg="join-default" data-v="${esc(jk.design_column)}">${optionList([["", "Nada: quedan fuera"], ...options.map((o) => [o, o])], jk.default_design_value || "")}</select></label></div>
      ${observed.length ? `<div class="scroll scroll--tall" style="margin-top:12px;max-width:560px"><table class="grid-table"><thead><tr><th>En las respuestas</th><th>Casos</th><th>En el diseño</th></tr></thead><tbody>${observed.map((v) => `<tr><td>${esc(shown(v.value))}</td><td>${int(v.n)}</td><td><select class="${mapped(v.value) || jk.default_design_value ? "" : "is-empty"}" data-chg="join-value" data-v="${esc(jk.design_column)}" data-observed="${esc(v.value)}" aria-label="Pareja de ${esc(v.value)}">${optionList([["", "Sin pareja"], ...options.map((o) => [o, o])], mapped(v.value))}</select></td></tr>`).join("")}</tbody></table></div>` : ""}`;
  }).join("");
  return fold("join", "Atributos y clave de cruce", `${plural(d.attributes.length, "atributo", "atributos")}, ${plural(d.join_keys.length, "clave", "claves")}`, `
    <p class="muted">La <strong>clave de cruce</strong> es la columna que está en los dos archivos y dice qué versión vio cada persona. El resto suelen ser atributos.</p>
    <div class="scroll"><table class="grid-table" style="max-width:560px"><thead><tr><th>Columna del diseño</th><th>Qué es</th></tr></thead><tbody>${rest.map((c) => `<tr><td>${esc(c)}</td><td><select data-chg="role" data-v="${esc(c)}" aria-label="Qué es ${esc(c)}">${optionList([["attr", "Atributo del perfil"], ["join", "Clave de cruce"], ["off", "No usar"]], roleOf(c))}</select></td></tr>`).join("")}</tbody></table></div>${tables}`, x);
}

// ---------- Página ----------
export function designPage(x) {
  const kind = { conjoint: "Elección entre perfiles", conjoint_design: "Elección, con el diseño en otro archivo", vignette: "Viñeta" }[x.info.kind];
  if (!x.draft || !x.glimpse) return `<p class="busy">Buscando el diseño en tus datos…</p>`;
  let body;
  if (x.info.kind === "conjoint") {
    body = foundCard(x) + attributesCard(x) + `<h2 class="group-title">Corregir</h2>` + conjointFolds(x);
  } else if (x.info.kind === "vignette") {
    body = vignetteCards(x) + foundCard(x) + attributesCard(x) + `<h2 class="group-title">Más opciones</h2>` + idFold(x) + weightFold(x) + sampleFold(x);
  } else {
    body = externalCards(x);
    if (x.draft.tasks.length) body += foundCard(x) + attributesCard(x) + `<h2 class="group-title">Corregir</h2>` + joinFold(x) + choiceFold(x) + idFold(x) + weightFold(x) + sampleFold(x);
  }
  const stale = x.summary && x.dirty ? `<div class="notice notice--info"><span class="notice__icon">i</span><div><strong>Has cambiado el diseño</strong><p>Confírmalo para actualizar los resultados.</p></div><div class="notice__side"><button type="button" class="btn btn--sm btn--main" data-act="apply-design">Confirmar cambios</button></div></div>` : "";
  const notices = (x.glimpse.notices || []).map((it) => noticeHtml(it)).join("");
  return `<div class="page-head"><div><h1>Diseño</h1><p class="muted">${esc(x.info.name)} · ${kind}</p></div></div>${stale}${notices}${body}`;
}

export async function enterDesign(x) {
  if (!x.draft || !x.extra) await loadSuggestion(x);
  const cols = Object.values(x.draft.choice_columns || {});
  await loadValues([...cols, ...(x.draft.join_keys || []).map((j) => j.respondent_column), x.info.sample_filter?.column]);
  if (x.info.kind === "conjoint_design" && x.design) await loadDesignValues(x);
  if (!x.glimpse) await loadGlimpse(x);
  if (!ready(x)) x.folds ??= x.info.kind === "conjoint" ? { tasks: true, attributes: true, choice: true } : { join: true, choice: true };
}

export async function loadValues(columns) {
  const missing = [...new Set(columns.filter((c) => c && !S.values[c]))];
  await Promise.all(missing.map(async (c) => {
    S.values[c] = (await api("GET", `/api/columns/${S.sid}/values?column=${encodeURIComponent(c)}`)).values;
  }));
}
async function loadDesignValues(x) {
  x.extra.designValues ??= {};
  await Promise.all(x.draft.join_keys.filter((j) => !x.extra.designValues[j.design_column]).map(async (j) => {
    x.extra.designValues[j.design_column] = (await api("GET", `/api/design/${S.sid}/${x.info.id}/design-values?column=${encodeURIComponent(j.design_column)}`)).design_values;
  }));
}

async function detectExternal(x) {
  const d = x.draft;
  if (!d.design_task_column || !d.design_profile_column) return;
  if (d.design_task_column === d.design_profile_column) throw new Error("La tarea y el perfil no pueden ser la misma columna.");
  const q = new URLSearchParams({ task_column: d.design_task_column, profile_column: d.design_profile_column });
  const s = await api("GET", `/api/design/${S.sid}/${x.info.id}/suggest?${q}`);
  const keys = new Map(s.join_key_candidates.map((j) => [j.design_column, j]));
  Object.assign(d, {
    tasks: s.tasks, profiles: s.profiles, choice_columns: s.choice_columns, choice_value_map: s.choice_value_map,
    attributes: s.remaining_columns.filter((c) => !keys.has(c)).map((c) => ({ name: c, label: c, design_column: c })),
    join_keys: [...keys.values()].map((j) => ({ design_column: j.design_column, respondent_column: j.respondent_column || "", value_map: j.value_map, default_design_value: j.default_design_value })),
  });
  x.extra.designValues = Object.fromEntries([...keys].map(([c, j]) => [c, j.design_values]));
  x.folds = { join: true };
  x.glimpse = null;
  await enterDesign(x);
}

// ---------- Acciones ----------
export async function uploadDesign(file) {
  const x = active();
  if (!x.draft) await loadSuggestion(x);
  const form = new FormData();
  form.append("file", file);
  const r = await api("POST", `/api/design/${S.sid}/${x.info.id}/upload`, form);
  x.design = { filename: r.filename, n_rows: r.n_rows, columns: r.design_columns };
  x.draft = { respondent_id: x.draft.respondent_id, weight_column: x.draft.weight_column, tasks: [], profiles: [], attributes: [], join_keys: [], choice_columns: {}, choice_value_map: {}, design_task_column: r.design_task_column, design_profile_column: r.design_profile_column };
  Object.assign(x, { summary: null, effects: null, tables: null, battery: null, dirty: false, folds: undefined });
  await detectExternal(x);
  await refresh();
  render();
}

const sourceOf = (x, name) => x.draft.attributes.find((a) => a.name === name);
const joinOf = (x, col) => x.draft.join_keys.find((j) => j.design_column === col);

export const designActs = {
  example: (x, el) => { const n = x.glimpse.examples.length; x.example = ((x.example || 0) + Number(el.dataset.d) + n) % n; render(); },
  "remove-attr": (x, el) => { x.draft.attributes = x.draft.attributes.filter((a) => a.name !== el.dataset.name); return changed(x); },
  "remove-task": (x, el) => { x.draft.tasks = x.draft.tasks.filter((t) => t !== el.dataset.v); delete x.draft.choice_columns[el.dataset.v]; return changed(x); },
  "remove-profile": (x, el) => {
    if (x.draft.profiles.length <= 2) return toast("Hacen falta al menos dos perfiles.");
    x.draft.profiles = x.draft.profiles.filter((p) => p !== el.dataset.v);
    for (const [k, v] of Object.entries(x.draft.choice_value_map)) if (v === el.dataset.v) delete x.draft.choice_value_map[k];
    return changed(x);
  },
  "add-attr": (x) => openDialog({
    title: "Añadir atributo", foot: "Añadir",
    body: `<label class="field"><span>Nombre (por ejemplo, Material exterior)</span><input type="text" id="newAttr" required></label><p class="muted">Después elige sus columnas en la tabla.</p>`,
    onSubmit: (dlg) => {
      const label = $("#newAttr", dlg).value.trim();
      if (!label) throw new Error("Escribe un nombre.");
      if (x.draft.attributes.some((a) => a.name === label)) throw new Error("Ya hay un atributo con ese nombre.");
      x.draft.attributes.push({ name: label, label, columns: {} });
      return changed(x);
    },
  }),
  "name-task": (x) => askName(x, "Añadir tarea", "Nombre de la tarea (por ejemplo, 1)", x.draft.tasks),
  "name-profile": (x) => askName(x, "Añadir perfil", "Nombre del perfil (por ejemplo, C)", x.draft.profiles),
  "add-vattr": (x, el) => addVignetteAttribute(x, el.dataset.v),
  "use-weight": (x, el) => { x.draft.weight_column = el.dataset.v; return changed(x); },
  "apply-filter": async (x) => {
    const column = $('[data-chg="filter-column"]').value;
    const values = $$("[data-filter-value]:checked").map((c) => c.value);
    if (column && !values.length) return toast("Marca al menos un valor, o elige «Todo el archivo».");
    await api("PATCH", base(x), column ? { sample_filter: { column, values } } : { clear_sample_filter: true });
    await hydrate(x.info.id);
    await refresh();
    const fresh = active();
    // El servidor descarta el diseño confirmado; las correcciones se conservan.
    fresh.draft ??= x.draft;
    fresh.folds = { sample: true };
    await enterDesign(fresh);
    render();
    toast("Submuestra aplicada.");
  },
  "apply-design": async (x) => {
    if (!x.summary || x.dirty) {
      const path = { conjoint: "mapping", vignette: "vignette", conjoint_design: "design" }[x.info.kind];
      await api("POST", `/api/${path}/${S.sid}/${x.info.id}/apply`, x.draft);
      await hydrate(x.info.id);
      await refresh();
    }
    await setStep("check");
  },
};

function askName(x, title, label, list) {
  openDialog({
    title, foot: "Añadir", body: `<label class="field"><span>${label}</span><input type="text" id="newName2" required></label>`,
    onSubmit: (dlg) => {
      const name = $("#newName2", dlg).value.trim();
      if (!name) throw new Error("Escribe un nombre.");
      if (list.includes(name)) throw new Error("Ese nombre ya existe.");
      list.push(name);
      return changed(x);
    },
  });
}

function addVignetteAttribute(x, column) {
  if (!column || x.draft.attributes.some((a) => a.column === column)) return undefined;
  const label = S.columns.find((c) => c.name === column)?.label || column;
  x.draft.attributes.push({ name: column, label, column });
  return changed(x);
}

export const designChanges = {
  draft: (x, el) => {
    x.draft[el.dataset.key] = el.value || null;
    if (el.dataset.key === "outcome_column") x.draft.outcome_label = el.value ? S.columns.find((c) => c.name === el.value)?.label || "" : "";
    return changed(x);
  },
  "attr-label": (x, el) => { const a = sourceOf(x, el.dataset.name); a.label = el.value.trim() || a.name; return changed(x); },
  "add-task": (x, el) => { x.draft.tasks.push(el.value); return changed(x); },
  "add-profile": (x, el) => { x.draft.profiles.push(el.value); return changed(x); },
  "add-vattr": (x, el) => addVignetteAttribute(x, el.value),
  cell: (x, el) => {
    const { attr, task, profile } = el.dataset;
    const a = sourceOf(x, attr);
    a.columns[task] ??= {};
    if (el.value) a.columns[task][profile] = el.value; else delete a.columns[task][profile];
    return changed(x);
  },
  "choice-col": async (x, el) => {
    if (el.value) x.draft.choice_columns[el.dataset.task] = el.value; else delete x.draft.choice_columns[el.dataset.task];
    await loadValues([el.value]);
    return changed(x);
  },
  "choice-value": (x, el) => {
    const map = x.draft.choice_value_map;
    for (const [k, v] of Object.entries(map)) if (v === el.dataset.profile) delete map[k];
    if (el.value) map[el.value] = el.dataset.profile;
    return changed(x);
  },
  "filter-column": async (x, el) => { x.filter = { column: el.value, values: [] }; await loadValues([el.value]); render(); },
  "design-file": (x, el) => (el.files[0] ? uploadDesign(el.files[0]) : undefined),
  "design-col": async (x, el) => { x.draft[el.dataset.key] = el.value || null; x.dirty = true; await detectExternal(x); render(); },
  role: async (x, el) => {
    const c = el.dataset.v, d = x.draft;
    d.attributes = d.attributes.filter((a) => a.design_column !== c);
    d.join_keys = d.join_keys.filter((j) => j.design_column !== c);
    if (el.value === "attr") d.attributes.push({ name: c, label: c, design_column: c });
    if (el.value === "join") {
      const s = await api("GET", `/api/design/${S.sid}/${x.info.id}/design-values?column=${encodeURIComponent(c)}`);
      x.extra.designValues = { ...x.extra.designValues, [c]: s.design_values };
      d.join_keys.push({ design_column: c, respondent_column: s.suggested_respondent_column || "", value_map: s.value_map, default_design_value: s.default_design_value });
      await loadValues([s.suggested_respondent_column]);
    }
    return changed(x);
  },
  "join-col": async (x, el) => {
    const j = joinOf(x, el.dataset.v);
    j.respondent_column = el.value;
    if (el.value) {
      const q = new URLSearchParams({ respondent_column: el.value, design_column: j.design_column });
      const s = await api("GET", `/api/design/${S.sid}/${x.info.id}/value-map-suggestion?${q}`);
      j.value_map = s.value_map;
      j.default_design_value = s.default_design_value;
      await loadValues([el.value]);
    }
    return changed(x);
  },
  "join-default": (x, el) => { joinOf(x, el.dataset.v).default_design_value = el.value || null; return changed(x); },
  "join-value": (x, el) => {
    const map = joinOf(x, el.dataset.v).value_map;
    if (el.value) map[el.dataset.observed] = el.value; else delete map[el.dataset.observed];
    return changed(x);
  },
};
