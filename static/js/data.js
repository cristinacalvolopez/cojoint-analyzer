// Paso «Datos»: lo que se propone al subir el archivo, las variables y explorar.
import { art } from "./art.js";
import { barsChart } from "./charts.js";
import { uploadDesign } from "./design.js";
import { api, esc, fmt, fmtP, int, noticeHtml, plural, shown, toast } from "./util.js";
import { S, active, columnOptions, loadSession, openFile, optionList, render, setStep, undoLast } from "./app.js";

const FILES = ".xlsx,.xls,.csv,.dta,.sav";
const KIND = { conjoint: "Elección entre perfiles", conjoint_design: "Elección entre perfiles, con el diseño en otro archivo", vignette: "Viñeta" };

export async function enterData() {
  const [overview, advice] = await Promise.all([
    S.overview ?? api("GET", `/api/columns/${S.sid}/overview`).then((r) => r.columns),
    S.advice ?? api("GET", `/api/session/${S.sid}/advice`),
  ]);
  Object.assign(S, { overview, advice });
  if (S.dataTab === "explore") await enterExplore();
}

// ==================== Propuesta ====================
// Se recuerda por sus columnas: el número de orden cambia si se añaden variables.
const keyOf = (p) => `${p.kind}|${p.key_columns.join("|")}`;
const isOff = (p) => S.dismissed.includes(keyOf(p));
const open = () => S.advice.proposals.filter((p) => !p.used_by && !isOff(p));

function proposalCard(p) {
  const exp = p.used_by && S.exps[p.used_by];
  if (!exp && isOff(p)) return `<section class="card proposal proposal--off"><p><strong>${esc(p.name)}</strong> <span class="muted">Descartado: no es un experimento.</span></p><button type="button" class="btn btn--sm" data-act="restore-proposal" data-v="${p.id}">Recuperar</button></section>`;
  const list = (title, items) => (items.length ? `<div><h3>${title}</h3><ul>${items.map((t) => `<li>${esc(t)}</li>`).join("")}</ul></div>` : "");
  const outcomes = p.outcomes.length ? `<div><h3>Preguntas</h3><ul>${p.outcomes.slice(0, 4).map((o) => `<li>${esc(o.label)}${o.name === p.mapping.outcome_column ? " <strong>(la principal)</strong>" : ""}</li>`).join("")}${p.outcomes.length > 4 ? `<li class="muted">y ${p.outcomes.length - 4} más</li>` : ""}</ul></div>` : "";
  const missing = p.needs && !(exp && exp.design);
  const needs = missing ? `<div class="notice notice--warning"><span class="notice__icon">!</span><div><strong>${esc(p.needs.title)}</strong><p>${esc(p.needs.text)}</p><p>${esc(p.needs.rows)} Columnas: ${p.needs.columns.map(esc).join(", ")}.</p></div></div>` : "";
  const upload = `<label class="btn btn--main">Subir el archivo del diseño<input class="sr" type="file" data-chg="proposal-design" data-v="${p.id}" accept="${FILES}"></label>`;
  const held = S.held ? `<button type="button" class="btn btn--main" data-act="use-held" data-v="${p.id}">Usar «${esc(S.held.name)}»</button>` : "";
  const buttons = exp
    ? `<span class="done">✓ Añadido</span>${missing ? held + upload : exp.summary ? `<button type="button" class="btn btn--main" data-act="open-step" data-id="${p.used_by}" data-v="check">Comprobar los datos</button><button type="button" class="btn" data-act="open-step" data-id="${p.used_by}" data-v="results">Ver resultados</button>` : `<button type="button" class="btn btn--main" data-act="open-step" data-id="${p.used_by}" data-v="design">Completar el diseño</button>`}`
    : `${p.needs ? held + upload : `<button type="button" class="btn btn--main" data-act="accept" data-v="${p.id}">Usar esta propuesta</button>`}
      <button type="button" class="btn" data-act="correct" data-v="${p.id}">${p.needs ? "Configurar sin el archivo" : "Corregir"}</button>
      <button type="button" class="btn btn--quiet" data-act="dismiss" data-v="${p.id}">No es un experimento</button>`;
  return `<section class="card proposal"><div class="proposal__art">${p.kind === "vignette" ? art.vignette : art.choice}</div><div class="proposal__body">
    <div class="proposal__head"><h2>${esc(exp ? exp.info.name : p.name)}</h2><span class="chip">${p.sure ? "Bastante claro" : "Revísalo"}</span></div>
    <p class="muted">${KIND[p.kind]} · ${plural(p.n_people, "persona", "personas")}</p>
    <div class="chips" style="margin:10px 0">${p.facts.map((f) => `<span class="chip">${esc(f)}</span>`).join("")}</div>
    <div class="proposal__lists">${list(p.kind === "vignette" ? "Qué cambiaba" : "Características", p.details)}${outcomes}${list("Por qué lo creo", p.why)}</div>
    ${p.notes.map((t) => `<p class="muted">${esc(t)}</p>`).join("")}${needs}
    <div class="actions">${buttons}</div></div></section>`;
}

