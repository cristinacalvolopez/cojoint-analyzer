// Pasos «Comprobar» y «Resultados».
import { barsChart, effectsChart, SCALES } from "./charts.js";
import { $, $$, api, esc, fmt, fmtP, int, noticeHtml, openDialog, plural, rich, shown, toast } from "./util.js";
import { S, active, base, columnOptions, hydrate, optionList, refresh, render, setStep, undoLast } from "./app.js";

const isChoice = (x) => x.info.kind !== "vignette";

// ==================== Comprobar ====================
export async function enterCheck(x) {
  const [review, levels, preview] = await Promise.all([
    api("GET", `${base(x)}/review`),
    api("GET", `${base(x)}/levels`),
    api("GET", `/api/${isChoice(x) ? "reshape" : "vignette"}/${S.sid}/${x.info.id}/preview?limit=50`),
  ]);
  Object.assign(x, { review, levels: levels.attributes, preview });
}

const reviewNotice = (it, i) => noticeHtml(it, (it.n ? `<span>${int(it.n)} ${esc(it.unit)}</span>` : "")
  + (it.action ? `<button type="button" class="btn btn--sm" data-act="fix" data-i="${i}">${esc(it.action.label)}</button>` : ""));

const stepText = (unit) => (unit === 1 ? "por cada unidad más" : `por cada ${String(unit).replace(".", ",")} más`);
// Un atributo numérico no tiene orden que elegir: importa qué número se lee en cada nivel.
function numbersTable(a) {
  return `<table class="levels"><thead><tr><th>En los datos</th><th class="left">Nombre visible</th><th>Se lee como</th><th>Casos</th></tr></thead><tbody>${a.levels.map((l, i) => `<tr>
    <td>${esc(l.value)}</td><td class="left"><input type="text" value="${esc(l.label)}" data-chg="level-label" data-name="${esc(a.name)}" data-i="${i}" aria-label="Nombre visible de ${esc(l.value)}"></td>
    <td>${l.edited ? "al guardar" : l.number === null ? "<strong>no es un número</strong>" : esc(String(l.number).replace(".", ","))}</td><td>${int(l.n)}</td></tr>`).join("")}</tbody></table>`;
}
function numberOptions(a) {
  const readable = a.levels.filter((l) => l.number !== null).length;
  if (!a.continuous && (readable < 3 || readable < a.levels.length / 2)) return "";
  return `<label class="check" style="padding-left:0"><input type="checkbox" data-chg="level-continuous" data-name="${esc(a.name)}"${a.continuous ? " checked" : ""}>Tratar como número (una edad, un precio…)</label>
    ${a.continuous ? `<label class="field" style="max-width:340px;margin:8px 0 12px"><span>Dar el efecto por cada…</span><input type="number" min="0" step="any" value="${a.unit}" data-chg="level-unit" data-name="${esc(a.name)}"></label>
    <p class="muted" style="margin-bottom:12px">Se calcula un solo efecto, ${stepText(a.unit)}, en lugar de uno por nivel.</p>` : ""}`;
}

function levelsTable(a) {
  if (a.continuous) return numbersTable(a);
  const max = Math.max(...a.levels.map((l) => l.n), 1);
  return `<table class="levels"><thead><tr><th>En los datos</th><th class="left">Nombre visible</th><th class="left">Casos</th><th>Orden</th></tr></thead><tbody>${a.levels.map((l, i) => `<tr>
    <td>${esc(l.value)}</td><td class="left"><input type="text" value="${esc(l.label)}" data-chg="level-label" data-name="${esc(a.name)}" data-i="${i}" aria-label="Nombre visible de ${esc(l.value)}"></td>
    <td class="left" style="width:30%"><span class="bar" style="width:${(70 * l.n / max).toFixed(1)}%"></span> ${int(l.n)}</td>
    <td class="move"><button type="button" class="btn btn--quiet btn--sm btn--icon" data-act="move-level" data-name="${esc(a.name)}" data-i="${i}" data-d="-1" aria-label="Subir ${esc(l.label)}"${i === 0 ? " disabled" : ""}>↑</button><button type="button" class="btn btn--quiet btn--sm btn--icon" data-act="move-level" data-name="${esc(a.name)}" data-i="${i}" data-d="1" aria-label="Bajar ${esc(l.label)}"${i === a.levels.length - 1 ? " disabled" : ""}>↓</button></td></tr>`).join("")}</tbody></table>`;
}

