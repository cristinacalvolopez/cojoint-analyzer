// Gráficos en SVG y su descarga (PNG, SVG, imagen de tabla).
import { $$, download, esc, fmt, fmtP } from "./util.js";

// Cómo se expresa cada tipo de efecto: unidad del eje y de la tabla.
export const SCALES = {
  probability: { k: 100, d: 1, axis: "Efecto sobre la probabilidad de ser elegido (puntos)", col: "Efecto (puntos)", unit: "puntos" },
  logodds: { k: 1, d: 2, axis: "Coeficiente del logit condicional (log-odds)", col: "Log-odds", unit: "log-odds" },
  share: { k: 100, d: 1, axis: "Efecto sobre el porcentaje que responde eso (puntos)", col: "Efecto (puntos)", unit: "puntos" },
  outcome: { k: 1, d: 2, axis: "Efecto sobre el resultado (puntos de su escala)", col: "Efecto", unit: "puntos" },
};

const short = (text, max) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);
const labelWidth = (labels) => Math.min(250, Math.max(120, ...labels.map((l) => Math.min(l.length, 34) * 7.1 + 26)));

function niceTicks(min, max, count = 6) {
  const raw = (max - min) / count;
  const pow = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * pow).find((s) => s >= raw);
  const ticks = [];
  for (let t = Math.ceil(min / step) * step; t <= max + step * 1e-6; t += step) ticks.push(Math.abs(t) < step * 1e-6 ? 0 : t);
  const digits = Math.max(0, Math.ceil(-Math.log10(step) - 1e-9)) + (String(step / pow).includes(".5") && step < 10 ? 1 : 0);
  return { ticks, digits: Math.min(digits, 4) };
}

// `shared`: filas de todos los gráficos que se comparan, para que usen el mismo eje.
export function effectsChart(rows, scaleName, title, shared = rows) {
  const s = SCALES[scaleName];
  const left = labelWidth(rows.map((r) => r.level));
  const width = 860, right = 24, rowH = 28, headH = 32, top = 8;
  const values = shared.flatMap((r) => (r.ci_low === null ? [0] : [r.ci_low * s.k, r.ci_high * s.k]));
  let min = Math.min(0, ...values), max = Math.max(0, ...values);
  const pad = (max - min) * 0.06 || 1;
  min -= pad; max += pad;
  const x = (v) => left + ((v - min) / (max - min)) * (width - left - right);

  let y = top, body = "", last = null;
  for (const r of rows) {
    if (r.attribute !== last) {
      y += headH;
      body += `<text class="t-attr" x="0" y="${y - 10}">${esc(short(r.attribute_label, 60))}</text>`;
      last = r.attribute;
    }
    const cy = y + rowH / 2;
    const cls = r.is_baseline ? "base" : r.significant_at_05 ? "sig" : "nonsig";
    const tip = r.is_baseline ? `${r.level}\nNivel de referencia`
      : `${r.level}: ${fmt(r.estimate * s.k, s.d)} ${s.unit}\nIC 95%: ${fmt(r.ci_low * s.k, s.d)} a ${fmt(r.ci_high * s.k, s.d)}\np ${fmtP(r.p_value).replace(/^(?!<)/, "= ")}`;
    body += `<g class="${cls}"><text x="12" y="${cy + 4}">${esc(short(r.level, 34))}${r.is_baseline ? " (ref.)" : ""}</text>`;
    if (!r.is_baseline) body += `<line class="ci" x1="${x(r.ci_low * s.k)}" x2="${x(r.ci_high * s.k)}" y1="${cy}" y2="${cy}"/>`;
    body += `<circle class="pt" cx="${x(r.estimate * s.k)}" cy="${cy}" r="5"/><rect class="hit" x="0" y="${y}" width="${width}" height="${rowH}" data-tip="${esc(tip)}"/></g>`;
    y += rowH;
  }
  const { ticks, digits } = niceTicks(min, max);
  const axis = ticks.map((t) => `<line class="${t === 0 ? "zero" : "grid"}" x1="${x(t)}" x2="${x(t)}" y1="${top}" y2="${y}"/><text class="t-axis" x="${x(t)}" y="${y + 17}" text-anchor="middle">${fmt(t, digits)}</text>`).join("");
  return `<svg class="chart" data-title="${esc(title)}" viewBox="0 0 ${width} ${y + 42}" width="${width}" role="img" aria-label="${esc(title)}. Los datos están en la tabla.">${axis}${body}<text class="t-axis" x="${(left + width - right) / 2}" y="${y + 37}" text-anchor="middle">${esc(s.axis)}</text></svg>`;
}