function adviceTab() {
  const a = S.advice;
  if (a.long) {
    const l = a.long;
    return `<section class="card"><h2>Hay varias filas por persona</h2>
      <p>El archivo tiene una fila por cada perfil que se mostró: ${plural(l.n_people, "persona", "personas")}, ${l.n_tasks} tareas y ${l.n_profiles} perfiles por tarea. Para analizarlo hace falta una fila por persona. Puedo convertirlo yo.</p>
      <div class="proposal__lists" style="margin-top:14px"><div><h3>Cómo lo he leído</h3><ul><li>Persona: «${esc(S.label(l.id))}»</li><li>Tarea: «${esc(S.label(l.task))}»</li><li>Perfil: ${l.profile ? `«${esc(S.label(l.profile))}»` : "por el orden de las filas"}</li><li>Elegido: «${esc(S.label(l.choice))}»</li></ul></div>
      <div><h3>Características</h3><ul>${l.attribute_labels.map((t) => `<li>${esc(t)}</li>`).join("")}</ul></div></div>
      ${l.left_out.length ? `<p class="muted" style="margin-top:10px">No se incluyen, porque repiten lo que dicen otras columnas o no cambian entre perfiles: ${l.left_out.map((c) => `«${esc(S.label(c))}»`).join(", ")}.</p>` : ""}
      <div class="actions"><button type="button" class="btn btn--main" data-act="to-wide"${S.order.length ? " disabled" : ""}>Convertir a una fila por persona</button><button type="button" class="btn" data-act="new">Configurar a mano sin convertir</button></div>
      <p class="muted" style="margin-top:10px">Tu archivo original no cambia y puedes deshacerlo en «Historial».</p></section>${checksFold(a)}`;
  }
  if (a.is_design) {
    return `<section class="card"><h2>Esto parece el archivo del diseño</h2>
      <p>Dice qué características tenía cada perfil, pero no hay respuestas de personas. Sube el archivo con las respuestas y usaré este como diseño.</p>
      <div class="actions"><label class="btn btn--main">Subir las respuestas<input class="sr" type="file" data-chg="responses-file" accept="${FILES}"></label><button type="button" class="btn" data-act="new">Son respuestas: configurar a mano</button></div></section>`;
  }
  const n = a.proposals.length, left = open(), off = a.proposals.filter((p) => !p.used_by && isOff(p));
  const head = n
    ? `<p class="headline">He encontrado <strong>${n === 1 ? "un experimento" : `${n} experimentos`}</strong> en tu archivo.</p>
      <p class="muted" style="margin-bottom:16px">${n === 1 ? "Un archivo puede tener varios: si falta alguno, añádelo a mano." : "Cada uno se configura y se analiza por separado."} Nada se calcula hasta que lo aceptes, y puedes cambiarlo todo después.</p>`
    : `<section class="card"><h2>${a.error ? "No he podido analizar el archivo" : "No he reconocido ningún experimento"}</h2><p>${a.error ? "Aun así puedes explorarlo y configurarlo a mano." : "He buscado columnas repetidas por tarea y perfil, respuestas a un diseño guardado aparte y columnas que repartan a la gente en grupos iguales. Puedes explorar las variables para orientarte, o configurarlo a mano."}</p>
      <div class="actions"><button type="button" class="btn btn--main" data-act="new">Configurar a mano</button><button type="button" class="btn" data-act="data-tab" data-v="explore">Explorar las variables</button></div></section>`;
  const files = a.files.length ? `<section class="card"><h2>¿Hacen falta más archivos?</h2><ul class="files">${a.files.map((f) => `<li><span class="chip">${f.required ? "Necesario" : "Opcional"}</span><span><strong>${esc(f.title)}.</strong> ${esc(f.text)}</span></li>`).join("")}</ul></section>`
    : n ? `<section class="card"><h2>¿Hacen falta más archivos?</h2><p>No. Con este tienes todo lo necesario.</p></section>` : "";
  const rest = a.unresolved.map((u) => noticeHtml({ severity: "info", title: `«${S.label(u.column)}» = ${u.shown}: ${plural(u.n, "persona", "personas")}`, detail: "Parece otro experimento, pero no he reconocido su diseño." },
    `<button type="button" class="btn btn--sm" data-act="new" data-column="${esc(u.column)}" data-value="${esc(u.value)}">Configurarlo a mano</button>`)).join("");
  const all = left.length > 1 ? `<div class="actions" style="margin:0 0 16px"><button type="button" class="btn btn--main" data-act="accept-all">Usar las ${left.length} propuestas</button></div>` : "";
  return `${head}${all}${a.proposals.filter((p) => !off.includes(p)).map(proposalCard).join("")}${off.map(proposalCard).join("")}${rest}${files}
    ${n ? `<p style="margin:0 0 20px"><button type="button" class="btn" data-act="new">+ Configurar otro experimento a mano</button></p>` : ""}${checksFold(a)}`;
}