export function checkPage(x) {
  if (!x.review) return `<p class="busy">Comprobando los datos…</p>`;
  const s = x.summary;
  const stats = isChoice(x)
    ? [[s.n_respondents, "personas"], [s.n_tasks, "tareas"], [s.n_profiles, "perfiles por tarea"], [s.n_choice_sets, "elecciones"], [s.n_rows, "perfiles valorados"]]
    : [[s.n_rows, "filas"], [s.n_valid_rows, "filas completas"]];
  const items = x.review.items;
  const open = items.map((it, i) => [it, i]).filter(([it]) => it.severity !== "ok");
  const oks = items.filter((it) => it.severity === "ok");
  const nWarn = open.filter(([it]) => it.severity === "warning").length;
  const codes = x.review.missing_codes;
  const cols = Object.keys(x.preview.rows[0] || {});
  const names = { respondent_id: "Persona", task: "Tarea", profile: "Perfil", choice_set: "Elección n.º", chosen: "Elegido", weight: "Peso" };
  return `<div class="page-head"><div><h1>Comprobar</h1><p class="muted">${esc(x.info.name)} · ${nWarn ? `${plural(nWarn, "cosa", "cosas")} que conviene revisar` : "Sin problemas importantes"}</p></div>
      <button type="button" class="btn btn--main" data-act="goto-step" data-step="results">Ver resultados</button></div>
    <div class="stats">${stats.map(([n, t]) => `<div><strong>${int(n)}</strong>${t}</div>`).join("")}</div>
    ${open.map(([it, i]) => reviewNotice(it, i)).join("")}
    ${oks.length ? `<div class="oks">${oks.map((it) => `<span>✓ ${esc(it.title)}</span>`).join("")}</div>` : ""}
    ${codes.length ? `<p class="muted" style="margin-top:10px">Cuentan como sin respuesta: ${esc([...new Set(codes.flatMap((c) => c.values))].join(", "))}. <button type="button" class="link" data-act="restore-codes">Volver a contarlos</button></p>` : ""}
    <h2 class="group-title" id="levels">Nombres y orden de los niveles</h2>
    <p class="muted" style="margin-bottom:12px">Así aparecerán en tablas y gráficos. Para agrupar dos niveles, dales el mismo nombre.</p>
    <div class="actions" style="margin:0 0 14px"><label class="btn">Cargar un libro de códigos<input class="sr" type="file" data-chg="codebook-file" accept=".xlsx,.xls,.csv"></label>
      <span class="muted">Un Excel o CSV que dice qué significa cada código.</span></div>
    ${x.levels.map((a) => `<details class="fold" data-fold="lv-${esc(a.name)}"${x.folds?.[`lv-${a.name}`] ? " open" : ""}><summary>${esc(a.label)}<span>${a.continuous ? `número, ${stepText(a.unit)} · ` : ""}${a.levels.slice(0, 5).map((l) => esc(l.label)).join(", ")}${a.levels.length > 5 ? "…" : ""}</span></summary><div class="fold__body">
      <label class="field" style="max-width:340px;margin-bottom:12px"><span>Nombre del atributo</span><input type="text" value="${esc(a.label)}" data-chg="level-attr" data-name="${esc(a.name)}"></label>
      ${numberOptions(a)}
      <div class="scroll scroll--tall">${levelsTable(a)}</div>
      <div class="actions"><button type="button" class="btn btn--main" data-act="save-levels" data-name="${esc(a.name)}">Guardar cambios</button><button type="button" class="btn" data-act="paste-labels" data-name="${esc(a.name)}">Pegar etiquetas</button></div></div></details>`).join("")}
    <h2 class="group-title">Los datos preparados</h2>
    <details class="fold" data-fold="rows"${x.folds?.rows ? " open" : ""}><summary>Ver las primeras filas<span>${int(x.preview.rows.length)} de ${int(x.preview.n_total)}</span></summary><div class="fold__body">
      ${isChoice(x) ? `<p class="muted">Cada fila es un perfil visto por una persona en una tarea.</p>` : ""}
      <div class="scroll scroll--tall"><table><thead><tr>${cols.map((c) => `<th>${esc(names[c] || x.draft.attributes.find((a) => a.name === c)?.label || S.label(c))}</th>`).join("")}</tr></thead><tbody>${x.preview.rows.map((r) => `<tr>${cols.map((c) => `<td>${r[c] === null ? "" : c === "chosen" ? (r[c] ? "✓" : "") : esc(shown(r[c]))}</td>`).join("")}</tr>`).join("")}</tbody></table></div></div></details>`;
}

async function afterDataChange(x, message) {
  const folds = x.folds;
  await hydrate(x.info.id);
  await refresh();
  const fresh = active();
  fresh.folds = folds;
  await enterCheck(fresh);
  render();
  toast(message, undoLast());
}

async function openCodebook(x, file) {
  const form = new FormData();
  form.append("file", file);
  const { blocks, attributes } = await api("POST", `${base(x)}/codebook/read`, form);
  const sample = (b) => Object.entries(b.labels).slice(0, 3).map(([k, v]) => `${k} = ${v}`).join(", ") + (Object.keys(b.labels).length > 3 ? "…" : "");
  openDialog({
    title: "Libro de códigos", wide: true, foot: "Poner etiquetas",
    body: `<p class="muted">Esto es lo que hay en «${esc(file.name)}». Indica a qué atributo corresponde cada lista. Se puede deshacer.</p>
      <div class="scroll"><table><thead><tr><th>En el archivo</th><th class="left">Atributo</th></tr></thead><tbody>${blocks.map((b, i) => `<tr><td><strong>${esc(b.title)}</strong><br><span class="muted">${esc(sample(b))}</span></td>
        <td class="left"><select data-block="${i}" aria-label="Atributo de ${esc(b.title)}">${optionList([["", "No usar"], ...attributes.map((a) => [a.name, a.label])], b.attribute || "")}</select></td></tr>`).join("")}</tbody></table></div>`,
    onSubmit: async (d) => {
      const labels = {}, names = {};
      for (const s of $$("[data-block]", d)) {
        if (!s.value) continue;
        if (labels[s.value]) throw new Error("Has elegido dos listas para el mismo atributo.");
        const known = new Set(attributes.find((a) => a.name === s.value).values);
        labels[s.value] = Object.fromEntries(Object.entries(blocks[Number(s.dataset.block)].labels).filter(([k]) => known.has(k)));
        // El nombre del libro solo sustituye a uno que nadie haya escrito.
        const own = attributes.find((a) => a.name === s.value);
        if (own.label === own.name && !/^\d*$/.test(blocks[Number(s.dataset.block)].title)) names[s.value] = blocks[Number(s.dataset.block)].title;
        if (!Object.keys(labels[s.value]).length) throw new Error(`Ningún código de «${blocks[Number(s.dataset.block)].title}» aparece en ese atributo.`);
      }
      if (!Object.keys(labels).length) throw new Error("Elige al menos un atributo.");
      await api("POST", `${base(x)}/codebook/apply`, { labels, names });
      await afterDataChange(x, "Etiquetas puestas.");
    },
  });
}