// Barras horizontales desde cero. `items`: [{label, value, text, tip}]
export function barsChart(items, { title, max, mark, axis }) {
  const left = labelWidth(items.map((i) => i.label));
  const width = 760, right = 92, rowH = 30, top = mark ? 24 : 6;
  const x = (v) => left + (v / max) * (width - left - right);
  const bottom = top + items.length * rowH;
  let values = "";
  let body = items.map((it, i) => {
    const y = top + i * rowH + 5, w = Math.max(x(it.value) - left, 0), r = Math.min(4, w);
    values += `<text x="${(mark ? width - right : x(it.value)) + 8}" y="${y + 14}">${esc(it.text)}</text>` +
      `<rect class="hit" x="0" y="${y - 5}" width="${width}" height="${rowH}" data-tip="${esc(it.tip)}"/>`;
    return `<text x="0" y="${y + 14}">${esc(short(it.label, 34))}</text>` +
      `<path class="column" d="M${left} ${y}h${w - r}a${r} ${r} 0 0 1 ${r} ${r}v${20 - 2 * r}a${r} ${r} 0 0 1 ${-r} ${r}h${-(w - r)}z"/>`;
  }).join("");
  body = `<line class="zero" x1="${left}" x2="${left}" y1="${top}" y2="${bottom}"/>${body}`;
  if (mark) body += `<line class="zero" stroke-dasharray="4 4" x1="${x(mark.value)}" x2="${x(mark.value)}" y1="${top - 4}" y2="${bottom}"/><text class="t-axis" x="${x(mark.value)}" y="${top - 10}" text-anchor="middle">${esc(mark.label)}</text>`;
  body += values;
  if (axis) body += `<text class="t-axis" x="${left}" y="${bottom + 18}">${esc(axis)}</text>`;
  return `<svg class="chart" data-title="${esc(title)}" viewBox="0 0 ${width} ${bottom + (axis ? 26 : 8)}" width="${width}" role="img" aria-label="${esc(title)}. Los datos están en la tabla.">${body}</svg>`;
}

// ---------- Descarga ----------
// Fuera de la página el SVG pierde la hoja de estilos: se copian los estilos ya resueltos.
const STYLE_PROPS = ["fill", "stroke", "stroke-width", "stroke-linecap", "stroke-dasharray", "font-family", "font-size", "font-weight"];
const NS = "http://www.w3.org/2000/svg";

function combine(svgs) {
  const sizes = svgs.map((s) => s.viewBox.baseVal);
  const pad = 24, titleH = 34, width = Math.max(...sizes.map((b) => b.width)) + pad * 2;
  const out = document.createElementNS(NS, "svg");
  const ink = getComputedStyle(document.body);
  let y = pad;
  svgs.forEach((svg, i) => {
    const title = document.createElementNS(NS, "text");
    Object.entries({ x: pad, y: y + 16, "font-size": 17, "font-weight": 600, "font-family": ink.fontFamily, fill: ink.color }).forEach(([k, v]) => title.setAttribute(k, v));
    title.textContent = svg.dataset.title;
    out.append(title);
    const copy = svg.cloneNode(true);
    const from = $$("*", svg), to = $$("*", copy);
    from.forEach((node, j) => {
      const cs = getComputedStyle(node);
      STYLE_PROPS.forEach((p) => to[j].setAttribute(p, cs.getPropertyValue(p)));
      to[j].removeAttribute("class");
    });
    $$("[data-tip]", copy).forEach((n) => n.remove());
    const g = document.createElementNS(NS, "g");
    g.setAttribute("transform", `translate(${pad} ${y + titleH})`);
    g.append(...copy.childNodes);
    out.append(g);
    y += titleH + sizes[i].height + pad;
  });
  const bg = document.createElementNS(NS, "rect");
  Object.entries({ width, height: y, fill: getComputedStyle(document.documentElement).getPropertyValue("--surface-raised").trim() }).forEach(([k, v]) => bg.setAttribute(k, v));
  out.prepend(bg);
  Object.entries({ xmlns: NS, width, height: y, viewBox: `0 0 ${width} ${y}` }).forEach(([k, v]) => out.setAttribute(k, v));
  return new XMLSerializer().serializeToString(out);
}

