// Dibujos propios. Usan los colores del tema, así que sirven en claro y oscuro.

const card = (x, y, w, h, on) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="7" fill="var(--surface-raised)" stroke="${on ? "var(--series-1)" : "var(--baseline)"}" stroke-width="${on ? 3 : 1.5}"/>`;
const person = (x, y, color) => `<circle cx="${x}" cy="${y}" r="9" fill="${color}"/><path d="M${x - 15} ${y + 27}a15 14 0 0 1 30 0z" fill="${color}"/>`;
const line = (x, y, w, c = "var(--gridline)") => `<rect x="${x}" y="${y}" width="${w}" height="6" rx="3" fill="${c}"/>`;
const check = (x, y) => `<circle cx="${x}" cy="${y}" r="11" fill="var(--series-1)"/><path d="M${x - 5} ${y}l4 4 6-8" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>`;
const svg = (w, h, body) => `<svg viewBox="0 0 ${w} ${h}" aria-hidden="true">${body}</svg>`;
const cell = (x, y, w, t, fill = "var(--surface-raised)") => `<rect x="${x}" y="${y}" width="${w}" height="20" fill="${fill}" stroke="var(--baseline)"/><text x="${x + w / 2}" y="${y + 14}" font-size="10.5" text-anchor="middle" fill="var(--text-primary)">${t}</text>`;
const head = "color-mix(in srgb, var(--series-1) 18%, var(--surface-raised))";

export const art = {
  choice: svg(260, 130,
    card(34, 10, 84, 110, true) + person(76, 34, "var(--series-1)") + line(50, 74, 52) + line(50, 87, 40) + line(50, 100, 48) + check(116, 12) +
    card(142, 10, 84, 110) + person(184, 34, "var(--baseline)") + line(158, 74, 44) + line(158, 87, 52) + line(158, 100, 36)),
  vignette: svg(260, 130,
    card(76, 4, 108, 76) + line(90, 18, 80) + line(90, 31, 66) + line(90, 44, 76) + line(90, 57, 50) +
    `<line x1="50" y1="104" x2="210" y2="104" stroke="var(--baseline)" stroke-width="3" stroke-linecap="round"/>` +
    [50, 90, 130, 170, 210].map((x) => `<circle cx="${x}" cy="104" r="${x === 170 ? 9 : 4}" fill="${x === 170 ? "var(--series-1)" : "var(--baseline)"}"/>`).join("") +
    `<text x="50" y="127" font-size="11" text-anchor="middle" fill="var(--text-muted)">0</text><text x="210" y="127" font-size="11" text-anchor="middle" fill="var(--text-muted)">10</text>`),
  oneFile: svg(260, 130,
    cell(16, 24, 46, "id", head) + cell(62, 24, 62, "cj1_A_color", head) + cell(124, 24, 62, "cj1_B_color", head) + cell(186, 24, 58, "cj1_elige", head) +
    [["R1", "rojo", "azul", "A"], ["R2", "azul", "rojo", "B"], ["R3", "rojo", "rojo", "A"]].map((r, i) =>
      cell(16, 44 + i * 20, 46, r[0]) + cell(62, 44 + i * 20, 62, r[1]) + cell(124, 44 + i * 20, 62, r[2]) + cell(186, 44 + i * 20, 58, r[3])).join("")),
  twoFiles: svg(260, 130,
    `<text x="10" y="18" font-size="11.5" fill="var(--text-muted)">Respuestas</text>` + cell(10, 26, 34, "id", head) + cell(44, 26, 52, "versión", head) +
    [["R1", "2"], ["R2", "1"], ["R3", "2"]].map((r, i) => cell(10, 46 + i * 20, 34, r[0]) + cell(44, 46 + i * 20, 52, r[1])).join("") +
    `<text x="142" y="18" font-size="11.5" fill="var(--text-muted)">Diseño</text>` + cell(142, 26, 52, "versión", head) + cell(194, 26, 58, "color", head) +
    [["1", "rojo"], ["2", "azul"], ["2", "rojo"]].map((r, i) => cell(142, 46 + i * 20, 52, r[0]) + cell(194, 46 + i * 20, 58, r[1])).join("") +
    `<path d="M96 56C118 56 118 76 140 76" fill="none" stroke="var(--series-1)" stroke-width="2.5"/><circle cx="96" cy="56" r="4" fill="var(--series-1)"/><circle cx="141" cy="76" r="4" fill="var(--series-1)"/>`),
  file: svg(72, 54, cell(2, 4, 34, "", head) + cell(36, 4, 34, "", head) + cell(2, 24, 34, "") + cell(36, 24, 34, "")
    + `<path d="M36 52V30m-8 8l8-8 8 8" fill="none" stroke="var(--series-1)" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>`),
  effects: svg(260, 130,
    `<line x1="120" y1="8" x2="120" y2="122" stroke="var(--text-muted)" stroke-width="1.5"/>` +
    [[120, 0, 22, "b"], [172, 22, 50, "s"], [104, 26, 78, "n"], [70, 20, 106, "s"]].map(([x, w, y, k]) =>
      `<line x1="${x - w}" x2="${x + w}" y1="${y}" y2="${y}" stroke="var(--chart-${k === "s" ? "sig" : "nonsig"})" stroke-width="2.5"/><circle cx="${x}" cy="${y}" r="6" stroke-width="2.5" stroke="var(--chart-${{ b: "baseline", s: "sig", n: "nonsig" }[k]})" fill="${k === "n" ? "var(--surface-raised)" : `var(--chart-${k === "b" ? "baseline" : "sig"})`}"/>`).join("")),
  miniChoice: svg(24, 18, `<rect x="1" y="2" width="9" height="14" rx="2" fill="var(--series-1)"/><rect x="14" y="2.75" width="8.5" height="12.5" rx="2" fill="none" stroke="var(--text-muted)" stroke-width="1.5"/>`),
  miniVignette: svg(24, 18, `<rect x="4" y="1.75" width="16" height="9" rx="2" fill="none" stroke="var(--text-muted)" stroke-width="1.5"/><path d="M3 15.5h18" stroke="var(--text-muted)" stroke-width="1.5"/><circle cx="15" cy="15.5" r="2.5" fill="var(--series-1)"/>`),
};