const levelsOf = (x, name) => x.levels.find((a) => a.name === name);
export const checkActs = {
  fix: async (x, el) => {
    const a = x.review.items[Number(el.dataset.i)].action;
    if (a.type === "missing") {
      await api("POST", `${base(x)}/missing`, { columns: a.columns, values: a.values });
      return afterDataChange(x, "Esos valores ya no cuentan en el análisis.");
    }
    if (a.target === "levels") {
      x.folds = { ...x.folds, [`lv-${a.attribute}`]: true };
      render();
      return $(`[data-fold="lv-${CSS.escape(a.attribute)}"]`)?.scrollIntoView({ block: "center" });
    }
    // En viñetas, atributos y resultado están a la vista; en el resto hay que abrir su apartado.
    const target = a.target === "attributes" && x.info.kind === "conjoint_design" ? "join" : a.target;
    x.folds = { ...x.folds, [target]: true };
    await setStep("design");
    return $(`[data-fold="${target}"]`)?.scrollIntoView({ block: "start" });
  },
  "restore-codes": async (x) => {
    await api("POST", `${base(x)}/missing`, { columns: x.review.missing_codes.flatMap((c) => c.columns), values: [] });
    return afterDataChange(x, "Esos valores vuelven a contar.");
  },
  "move-level": (x, el) => {
    const { levels } = levelsOf(x, el.dataset.name);
    const i = Number(el.dataset.i), j = i + Number(el.dataset.d);
    [levels[i], levels[j]] = [levels[j], levels[i]];
    render();
    $(`[data-act="move-level"][data-name="${CSS.escape(el.dataset.name)}"][data-i="${j}"][data-d="${el.dataset.d}"]`)?.focus();
  },
  "paste-labels": (x, el) => {
    const a = levelsOf(x, el.dataset.name);
    openDialog({
      title: `Etiquetas de «${a.label}»`, foot: "Poner etiquetas",
      body: `<p class="muted">Una por línea, con el código delante: <code>1 = Azul</code>. También vale copiar dos columnas de Excel. Si pegas solo los nombres, se asignan en el orden de la tabla.</p>
        <label class="field"><span>Etiquetas</span><textarea id="pasted" rows="10"></textarea></label>`,
      onSubmit: (d) => {
        const lines = $("#pasted", d).value.split(/\r?\n/).map((t) => t.trim()).filter(Boolean);
        if (!lines.length) throw new Error("Pega al menos una etiqueta.");
        const codes = new Map(a.levels.map((l, i) => [l.value, i]));
        // El código puede contener el separador, así que se busca el código más largo que encaje.
        const pairs = lines.map((t) => {
          const code = [...codes.keys()].filter((c) => t.startsWith(c) && /^\s*[\t=:;,|]|^\s+[-–]\s|^[.)]\s/.test(t.slice(c.length))).sort((p, q) => q.length - p.length)[0];
          return code === undefined ? null : [codes.get(code), t.slice(code.length).replace(/^\s*[\t=:;,|.)–-]\s*/, "").trim()];
        });
        const found = pairs.filter((p) => p && p[1]);
        if (!found.length && lines.length !== a.levels.length) throw new Error(`Ninguna línea empieza por un código de este atributo, y hay ${lines.length} líneas para ${a.levels.length} niveles.`);
        (found.length ? found : lines.map((t, i) => [i, t])).forEach(([i, text]) => Object.assign(a.levels[i], { label: text, edited: true }));
        render();
        toast(found.length && found.length < lines.length ? `Puestas ${found.length} de ${lines.length}; el resto no coincide con ningún código. Falta guardar.` : "Etiquetas puestas. Revísalas y guarda los cambios.");
      },
    });
  },
  "save-levels": async (x, el) => {
    const a = levelsOf(x, el.dataset.name);
    await api("POST", `${base(x)}/levels`, {
      name: a.name, label: a.label, continuous: a.continuous, unit: a.unit, level_order: a.levels.map((l) => l.value),
      level_labels: Object.fromEntries(a.levels.filter((l) => l.label.trim() && l.label !== l.value).map((l) => [l.value, l.label.trim()])),
    });
    return afterDataChange(x, `Niveles de «${a.label}» guardados.`);
  },
};
export const checkChanges = {
  "level-label": (x, el) => { Object.assign(levelsOf(x, el.dataset.name).levels[Number(el.dataset.i)], { label: el.value, edited: true }); },
  "level-continuous": (x, el) => { levelsOf(x, el.dataset.name).continuous = el.checked; render(); },
  "level-unit": (x, el) => {
    const unit = Number(el.value);
    if (!(unit > 0)) { el.value = levelsOf(x, el.dataset.name).unit; return toast("Tiene que ser un número mayor que cero."); }
    levelsOf(x, el.dataset.name).unit = unit;
    return render();
  },
  "codebook-file": (x, el) => (el.files[0] ? openCodebook(x, el.files[0]) : undefined),
  "level-attr": (x, el) => { levelsOf(x, el.dataset.name).label = el.value; },
};