function checksFold(a) {
  const facts = [a.id_column ? `Cada persona se identifica con «${S.label(a.id_column)}».` : "", a.weight ? `Se usará el peso «${S.label(a.weight)}». Puedes quitarlo en «Diseño».`
    : a.weights.length > 1 ? `Hay varias columnas que parecen pesos (${a.weights.map((w) => S.label(w)).join(", ")}). Elige una en «Diseño».` : a.weights.length ? `«${S.label(a.weights[0])}» puede ser un peso, pero no lo uso sin que lo confirmes en «Diseño».` : ""].filter(Boolean);
  if (!facts.length && !a.checks.length) return "";
  return `<h2 class="group-title">Otras cosas que he visto</h2>${facts.length ? `<div class="notice notice--ok"><span class="notice__icon">✓</span><div>${facts.map((t) => `<p>${esc(t)}</p>`).join("")}</div></div>` : ""}${a.checks.map((c) => noticeHtml(c)).join("")}`;
}

const find = (id) => S.advice.proposals.find((p) => p.id === id);
async function accept(ids, confirm = true) {
  const p = await api("POST", `/api/session/${S.sid}/accept`, { ids, confirm });
  const { overview, dataTab } = S;
  await loadSession(p);
  Object.assign(S, { overview, dataTab, active: p.created[0].id });
  return p.created;
}
async function withDesign(proposal, file) {
  if (!proposal.used_by) await accept([proposal.id]); else S.active = proposal.used_by;
  // El identificador y el peso ya encontrados se conservan al cruzar el diseño.
  active().draft ??= { respondent_id: S.advice?.id_column ?? proposal.id_column ?? null, weight_column: proposal.weight ?? null, tasks: [], profiles: [], attributes: [], join_keys: [], choice_columns: {}, choice_value_map: {} };
  active().extra ??= {};
  try { await uploadDesign(file); } finally { await setStep("design"); }
}
const withContext = (id) => ({ ...find(id), id_column: S.advice.id_column, weight: S.advice.weight });