export function saveSvg(svgs, name) {
  download(new Blob([combine(svgs)], { type: "image/svg+xml" }), `${name}.svg`);
}

export function savePng(markup, name) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(new Blob([markup], { type: "image/svg+xml" }));
    const img = new Image();
    img.onload = () => {
      const canvas = Object.assign(document.createElement("canvas"), { width: img.width * 2, height: img.height * 2 });
      const ctx = canvas.getContext("2d");
      ctx.scale(2, 2);
      ctx.drawImage(img, 0, 0);
      URL.revokeObjectURL(url);
      canvas.toBlob((blob) => { if (blob) { download(blob, `${name}.png`); resolve(); } else reject(new Error("La imagen es demasiado grande.")); });
    };
    img.onerror = () => reject(new Error("No se ha podido crear la imagen."));
    img.src = url;
  });
}
export const savePngCharts = (svgs, name) => savePng(combine(svgs), name);

// Tabla como imagen, dibujada con texto SVG (un <table> incrustado no se puede convertir a PNG).
export function tableMarkup(headers, rows) {
  const css = getComputedStyle(document.documentElement);
  const color = (n) => css.getPropertyValue(n).trim();
  const font = getComputedStyle(document.body).fontFamily.replace(/"/g, "'");
  const ctx = document.createElement("canvas").getContext("2d");
  ctx.font = `600 14px ${font}`;
  const widths = headers.map((h, i) => Math.ceil(Math.max(...[h, ...rows.map((r) => r[i])].map((t) => ctx.measureText(String(t)).width))) + 24);
  const width = widths.reduce((a, b) => a + b, 0), rowH = 30, height = rowH * (rows.length + 1);
  const lineOf = (cells, r, bold) => {
    let x = 0;
    return cells.map((t, i) => {
      const at = i < 2 ? x + 12 : x + widths[i] - 12;
      x += widths[i];
      return `<text x="${at}" y="${r * rowH + 20}" text-anchor="${i < 2 ? "start" : "end"}" font-size="14" font-weight="${bold ? 600 : 400}" fill="${color(bold ? "--text-muted" : "--text-primary")}">${esc(t)}</text>`;
    }).join("") + `<line x1="0" x2="${width}" y1="${(r + 1) * rowH}" y2="${(r + 1) * rowH}" stroke="${color("--gridline")}"/>`;
  };
  return `<svg xmlns="${NS}" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" font-family="${font}"><rect width="${width}" height="${height}" fill="${color("--surface-raised")}"/>${lineOf(headers, 0, true)}${rows.map((r, i) => lineOf(r, i + 1, false)).join("")}</svg>`;
}

// ---------- Colores del gráfico, a elección del usuario ----------
const COLOR_KEY = "cojoint-chart-colors";
const readColors = () => { try { return JSON.parse(localStorage.getItem(COLOR_KEY)) || {}; } catch (_e) { return {}; } };
export function loadColors() {
  const saved = readColors();
  ["sig", "nonsig", "baseline"].forEach((k) => {
    if (saved[k]) document.documentElement.style.setProperty(`--chart-${k}`, saved[k]);
    else document.documentElement.style.removeProperty(`--chart-${k}`);
  });
}
export function pickColor(key) {
  const ctx = document.createElement("canvas").getContext("2d");
  ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(`--chart-${key}`).trim();
  const input = Object.assign(document.createElement("input"), { type: "color", value: ctx.fillStyle });
  input.addEventListener("input", () => { localStorage.setItem(COLOR_KEY, JSON.stringify({ ...readColors(), [key]: input.value })); loadColors(); });
  input.click();
}
export function resetColors() { localStorage.removeItem(COLOR_KEY); loadColors(); }