// ==================== Resultados ====================
const multiple = (x) => !isChoice(x) && (x.many ?? !x.draft.outcome_column);

// Valores iniciales de la vista: hacen falta ya en el primer pintado.
function viewDefaults(x) {
  x.tab ??= "effects";
  x.off ??= [];
  x.baselines ??= {};
  x.method ??= "ols";
  x.outcomes ??= x.draft.outcome_column ? [x.draft.outcome_column] : [];
}

export async function enterResults(x) {
  viewDefaults(x);
  if (x.tab === "tables") await loadTables(x); else await loadEffects(x);
}

async function loadEffects(x) {
  if (x.effects || x.effectsError) return;
  const attributes = x.draft.attributes.map((a) => a.name).filter((n) => !x.off.includes(n));
  if (!attributes.length) { x.effectsError = "Marca al menos un atributo en «Opciones»."; return; }
  if (multiple(x) && !x.outcomes.length) return;
  try {
    if (x.groupBy && !multiple(x)) {
      const g = await api("POST", `/api/groups/${S.sid}/${x.info.id}`, { column: x.groupBy, method: x.method, attributes, baselines: x.baselines });
      x.effects = { ...g, skipped: g.skipped.map((s) => ({ outcome_label: s.group, reason: s.reason })) };
    } else if (isChoice(x)) x.effects = { results: [await api("POST", `/api/amce/${S.sid}/${x.info.id}`, { method: x.method, attributes, baselines: x.baselines })], skipped: [] };
    else if (multiple(x)) x.effects = await api("POST", `/api/vignette/${S.sid}/${x.info.id}/battery`, { outcome_columns: x.outcomes, attributes, baselines: x.baselines });
    else x.effects = { results: [await api("POST", `/api/vignette/${S.sid}/${x.info.id}/estimate`, { attributes, baselines: x.baselines })], skipped: [] };
  } catch (err) {
    x.effectsError = err.message;
  }
}

async function loadTables(x) {
  if (x.tables) return;
  if (isChoice(x)) x.tables = await api("GET", `/api/amce/${S.sid}/${x.info.id}/crosstab`);
  else if (x.outcomes.length) x.tables = await api("POST", `/api/vignette/${S.sid}/${x.info.id}/crosstab`, { outcome_columns: x.outcomes });
}

function outcomePicker(x) {
  const search = (x.search || "").toLowerCase();
  const skip = new Set([x.draft.respondent_id, ...x.draft.attributes.map((a) => a.column)]);
  const list = S.columns.filter((c) => !skip.has(c.name));
  return `<label class="field" style="max-width:340px"><span>Buscar</span><input type="search" data-input="search" value="${esc(x.search || "")}"></label>
    <div class="checks" style="margin-top:8px">${list.map((c) => `<label class="check" data-search="${esc(S.label(c.name).toLowerCase())}"${S.label(c.name).toLowerCase().includes(search) ? "" : " hidden"}><input type="checkbox" data-outcome value="${esc(c.name)}"${x.outcomes.includes(c.name) ? " checked" : ""}>${esc(S.label(c.name))}</label>`).join("")}</div>
    <div class="actions"><button type="button" class="btn btn--main" data-act="use-outcomes">Comparar las marcadas</button></div>`;
}
const pickerFold = (x) => `<details class="fold" data-fold="outcomes"${x.folds?.outcomes || !x.outcomes.length ? " open" : ""}><summary>Preguntas que se comparan<span>${x.outcomes.length ? esc(x.outcomes.slice(0, 3).map((c) => S.label(c)).join(", ")) + (x.outcomes.length > 3 ? "…" : "") : "ninguna"}</span></summary><div class="fold__body">${outcomePicker(x)}</div></details>`;