// ==================== Variables ====================
function variablesTab() {
  const q = (S.search || "").toLowerCase();
  const detail = (c) => (c.range ? `De ${shown(c.range[0])} a ${shown(c.range[1])}, media ${fmt(c.mean, 2)}` : c.top.map((t) => `${shown(t.value)} (${int(t.n)})`).join(", ") + (c.n_levels > 3 ? "…" : ""));
  return `<div class="row" style="margin-bottom:12px"><label class="field" style="width:340px"><span>Buscar variable</span><input type="search" data-input="search" value="${esc(S.search || "")}"></label>
      <label class="btn">Añadir de otro archivo<input class="sr" type="file" data-chg="other-file" accept="${FILES}"></label><button type="button" class="btn" data-act="recode">Crear variable</button></div>
    <div class="card scroll scroll--tall" style="padding:0 12px"><table><thead><tr><th>Variable</th><th class="left">Tipo</th><th class="left">Contenido</th><th>Sin dato</th></tr></thead><tbody>${S.overview.map((c) => {
      const text = `${c.name} ${c.label}`.toLowerCase();
      return `<tr data-search="${esc(text)}"${text.includes(q) ? "" : " hidden"}><td><button type="button" class="link link--plain" data-act="explore-this" data-v="${esc(c.name)}" title="Explorar esta variable">${esc(c.label)}</button>${c.label !== c.name ? `<br><span class="muted">${esc(c.name)}</span>` : ""}</td><td class="left">${c.kind}</td><td class="left">${esc(detail(c))}</td><td>${c.n_missing ? `${int(c.n_missing)} (${fmt(100 * c.n_missing / S.nRows, 0)}%)` : "—"}</td></tr>`;
    }).join("")}</tbody></table></div>`;
}

// ==================== Explorar ====================
const range = (a, b) => (a === b ? shown(a) : `${num(a)} a ${num(b)}`);
const num = (v) => (Number.isInteger(v) ? String(v).replace("-", "−") : fmt(v, Math.abs(v) < 10 ? 2 : 1));
const multiOf = (v) => (v.startsWith("multi:") ? S.advice.multi.find((m) => `multi:${m.name}` === v) : null);

async function enterExplore() {
  const e = (S.explore ??= { column: "", by: "", weight: S.advice.weight || "", filter: "", value: "" });
  if (!S.columns.some((c) => c.name === e.weight)) e.weight = "";
  if (!e.column) {
    // Se empieza por algo que se entienda: la primera variable con pocas respuestas.
    e.column = S.overview.find((c) => c.kind === "categorías")?.name || S.overview.find((c) => c.kind === "numérica")?.name || S.columns[0].name;
  }
  if (!e.result && !e.error) await runExplore();
}
async function runExplore() {
  const e = S.explore, turn = (e.turn = (e.turn || 0) + 1);
  const multi = multiOf(e.column);
  let result = null, error = null;
  try {
    if (e.filter && !S.values[e.filter]) S.values[e.filter] = (await api("GET", `/api/columns/${S.sid}/values?column=${encodeURIComponent(e.filter)}`)).values;
    result = await api("POST", `/api/explore/${S.sid}`, {
      columns: multi ? multi.columns : [e.column], by: e.by || null, weight_column: e.weight || null, person_column: S.advice.id_column,
      sample_filter: e.filter && e.value ? { column: e.filter, values: [e.value] } : null,
    });
  } catch (err) { error = err.message; }
  if (turn === e.turn) Object.assign(e, { result, error });
}