function optionsFold(x) {
  const levels = x.summary.attribute_coverage || {};
  const method = isChoice(x) ? `<div class="field" style="margin-bottom:18px"><span>Qué calcular</span><div><div class="seg" role="group" aria-label="Qué calcular">
      <button type="button" data-act="method" data-v="ols" aria-pressed="${x.method === "ols"}">AMCE (probabilidad)</button>
      <button type="button" data-act="method" data-v="clogit" aria-pressed="${x.method === "clogit"}">Logit condicional</button></div></div>
      <small>${x.method === "ols" ? "Recomendado: efectos en puntos de probabilidad." : "Coeficientes en log-odds. No son el AMCE."}</small></div>` : "";
  return `<details class="fold" data-fold="options"${x.folds?.options ? " open" : ""}><summary>Opciones<span>${isChoice(x) ? "método, " : ""}atributos y niveles de referencia</span></summary><div class="fold__body">${method}
    <div class="scroll"><table><thead><tr><th>Incluir</th><th class="left">Comparar con (referencia)</th></tr></thead><tbody>${x.draft.attributes.map((a) => {
      const all = levels[a.name]?.levels || [];
      return `<tr><td><label class="check"><input type="checkbox" data-chg="toggle-attr" value="${esc(a.name)}"${x.off.includes(a.name) ? "" : " checked"}>${esc(a.label)}</label></td>
        <td class="left">${a.continuous ? `<span class="muted">Número: ${stepText(a.unit)}</span>` : `<select data-chg="baseline" data-name="${esc(a.name)}" aria-label="Referencia de ${esc(a.label)}">${optionList(all.map((l) => [l, l]), x.baselines[a.name] ?? all[0] ?? "")}</select>`}</td></tr>`;
    }).join("")}</tbody></table></div></div></details>`;
}

// Comparar el mismo efecto entre grupos de personas (mujeres y hombres, tramos de edad…).
function groupsFold(x) {
  const skip = new Set([x.draft.respondent_id, x.draft.weight_column, x.draft.outcome_column, ...x.draft.attributes.map((a) => a.column)]);
  const list = S.columns.filter((c) => !skip.has(c.name)).map((c) => [c.name, S.label(c.name)]);
  return `<details class="fold" data-fold="groups"${x.folds?.groups ? " open" : ""}><summary>Comparar entre grupos de personas<span>${x.groupBy ? esc(S.label(x.groupBy)) : "todas juntas"}</span></summary><div class="fold__body">
    <p class="muted">Calcula los efectos en cada grupo, por ejemplo por sexo, y comprueba si son distintos. Una cantidad como la edad se parte en tres tramos.</p>
    <label class="field"><span>Separar por</span><select data-chg="group-by">${optionList([["", "Todas juntas"], ...list], x.groupBy || "")}</select></label></div></details>`;
}
function groupsCard(e) {
  const p = (v) => `p ${v < 0.001 ? "< 0,001" : `= ${fmtP(v)}`}`;
  const rows = e.test.map((t) => `<li>${t.p_value < 0.05 ? `El efecto de <strong>${esc(t.label)}</strong> no es igual en todos los grupos (${p(t.p_value)}).` : `<strong>${esc(t.label)}</strong>: no se aprecia que el efecto cambie (${p(t.p_value)}).`}</li>`).join("");
  return `<section class="card about"><h2>¿Cambia el efecto según «${esc(e.label)}»?</h2>${rows ? `<ul>${rows}</ul><p class="muted" style="margin-top:8px">Cada prueba compara todos los niveles del atributo a la vez. Que un efecto sea significativo en un grupo y no en otro no basta para decir que son distintos: fíjate en esta prueba.</p>` : `<p>No hay dos grupos con datos suficientes para compararlos.</p>`}${e.n_without_group ? `<p class="muted">${plural(e.n_without_group, "fila no tiene", "filas no tienen")} ese dato y no cuentan.</p>` : ""}</section>`;
}

const LEGEND = `<div class="legend">
  <button type="button" data-act="color" data-v="sig" title="Cambiar el color"><i style="border-color:var(--chart-sig);background:var(--chart-sig)"></i>Significativo</button>
  <button type="button" data-act="color" data-v="nonsig" title="Cambiar el color"><i style="border-color:var(--chart-nonsig)"></i>No significativo</button>
  <button type="button" data-act="color" data-v="baseline" title="Cambiar el color"><i style="border-color:var(--chart-baseline);background:var(--chart-baseline)"></i>Referencia</button>
  <button type="button" class="link" data-act="reset-colors">Colores originales</button></div>`;

const titleOf = (r) => (r.group ? `${r.group}: ${baseTitle(r)}` : baseTitle(r));
const baseTitle = (r) => (r.scale === "logodds" ? "Logit condicional" : r.scale === "share" ? `AMCE sobre «${r.outcome_label}»: % que responde «${r.outcome_coding.positive}»` : r.scale === "outcome" ? `AMCE sobre «${r.outcome_label}»` : "AMCE: qué hace que se elija un perfil");

export function effectCells(r) {
  const s = SCALES[r.scale];
  const odds = r.scale === "logodds";
  const headers = ["Atributo", "Nivel", s.col, ...(odds ? ["OR"] : []), "Error estándar", "IC 95%", "p"];
  const byKey = new Map(r.coefficients.map((c) => [`${c.attribute}\u0000${c.level}`, c]));
  const rows = r.plot_rows.map((row) => {
    if (row.is_baseline) return [row.attribute_label, row.level, "Referencia", ...(odds ? ["1,00"] : []), "—", "—", "—"];
    const c = byKey.get(`${row.attribute}\u0000${row.level}`);
    return [row.attribute_label, row.level, fmt(row.estimate * s.k, s.d), ...(odds ? [fmt(row.odds_ratio, 2)] : []), fmt(c.std_err * s.k, s.d),
      `${fmt(row.ci_low * s.k, s.d)} a ${fmt(row.ci_high * s.k, s.d)}`, fmtP(row.p_value)];
  });
  return { headers, rows, sig: r.plot_rows.map((row) => row.significant_at_05) };
}

function effectCard(r, shared) {
  const t = effectCells(r);
  const note = (r.weight ? `<p class="muted">Ponderado con «${esc(r.weight.label)}».</p>` : "")
    + (r.outcome_coding?.kind === "ordinal" ? `<p class="muted">Puntuado por orden: ${r.outcome_coding.levels.map((v, i) => `${i + 1} = ${esc(v)}`).join(", ")}. <button type="button" class="link" data-act="ordinal" data-v="${esc(r.outcome_column || "")}" data-on="0">No puntuar</button></p>` : "");
  const fit = r.scale === "share"
    ? `${plural(r.n, "valoración", "valoraciones")} de ${plural(r.n_respondents, "persona", "personas")} · responde eso el ${fmt(100 * r.outcome_mean, 1)}% · R² ${fmt(r.r_squared, 3)}`
    : r.scale === "outcome"
    ? `${plural(r.n, "valoración", "valoraciones")} de ${plural(r.n_respondents, "persona", "personas")} · media ${fmt(r.outcome_mean, 2)} · R² ${fmt(r.r_squared, 3)}`
    : `${plural(r.n_choice_sets, "elección", "elecciones")} de ${plural(r.n_respondents, "persona", "personas")}${r.r_squared !== undefined ? ` · R² ${fmt(r.r_squared, 3)}` : ` · log-verosimilitud ${fmt(r.log_likelihood, 1)}`}`;
  return `<section class="card"><div class="card__head"><div><h2>${esc(titleOf(r))}</h2><p class="muted">${fit}</p>${note}</div></div>
    <p class="headline">${rich(r.explanation[0].items[0])}</p>
    <div class="scroll">${effectsChart(r.plot_rows, r.scale, titleOf(r), shared)}</div>${LEGEND}
    <details class="fold" style="margin:18px 0 0" open><summary>Tabla</summary><div class="fold__body"><div class="scroll"><table><thead><tr>${t.headers.map((h, i) => `<th${i === 1 ? ' class="left"' : ""}>${h}</th>`).join("")}</tr></thead><tbody>${t.rows.map((row, k) => `<tr class="${t.sig[k] ? "is-sig" : ""}">${row.map((c, i) => `<td${i === 1 ? ' class="left"' : ""}>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div></div></details></section>`;
}

function effectsTab(x) {
  const mode = isChoice(x) ? "" : `<div class="seg" role="group" aria-label="Preguntas" style="margin-bottom:12px">
    <button type="button" data-act="many" data-v="0" aria-pressed="${!multiple(x)}"${x.draft.outcome_column ? "" : " disabled"}>Una pregunta</button><button type="button" data-act="many" data-v="1" aria-pressed="${multiple(x)}">Varias preguntas</button></div>`;
  const top = mode + (multiple(x) ? pickerFold(x) : groupsFold(x)) + optionsFold(x);
  if (x.effectsError) return `${top}<div class="notice notice--error"><span class="notice__icon">!</span><div><strong>No se ha podido calcular</strong><p>${esc(x.effectsError)}</p></div><div class="notice__side"><button type="button" class="btn btn--sm" data-act="${x.groupBy ? "all-together" : "open-options"}">${x.groupBy ? "Ver todas juntas" : "Abrir opciones"}</button></div></div>`;
  if (!x.effects) return `${top}<p class="empty">Marca una o varias preguntas para ver cómo cambian.</p>`;
  const skipped = x.effects.skipped.map((s) => noticeHtml({
    severity: "info", title: `«${s.outcome_label}» no se ha calculado`, detail: s.reason,
    how: s.levels?.length ? `Orden que se usaría: ${s.levels.map((v, i) => `${i + 1} = ${v}`).join(", ")}.` : "",
  }, s.levels?.length ? `<button type="button" class="btn btn--sm" data-act="ordinal" data-v="${esc(s.outcome_column)}" data-on="1">Sí, tienen ese orden</button>` : "")).join("");
  return top + (x.effects.test ? groupsCard(x.effects) : "") + skipped + x.effects.results.map((r) => effectCard(r, x.effects.test ? x.effects.results.flatMap((k) => k.plot_rows) : undefined)).join("");
}

// ---------- Descriptivos ----------
function tableFold(headers, rows) {
  return `<details class="fold" style="margin:14px 0 0"><summary>Tabla</summary><div class="fold__body"><div class="scroll"><table data-export><thead><tr>${headers.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div></div></details>`;
}

function choiceTableCard(t, nProfiles) {
  const picked = t.percentages.Elegido || {};
  const chance = 100 / nProfiles;
  const items = t.group_levels.map((g) => ({ label: g, value: picked[g] || 0, text: `${fmt(picked[g] || 0, 1)}%`, tip: `${g}\nElegido ${int(t.counts.Elegido?.[g] || 0)} de ${int(t.column_totals[g])} veces` }));
  const max = Math.min(100, Math.max(chance * 1.25, ...items.map((i) => i.value)) * 1.05);
  return `<section class="card"><h2>${esc(t.group_label)}</h2><p class="muted" style="margin-bottom:10px">Porcentaje de veces que se eligió un perfil con cada nivel${t.weighted ? ", ponderado" : ""}</p>
    <div class="scroll">${barsChart(items, { title: `${t.group_label}: porcentaje elegido`, max, mark: { value: chance, label: `${fmt(chance, chance % 1 ? 1 : 0)}% (azar)` } })}</div>
    ${tableFold(["Nivel", "Elegido", "Veces mostrado", "% elegido"], t.group_levels.map((g) => [g, int(t.counts.Elegido?.[g] || 0), int(t.column_totals[g]), `${fmt(picked[g] || 0, 1)}%`]))}</section>`;
}

function vignetteTableCard(t) {
  const title = `${t.outcome_label} según ${t.group_label}`;
  if (!t.n) return `<section class="card"><h2>${esc(title)}</h2><p class="muted">No hay casos con los dos datos.</p></section>`;
  const s = t.numeric_summary;
  let chart = "";
  if (s && t.row_levels.length > 2) {
    const items = t.group_levels.map((g) => ({ label: g, value: s[g].mean, text: fmt(s[g].mean, 2), tip: `${g}\nMedia ${fmt(s[g].mean, 2)} · mediana ${fmt(s[g].median, 1)}\nDesviación típica ${fmt(s[g].sd, 2)} · n = ${int(s[g].n)}` }));
    if (items.every((i) => i.value >= 0)) chart = `<p class="muted" style="margin-bottom:8px">Media de cada grupo${t.weighted ? ", ponderada" : ""}</p><div class="scroll">${barsChart(items, { title: `${title} (media)`, max: Math.max(...items.map((i) => i.value)) * 1.05 || 1 })}</div>`;
    const means = tableFold(["Grupo", "Media", "Mediana", "Desviación típica", "n"], [...t.group_levels, "__total__"].map((g) => [g === "__total__" ? "Total" : g, fmt(s[g].mean, 2), fmt(s[g].median, 1), fmt(s[g].sd, 2), int(s[g].n)]));
    if (t.row_levels.length > 25) return `<section class="card"><h2>${esc(title)}</h2>${chart}${means}</section>`;
    chart += means;
  }
  const cells = `<div class="scroll"><table data-export><thead><tr><th>${esc(t.outcome_label)}</th>${t.group_levels.map((g) => `<th>${esc(g)}</th>`).join("")}</tr></thead><tbody>${t.row_levels.map((r) => `<tr><th>${esc(r)}</th>${t.group_levels.map((g) => `<td class="heat-cell" style="--v:${t.percentages[r][g].toFixed(1)}">${fmt(t.percentages[r][g], 1)}% (${int(t.counts[r][g])})</td>`).join("")}</tr>`).join("")}<tr><th>Total</th>${t.group_levels.map((g) => `<td>${int(t.column_totals[g])}</td>`).join("")}</tr></tbody></table></div>`;
  return `<section class="card"><h2>${esc(title)}</h2>${chart}${chart ? `<details class="fold" style="margin:10px 0 0"><summary>Distribución de respuestas</summary><div class="fold__body">${cells}</div></details>` : cells}</section>`;
}

function multiResponseFold(x) {
  const items = (x.multi ??= [{ column: "", label: "" }]);
  const r = x.multiResult;
  const block = (title, rows, n) => `<h3 class="group-title">${esc(title)} <span class="muted">(${plural(n, "fila", "filas")})</span></h3><div class="scroll"><table data-export><thead><tr><th>Opción</th><th>n</th><th>% que la marca</th></tr></thead><tbody>${rows.map((o) => `<tr><td>${esc(o.label)}</td><td>${int(o.n)}</td><td>${o.pct_of_cases === null ? "—" : `${fmt(o.pct_of_cases, 1)}%`}</td></tr>`).join("")}</tbody></table></div>`;
  return `<details class="fold" data-fold="multi"${x.folds?.multi ? " open" : ""}><summary>Pregunta de respuesta múltiple<span>una columna por opción</span></summary><div class="fold__body">
    <p class="muted">Para preguntas en las que se podían marcar varias opciones. Añade la columna de cada opción. Una celda vacía, un 0 o un «No» cuentan como no marcada.</p>
    ${items.map((it, i) => `<div class="row" style="margin-bottom:8px"><label class="field"><span>Columna</span><select data-chg="multi" data-i="${i}" data-key="column">${columnOptions(it.column, "Sin elegir")}</select></label><label class="field"><span>Nombre de la opción</span><input type="text" data-chg="multi" data-i="${i}" data-key="label" value="${esc(it.label)}"></label><button type="button" class="btn btn--quiet btn--sm" data-act="multi-remove" data-i="${i}">Quitar</button></div>`).join("")}
    <div class="row"><button type="button" class="btn btn--sm" data-act="multi-add">Añadir opción</button>
    <label class="field"><span>Separar por</span><select data-chg="multi-group">${optionList([["", "Sin separar"], ...x.draft.attributes.map((a) => [a.name, a.label])], x.multiGroup || "")}</select></label>
    <button type="button" class="btn btn--main" data-act="multi-run">Calcular</button></div>
    ${r ? block("Todas las respuestas", r.overall, r.base_n) + (r.by_group ? Object.entries(r.by_group).map(([g, v]) => block(`${r.group_label}: ${g}`, v.rows, v.base_n)).join("") : "") : ""}</div></details>`;
}

function tablesTab(x) {
  if (isChoice(x)) return x.tables.tables.map((t) => choiceTableCard(t, x.tables.n_profiles)).join("");
  return pickerFold(x) + (x.tables ? x.tables.tables.map(vignetteTableCard).join("") : `<p class="empty">Marca una o varias preguntas para compararlas.</p>`) + multiResponseFold(x);
}

export function resultsPage(x) {
  viewDefaults(x);
  const tab = x.tab || "effects";
  const loading = tab === "tables" ? isChoice(x) && !x.tables : !x.effects && !x.effectsError && !(multiple(x) && !(x.outcomes || []).length);
  const about = tab === "tables" ? x.tables : x.effects?.results.length;
  return `<div class="page-head"><div><h1>Resultados</h1><p class="muted">${esc(x.info.name)}</p></div>${about ? `<button type="button" class="btn" data-act="about">Sobre tus datos</button>` : ""}</div>
    ${x.dirty ? `<div class="notice notice--info"><span class="notice__icon">i</span><div><strong>Has cambiado el diseño sin confirmarlo</strong><p>Estos resultados son del diseño anterior.</p></div><div class="notice__side"><button type="button" class="btn btn--sm" data-act="goto-step" data-step="design">Ir al diseño</button></div></div>` : ""}
    <div class="tabs" role="tablist"><button type="button" role="tab" data-act="tab" data-v="tables" aria-selected="${tab === "tables"}">Descriptivos</button><button type="button" role="tab" data-act="tab" data-v="effects" aria-selected="${tab === "effects"}">Efectos</button></div>
    ${loading ? `<p class="busy">Calculando…</p>` : tab === "tables" ? tablesTab(x) : effectsTab(x)}`;
}

async function recalc(x) {
  x.effects = null;
  x.effectsError = null;
  await loadEffects(x);
  render();
}

export const resultActs = {
  ordinal: async (x, el) => {
    const on = el.dataset.on === "1";
    const folds = x.folds;
    await api("POST", `/api/vignette/${S.sid}/${x.info.id}/ordinal`, { column: el.dataset.v || x.draft.outcome_column, ordinal: on });
    await hydrate(x.info.id);
    await refresh();
    active().folds = folds;
    await setStep("results");
    toast(on ? "Las respuestas se puntúan por su orden." : "Ya no se puntúan por su orden.", undoLast());
  },
  tab: async (x, el) => { x.tab = el.dataset.v; render(); await enterResults(x); render(); },
  "all-together": (x) => { x.groupBy = ""; return recalc(x); },
  method: (x, el) => { x.method = el.dataset.v; return recalc(x); },
  many: (x, el) => { x.many = el.dataset.v === "1"; if (x.many) x.folds = { ...x.folds, outcomes: true }; return recalc(x); },
  "open-options": (x) => { x.folds = { ...x.folds, options: true }; render(); },
  "use-outcomes": async (x) => {
    x.outcomes = $$("[data-outcome]:checked").map((c) => c.value);
    if (!x.outcomes.length) return toast("Marca al menos una pregunta.");
    x.tables = null;
    x.folds = { ...x.folds, outcomes: false };
    if (x.tab === "tables") { x.effects = null; await loadTables(x); return render(); }
    return recalc(x);
  },
  about: (x) => {
    const parts = x.tab === "tables" ? [["", x.tables.explanation]] : x.effects.results.map((r) => [x.effects.results.length > 1 ? r.group || r.outcome_label : "", r.explanation]);
    const section = (list) => list.map((s) => `<section><h3>${esc(s.title)}</h3><ul>${s.items.map((t) => `<li>${rich(t)}</li>`).join("")}</ul></section>`).join("");
    // Con varias preguntas, lo propio de cada una va delante y lo común, una sola vez.
    const body = parts.length === 1 ? section(parts[0][1]) : parts.map(([name, list]) => `<h2>${esc(name)}</h2>${section(list.slice(0, 1))}`).join("") + section(parts[0][1].slice(2));
    openDialog({ title: "Sobre tus datos", wide: true, body: `<div class="about" style="display:grid;gap:18px">${body}</div>` });
  },
  "multi-add": (x) => { x.multi.push({ column: "", label: "" }); render(); },
  "multi-remove": (x, el) => { x.multi.splice(Number(el.dataset.i), 1); if (!x.multi.length) x.multi.push({ column: "", label: "" }); render(); },
  "multi-run": async (x) => {
    const items = x.multi.filter((i) => i.column).map((i) => ({ column: i.column, label: i.label || S.label(i.column) }));
    if (!items.length) return toast("Elige al menos una columna.");
    x.multiResult = await api("POST", `/api/vignette/${S.sid}/${x.info.id}/multi-response`, { items, group_attribute: x.multiGroup || null });
    return render();
  },
};
export const resultChanges = {
  "group-by": (x, el) => { x.groupBy = el.value; return recalc(x); },
  "toggle-attr": (x, el) => { x.off = el.checked ? x.off.filter((n) => n !== el.value) : [...x.off, el.value]; return recalc(x); },
  baseline: (x, el) => { x.baselines[el.dataset.name] = el.value; return recalc(x); },
  multi: (x, el) => { x.multi[Number(el.dataset.i)][el.dataset.key] = el.value; },
  "multi-group": (x, el) => { x.multiGroup = el.value; },
};