const table = (headers, rows, title = "") => `<div class="scroll"><table data-export data-title="${esc(title)}"><thead><tr>${headers.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
const fold = (title, body) => `<details class="fold" style="margin:14px 0 0"><summary>${title}</summary><div class="fold__body">${body}</div></details>`;
const bars = (items, title, max) => `<div class="scroll">${barsChart(items, { title, max: max ?? (Math.max(...items.map((i) => i.value)) * 1.05 || 1) })}</div>`;

function oneCard(r) {
  if (!r.n) return `<p class="empty">Nadie tiene un dato en esta variable.</p>`;
  const s = r.numbers, f = r.frequencies;
  let out = "";
  if (s) {
    const items = s.histogram.map((b) => ({ label: range(b.from, b.to), value: b.pct, text: `${fmt(b.pct, 1)}%`, tip: `${range(b.from, b.to)}\n${int(b.n)} casos` }));
    out += `<div class="stats">${[["Media", fmt(s.mean, 2)], ["Mediana", num(s.median)], ["Desviación típica", fmt(s.sd, 2)], ["La mitad central", `${num(s.q1)} a ${num(s.q3)}`], ["Mínimo y máximo", `${num(s.min)} a ${num(s.max)}`]].map(([t, v]) => `<div><strong>${v}</strong>${t}</div>`).join("")}</div>
      ${bars(items, r.column_label)}${f ? "" : fold("Tabla", table(["Tramo", "n", "%"], s.histogram.map((b) => [range(b.from, b.to), int(b.n), `${fmt(b.pct, 1)}%`])))}`;
  }
  if (f) {
    const items = f.rows.map((v) => ({ label: shown(v.value), value: v.pct, text: `${fmt(v.pct, 1)}%`, tip: `${shown(v.value)}\n${int(v.n)} casos` }));
    const t = table(["Respuesta", "n", "%"], f.rows.map((v) => [shown(v.value), int(v.n), `${fmt(v.pct, 1)}%`]));
    out += (s ? "" : bars(items, r.column_label)) + (f.n_levels > f.rows.length ? `<p class="muted">Solo las ${f.rows.length} respuestas más frecuentes, de ${int(f.n_levels)}.</p>` : "") + fold("Tabla", t);
  }
  return out;
}

function testText(r) {
  const t = r.test;
  if (!t || t.p_value === null) return "";
  const p = `p ${t.p_value < 0.001 ? "< 0,001" : `= ${fmtP(t.p_value)}`}`;
  const yes = t.p_value < 0.05;
  const text = r.mode === "numbers"
    ? (yes ? `Cuando sube una, la otra tiende a ${r.r > 0 ? "subir" : "bajar"}: correlación ${fmt(r.r, 2)} (${p}).` : `No se aprecia una relación lineal: correlación ${fmt(r.r, 2)} (${p}).`)
    : r.mode === "means" ? (yes ? `La media no es igual en todos los grupos (${p}).` : `No se aprecian diferencias claras entre las medias (${p}).`)
    : (yes ? `Las respuestas cambian de un grupo a otro (${p}; V de Cramér ${fmt(t.cramer_v, 2)}).` : `No se aprecian diferencias claras entre los grupos (${p}; V de Cramér ${fmt(t.cramer_v, 2)}).`);
  return `<p class="headline">${esc(text)}</p>${t.few_cases ? `<p class="muted">${r.mode === "means" ? "Los grupos con menos de 5 casos no entran en la prueba." : "Hay casillas con muy pocos casos: tómalo con cautela."}</p>` : ""}`;
}

function twoCard(r) {
  const t = r.table;
  const cells = t ? table([r.column_label, ...t.group_levels.map(shown)], [...t.row_levels.map((v) => [shown(v), ...t.group_levels.map((g) => `${fmt(t.percentages[v][g], 1)}% (${int(t.counts[v][g])})`)]), ["Total", ...t.group_levels.map((g) => int(t.column_totals[g]))]]) : "";
  let body;
  if (r.mode === "table") body = `<p class="muted" style="margin-bottom:8px">De cada columna, qué porcentaje da cada respuesta. Entre paréntesis, los casos.</p>${cells.replace("<table", '<table class="cross"')}`;
  else {
    const name = (g) => (r.mode === "numbers" ? range(...g.value) : shown(g.value));
    const items = r.groups.map((g) => ({ label: name(g), value: g.mean, text: fmt(g.mean, 2), tip: `${name(g)}\nMedia ${fmt(g.mean, 2)} · n = ${int(g.n)}` }));
    const rows = r.groups.map((g) => [name(g), fmt(g.mean, 2), num(g.median), fmt(g.sd, 2), int(g.n)]);
    if (r.total) rows.push(["Total", fmt(r.total.mean, 2), num(r.total.median), fmt(r.total.sd, 2), int(r.total.n)]);
    body = `<p class="muted" style="margin-bottom:8px">Media de «${esc(r.column_label)}» según «${esc(r.by_label)}»${r.mode === "numbers" ? ", en cinco tramos con un número parecido de personas" : ""}.</p>
      ${items.every((i) => i.value >= 0) ? bars(items, `${r.column_label} según ${r.by_label} (media)`) : ""}${fold("Tabla", table([r.by_label, "Media", "Mediana", "Desviación típica", "n"], rows))}${cells ? fold("Distribución de respuestas", cells) : ""}`;
  }
  return `${r.swapped ? `<p class="muted">Les he dado la vuelta: se entiende mejor la media de «${esc(r.column_label)}» en cada grupo.</p>` : ""}${testText(r)}${body}`;
}

function multiCard(r) {
  const block = (rows, title) => table(["Opción", "n", "% que la marca"], rows.map((o) => [o.label, int(o.n), o.pct_of_cases === null ? "—" : `${fmt(o.pct_of_cases, 1)}%`]), title);
  const items = r.overall.map((o) => ({ label: o.label, value: o.pct_of_cases || 0, text: `${fmt(o.pct_of_cases || 0, 1)}%`, tip: `${o.label}\n${int(o.n)} de ${int(r.base_n)}` }));
  return `<p class="muted" style="margin-bottom:8px">Cada persona podía marcar varias, así que no suman 100%.</p>${bars(items, "Respuesta múltiple")}${fold("Tabla", block(r.overall, "Todas"))}
    ${r.by_group ? Object.entries(r.by_group).map(([g, v]) => `<h3 class="group-title">${esc(r.group_label)}: ${esc(shown(g))} <span class="muted">(${plural(v.base_n, "persona", "personas")})</span></h3>${block(v.rows, `${r.group_label}: ${shown(g)}`)}`).join("") : ""}`;
}

function exploreTab() {
  const e = S.explore;
  if (!e) return `<p class="busy">Calculando…</p>`;
  const r = e.result;
  const multi = S.advice.multi.length ? `<optgroup label="Respuesta múltiple">${optionList(S.advice.multi.map((m) => [`multi:${m.name}`, `${m.name} (${m.columns.length} opciones)`]), e.column)}</optgroup>` : "";
  const select = (key, options) => `<select data-chg="explore" data-key="${key}">${options}</select>`;
  const values = e.filter && S.values[e.filter] ? S.values[e.filter].slice(0, 200) : [];
  const title = !r ? "" : r.type === "two" ? `${r.column_label} según ${r.by_label}` : multiOf(e.column) ? `Respuesta múltiple: ${multiOf(e.column).name}` : r.column_label;
  return `<section class="card"><div class="row">
      <label class="field field--grow"><span>Variable</span>${select("column", multi + optionList(S.columns.map((c) => [c.name, S.label(c.name)]), e.column))}</label>
      <label class="field field--grow"><span>Cruzar con</span>${select("by", columnOptions(e.by, "Nada"))}</label>
      <label class="field field--grow"><span>Peso</span>${select("weight", columnOptions(e.weight, "Sin ponderar"))}</label></div>
    <div class="row" style="margin-top:12px"><label class="field field--grow"><span>Solo una parte de la muestra</span>${select("filter", columnOptions(e.filter, "Toda la muestra"))}</label>
      ${values.length ? `<label class="field field--grow"><span>Con el valor</span>${select("value", optionList([["", "Elige uno"], ...values.map((v) => [v.value, `${shown(v.value)} (${int(v.n)})`])], e.value))}</label>` : ""}
      <button type="button" class="btn" data-act="explore-summary">Resumen de todas en Excel</button></div></section>
    ${e.error ? noticeHtml({ severity: "error", title: "No se ha podido calcular", detail: e.error }) : !r ? `<p class="busy">Calculando…</p>` : `<section class="card"><div class="card__head"><div><h2>${esc(title)}</h2><p class="muted">${plural(r.n, "caso", "casos")}${r.n_missing ? ` · ${int(r.n_missing)} sin dato` : ""}${r.weighted ? " · porcentajes y medias ponderados" : ""}</p></div></div>
      ${r.type === "two" ? twoCard(r) : r.type === "multi" ? multiCard(r) : oneCard(r)}</section>
      ${r.type === "two" ? `<p class="muted">Sirve para orientarte. Si cruzas muchas variables, alguna diferencia saldrá por azar. Para el efecto del experimento, usa «Resultados».</p>` : ""}`}`;
}

export function exploreRows() {
  return [...document.querySelectorAll(".main table[data-export]")].flatMap((t) => {
    const heads = [...t.querySelectorAll("thead th")].map((h) => h.textContent);
    return [...t.querySelectorAll("tbody tr")].map((tr) => ({ ...(t.dataset.title ? { Tabla: t.dataset.title } : {}), ...Object.fromEntries([...tr.children].map((c, i) => [heads[i] || `Columna ${i + 1}`, c.textContent])) }));
  });
}

// ==================== Página y acciones ====================
export function dataPage() {
  const tab = S.dataTab;
  const ready = S.overview && S.advice;
  const tabs = [["advice", "Propuesta"], ["variables", "Variables"], ["explore", "Explorar"]];
  return `<div class="page-head"><div><h1>Datos</h1><p class="muted">${esc(S.filename)} · ${plural(S.nRows, "fila", "filas")} · ${plural(S.columns.length, "variable", "variables")}</p></div></div>
    <div class="tabs" role="tablist">${tabs.map(([v, t]) => `<button type="button" role="tab" data-act="data-tab" data-v="${v}" aria-selected="${tab === v}">${t}</button>`).join("")}</div>
    ${!ready ? `<p class="busy">Analizando el archivo…</p>` : tab === "advice" ? adviceTab() : tab === "variables" ? variablesTab() : exploreTab()}`;
}

export const dataActs = {
  "data-tab": async (_x, el) => { S.dataTab = el.dataset.v; render(); await enterData(); render(); },
  "open-step": (_x, el) => { S.active = el.dataset.id; return setStep(el.dataset.v); },
  accept: async (_x, el) => {
    const [c] = await accept([el.dataset.v]);
    if (!c.confirmed) { await setStep("design"); return toast(c.problem || "Falta algún dato. Complétalo aquí."); }
    await setStep("data");
    return toast(`«${c.name}» añadido.`, undoLast());
  },
  "accept-all": async () => {
    const created = await accept(open().map((p) => p.id));
    await setStep("data");
    const pending = created.filter((c) => !c.confirmed).length;
    toast(`${created.length} experimentos añadidos.${pending ? ` ${pending === 1 ? "Uno está" : `${pending} están`} sin completar.` : ""}`, undoLast());
  },
  correct: async (_x, el) => {
    const p = withContext(el.dataset.v);
    await accept([p.id], false);
    const x = active();
    x.draft = p.mapping ? structuredClone(p.mapping) : null;
    x.folds = p.kind === "conjoint" ? { tasks: true, attributes: true, choice: true, sample: true } : { sample: true };
    await setStep("design");
    if (p.kind === "conjoint_design" && x.draft) Object.assign(x.draft, { respondent_id: p.id_column, weight_column: p.weight });
    toast("Cambia lo que haga falta y confirma.", undoLast());
  },
  dismiss: (_x, el) => {
    const key = keyOf(find(el.dataset.v));
    S.dismissed.push(key);
    render();
    toast("Descartado.", { label: "Deshacer", run: () => { S.dismissed = S.dismissed.filter((k) => k !== key); render(); } });
  },
  "restore-proposal": (_x, el) => { const key = keyOf(find(el.dataset.v)); S.dismissed = S.dismissed.filter((k) => k !== key); render(); },
  "use-held": async (_x, el) => { const file = S.held; await withDesign(withContext(el.dataset.v), file); S.held = null; },
  "to-wide": async () => {
    await loadSession(await api("POST", `/api/session/${S.sid}/to-wide`));
    await setStep("data");
    toast("Convertido: ahora hay una fila por persona.", undoLast());
  },
  "explore-this": async (_x, el) => {
    S.dataTab = "explore";
    S.explore = { weight: S.advice.weight || "", filter: "", value: "", ...S.explore, column: el.dataset.v, by: "", result: null, error: null };
    scrollTo(0, 0);
    render();
    await enterData();
    render();
  },
  "explore-summary": () => {
    const a = Object.assign(document.createElement("a"), { href: `/api/explore/${S.sid}/summary${S.explore.weight ? `?weight_column=${encodeURIComponent(S.explore.weight)}` : ""}`, download: "" });
    document.body.append(a); a.click(); a.remove();
  },
};
export const dataChanges = {
  "proposal-design": (_x, el) => (el.files[0] ? withDesign(withContext(el.dataset.v), el.files[0]) : undefined),
  "responses-file": async (_x, el) => {
    if (!el.files[0]) return;
    const held = S.dataFile, old = S.sid;
    await openFile("/api/upload", el.files[0]);
    S.held = held;
    render();
    await api("DELETE", `/api/session/${old}`);
  },
  explore: async (_x, el) => {
    const e = S.explore;
    e[el.dataset.key] = el.value;
    if (el.dataset.key === "filter") e.value = "";
    await runExplore();
    render();
  },
};
