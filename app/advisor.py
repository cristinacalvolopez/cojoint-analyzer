"""Primer vistazo al archivo: qué experimentos contiene, cómo configurarlos y
qué falta. Todo son propuestas: no cambia nada hasta que el usuario acepta.

Se apoya en tres pistas que no dependen del tema del estudio:
- la forma de los nombres (una rejilla tarea × perfil × atributo);
- quién tiene dato en cada columna (las preguntas de un experimento hecho a una
  parte de la muestra solo están rellenas para esa parte);
- el reparto de los valores (una versión asignada al azar sale equilibrada).
"""
import re
from itertools import permutations

import numpy as np
import pandas as pd
from scipy import stats

from .design_join import _tokens, suggest_task_profile_columns
from .levels import canonical, canonical_series, natural_sort_key, to_numbers
from .longform import detect_long
from .mapping import infer_choice_value_map, looks_like_missing_value
from .review import suspicious_codes
from .vignette import _SCALE_META_SUFFIX_RE, coerce_scale_numeric
from .weights import read_weights

_ID_WORDS = {"id", "key", "caseid", "respondent", "respondente", "folio", "idnum", "uuid", "guid", "numericalid",
             "identificador", "participante", "participant", "panelista", "encuestado", "persona", "responseid"}
_WEIGHT_RE = re.compile(r"(^|[^a-z])(peso|pesos|pond|ponderaci[oó]n|ponderador|weight|weights|wgt|wt|factor_?exp\w*)([^a-z]|$)", re.I)
_CHOICE_WORDS = ["eleccion", "elegido", "elegida", "choice", "chosen", "winner", "seleccion", "elige", "prefiere", "preferencia", "pref"]
_VERSION_WORDS = {"version", "bloque", "block", "cuestionario", "vers", "deck", "plan"}
_SPLIT_WORDS = {"experimento", "experiment", "modulo", "module", "submuestra", "split", "rama", "estudio", "study"}
_STIMULUS_WORDS = {
    "texto", "text", "foto", "fotografia", "photo", "imagen", "image", "vineta", "vignette", "version", "tratamiento", "treatment", "treat",
    "condicion", "condition", "cond", "estimulo", "stimulus", "escenario", "scenario", "mensaje", "message", "anuncio", "frame", "framing",
    "encuadre", "arm", "brazo", "mostrado", "mostrada", "shown", "asignado", "asignada", "aleatorio", "random", "experimental", "relato", "video", "cartel",
}
_LEVEL_RE = re.compile(r"(texto|text|foto\w*|photo|imagen|image|versi[oó]n|vi[ñn]eta|vignette|condici[oó]n|condition|tratamiento|treatment|"
                       r"escenario|scenario|mensaje|message|v[ií]deo|anuncio)\s*[a-z0-9]{1,2}\b", re.I)
_PERSON_WORDS = {"sexo", "sex", "gender", "genero", "edad", "age", "zona", "region", "provincia", "pais", "country", "device", "dispositivo", "estudios"}
_YES_NO = {"si", "no", "yes", "0", "1", "true", "false"}
MAX_EXPERIMENTS = 12


def _plural(n: int, one: str, many: str) -> str:
    return f"{n:,} {one if n == 1 else many}".replace(",", ".")


class _Column:
    """Lo que hace falta saber de una columna, calculado una sola vez."""

    def __init__(self, name: str, series: pd.Series, label: str, position: int):
        self.name, self.label, self.position = name, label, position
        text = canonical_series(series)
        self.text = text.where(text.notna() & (text.fillna("").str.strip() != ""))
        self.valid = self.text.notna().to_numpy()
        self.n = int(self.valid.sum())
        counts = self.text.value_counts()
        self.counts = counts[[not looks_like_missing_value(v) for v in counts.index]] if len(counts) <= 200 else counts
        self.levels = list(self.counts.index)
        self.words = set(_tokens(name))
        self.series = series

    @property
    def title(self) -> str:
        return self.label if self.label and len(self.label) <= 60 else self.name

    def balanced(self, p_min: float = 0.001, ratio: float = 1.8) -> bool:
        c = self.counts.to_numpy()
        return len(c) >= 2 and c.min() > 0 and c.max() / c.min() <= ratio and stats.chisquare(c).pvalue > p_min

    def is_scale(self) -> bool:
        if _SCALE_META_SUFFIX_RE.search(self.name) or len(self.levels) < 5:
            return False
        numbers = coerce_scale_numeric(self.text[self.valid & ~self.text.map(lambda v: isinstance(v, str) and looks_like_missing_value(v)).to_numpy()])
        return bool(numbers.notna().mean() > 0.98 and numbers.nunique() >= 5)


# ---------- Rejillas tarea × perfil × atributo ----------

_PROFILE_SETS = [("a", "b", "c", "d"), ("1", "2", "3", "4"), ("izquierda", "derecha"), ("izq", "der"), ("izq", "dcha"), ("left", "right")]


def _profiles_ok(values: set[str]) -> bool:
    low = {v.casefold() for v in values}
    return 2 <= len(low) <= 4 and any(low == set(s[: len(low)]) for s in _PROFILE_SETS if len(low) <= len(s))


def _raw_tokens(name: str) -> list[str]:
    return re.findall(r"[^\W\d_]+|\d+", name)


def find_grids(columns: list[str]) -> list[dict]:
    """Conjuntos de columnas cuyo nombre lleva la tarea, el perfil y el
    atributo, en cualquier orden: cj1_A_color, color_1_A, perfil2_tarea3_color…"""
    tokens = {c: _raw_tokens(c) for c in columns}
    free, grids = list(columns), []
    while len(grids) < MAX_EXPERIMENTS:
        best = None
        for from_end in (False, True):
            for t, p in permutations(range(4), 2):
                groups: dict[tuple, dict[tuple[str, str], str]] = {}
                for c in free:
                    tk = tokens[c][::-1] if from_end else tokens[c]
                    if len(tk) <= max(t, p) + (0 if len(tk) > 2 else 1) or not tk[t].isdigit():
                        continue
                    rest = tuple(x for i, x in enumerate(tk) if i not in (t, p))
                    groups.setdefault(rest[::-1] if from_end else rest, {})[(tk[t], tk[p])] = c
                shapes: dict[tuple, dict[tuple, dict]] = {}
                for rest, cells in groups.items():
                    tasks, profiles = {k[0] for k in cells}, {k[1] for k in cells}
                    both_numbers = all(x.isdigit() for x in profiles)
                    if (len(tasks) >= 2 and _profiles_ok(profiles) and len(cells) == len(tasks) * len(profiles)
                            and not (both_numbers and len(tasks) <= len(profiles))):
                        shapes.setdefault((frozenset(tasks), frozenset(profiles)), {})[rest] = cells
                for (tasks, profiles), attrs in shapes.items():
                    # Dos experimentos pueden compartir forma (cj1_A_x, ej1_A_x): se separan
                    # si cada prefijo reúne varios atributos.
                    stems: dict[str, dict] = {}
                    for rest, cells in attrs.items():
                        stems.setdefault(rest[0], {})[rest] = cells
                    parts = list(stems.values()) if len(stems) > 1 and all(len(s) > 1 for s in stems.values()) else [attrs]
                    for part in parts:
                        letters = not all(x.isdigit() for x in profiles)
                        score = (sum(len(c) for c in part.values()), letters)
                        if best is None or score > best["score"]:
                            best = {"score": score, "tasks": sorted(tasks, key=natural_sort_key), "profiles": sorted(profiles), "attrs": part}
        if best is None:
            break
        shared = set.intersection(*(set(r) for r in best["attrs"])) if len(best["attrs"]) > 1 else set()
        attributes = []
        for rest, cells in best["attrs"].items():
            name = "_".join(x for x in rest if x not in shared) or "_".join(rest)
            by_task: dict[str, dict[str, str]] = {}
            for (task, profile), column in cells.items():
                by_task.setdefault(task, {})[profile] = column
            attributes.append({"name": name, "columns": by_task})
        used = {c for cells in best["attrs"].values() for c in cells.values()}
        grids.append({"tasks": best["tasks"], "profiles": best["profiles"], "attributes": attributes, "columns": used})
        free = [c for c in free if c not in used]
    return grids


def _families(columns: list[str]) -> dict[tuple, dict[str, str]]:
    """Columnas que solo se diferencian en un número: TAREA_1, TAREA_2…"""
    out: dict[tuple, dict[str, str]] = {}
    for c in columns:
        parts = re.split(r"(\d+)", c)
        for i in range(1, len(parts), 2):
            out.setdefault((*parts[:i], None, *parts[i + 1:]), {})[str(int(parts[i]))] = c
    return {k: v for k, v in out.items() if len(v) >= 2}


def _choice_for(df: pd.DataFrame, families: dict, grid: dict) -> tuple[dict[str, str], dict[str, str]]:
    wanted = {t: str(int(t)) for t in grid["tasks"]}
    found = []
    for key, family in families.items():
        if not set(wanted.values()) <= set(family) or set(family.values()) & grid["columns"]:
            continue
        columns = {t: family[n] for t, n in wanted.items()}
        value_map, unknown = infer_choice_value_map(df, columns, grid["profiles"])
        if unknown or set(value_map.values()) != set(grid["profiles"]):
            continue
        text = "".join(_tokens("".join(x or "" for x in key)))
        rank = next((i for i, w in enumerate(_CHOICE_WORDS) if w in text), len(_CHOICE_WORDS))
        found.append((rank, columns, value_map))
    if not found:
        return {}, {}
    _, columns, value_map = min(found, key=lambda f: f[0])
    return columns, value_map


# ---------- Utilidades comunes ----------


def _find_id(cols: dict[str, _Column], n_rows: int) -> str | None:
    unique = [c for c in cols.values() if c.n == n_rows and c.text.nunique() == n_rows]
    named = [c for c in unique if c.words & _ID_WORDS or "".join(_tokens(c.name)) in _ID_WORDS]
    if named:
        return named[0].name
    repeated = [c for c in cols.values() if c.name.casefold() in _ID_WORDS and c.n == n_rows and c.text.nunique() > 1]
    if repeated:
        return repeated[0].name
    first = next((c for c in unique if c.position == 0 and not pd.api.types.is_float_dtype(c.series)), None)
    return first.name if first else None


def _find_weights(df: pd.DataFrame, cols: dict[str, _Column]) -> tuple[list[str], str | None]:
    names, natural = [], []
    for c in cols.values():
        if not (_WEIGHT_RE.search(c.name) or (len(c.label) < 60 and _WEIGHT_RE.search(c.label))) or len(c.levels) < 3:
            continue
        try:
            w = read_weights(df, c.name)
        except ValueError:
            continue
        names.append(c.name)
        if 0.7 <= w.mean() <= 1.4:  # un peso muestral ronda 1; 70 sería el peso corporal
            natural.append(c.name)
    return names, natural[0] if len(natural) == 1 else None


def _find_filter(df: pd.DataFrame, cols: dict[str, _Column], mask: np.ndarray) -> dict | None:
    """La columna que separa a quienes hicieron este experimento, si existe."""
    best = None
    for c in cols.values():
        if not 2 <= len(c.counts) <= MAX_EXPERIMENTS or c.n < len(df):
            continue
        share = pd.Series(mask).groupby(c.text.to_numpy()).mean()
        inside = share[share > 0]
        if inside.empty or len(inside) == len(share) or inside.min() < 0.5:
            continue
        chosen = c.text.isin(inside.index).to_numpy()
        quality = (mask[chosen].mean() + 0.2 * bool(c.words & _SPLIT_WORDS), -len(c.counts))
        if quality[0] >= 0.8 and (best is None or quality > best[0]):
            values = sorted(df[c.name][chosen].astype(str).unique(), key=natural_sort_key)
            best = (quality, {"column": c.name, "values": values})
    return best[1] if best else None


def _name_for(flt: dict | None, cols: dict[str, _Column], fallback: str, used: set[str]) -> str:
    name = fallback
    if flt and len(flt["values"]) == 1:
        value = canonical(flt["values"][0])
        name = value if re.search(r"[^\W\d_]{3,}", value) else f"{cols[flt['column']].title} {value}"
    base, i = name, 2
    while name in used:
        name, i = f"{base} ({i})", i + 1
    used.add(name)
    return name


def _redundant(names: list[str], cols: dict[str, _Column], rows: np.ndarray) -> list[tuple[str, list[str]]]:
    """Columnas que se deducen de las demás (p. ej. «texto y foto» si ya están
    «texto» y «foto» por separado): con ellas el modelo no se puede calcular."""
    keep, dropped = list(names), []
    for name in sorted(names, key=lambda n: -len(cols[n].levels)):
        others = [n for n in keep if n != name]
        if not others:
            continue
        data = pd.DataFrame({n: cols[n].text[rows] for n in [*others, name]}).dropna()
        if len(data) and data.groupby(others)[name].nunique().max() == 1:
            keep.remove(name)
            dropped.append((name, others))
    return dropped


def _is_coded(levels: list[str]) -> bool:
    return len(levels) >= 2 and all(v.isdigit() for v in levels) and sorted(map(int, levels)) in (
        list(range(len(levels))), list(range(1, len(levels) + 1)))


# ---------- Propuestas ----------


def analyze(df: pd.DataFrame, labels: dict[str, str]) -> dict:
    df = df.reset_index(drop=True)
    n_rows = len(df)
    cols = {c: _Column(c, df[c], labels.get(c, c), i) for i, c in enumerate(df.columns)}
    long_spec = detect_long(df, labels)
    id_column = long_spec["id"] if long_spec else _find_id(cols, n_rows)
    weights, weight = _find_weights(df, cols)
    out = {
        "n_rows": n_rows, "n_cols": len(cols), "id_column": id_column,
        "n_people": int(cols[id_column].text.nunique()) if id_column else n_rows,
        "weights": weights, "weight": weight, "long": long_spec, "is_design": False,
        "proposals": [], "unresolved": [], "files": [], "multi": _multi_response(cols), "checks": _checks(df, cols, id_column, bool(long_spec)),
    }
    if long_spec:
        return out
    if _looks_like_design(df, cols, id_column):
        out["is_design"] = True
        return out

    taken = {x for x in (id_column, *weights) if x}
    proposals: list[dict] = []
    used_names: set[str] = set()
    coded: list[str] = []
    families = _families([c for c in cols if c not in taken and len(cols[c].levels) <= 12 and cols[c].n])

    for grid in find_grids([c for c in cols if c not in taken]):
        p = _embedded(df, cols, grid, families, used_names)
        if p:
            proposals.append(p)
            taken |= p.pop("_columns")
            coded += p.pop("_coded")
    for p in _external(df, cols, {k: v for k, v in families.items() if not set(v.values()) & taken}, taken, used_names):
        proposals.append(p)
        taken |= p.pop("_columns")
    split = {p["sample_filter"]["column"] for p in proposals if p["sample_filter"]}
    for p in _vignettes(df, cols, taken | split, used_names):
        proposals.append(p)
        taken |= p.pop("_columns")
        coded += p.pop("_coded")

    proposals.sort(key=lambda p: p["_position"])
    for i, p in enumerate(proposals):
        p["id"] = f"p{i}"
        del p["_position"]
        if p["mapping"] is not None:
            p["mapping"]["respondent_id"] = id_column
            p["mapping"]["weight_column"] = weight
    out["proposals"] = proposals[:MAX_EXPERIMENTS]
    out["unresolved"] = _unresolved(df, cols, proposals, taken)
    out["files"] = _files(proposals, weights, coded)
    return out


def _who(flt: dict | None, cols: dict[str, _Column]) -> str:
    if not flt:
        return "Lo hizo toda la muestra."
    return f"Lo hicieron solo las personas con «{cols[flt['column']].title}» = {', '.join(canonical(v) for v in flt['values'])}."


def _embedded(df, cols, grid, families, used_names) -> dict | None:
    attributes, coded = [], []
    for a in grid["attributes"]:
        cells = [cols[c] for by in a["columns"].values() for c in by.values()]
        union = set().union(*(set(c.levels) for c in cells))
        if len(union) < 2 or len(union) > 100 or np.mean([len(set(c.levels)) / len(union) for c in cells]) < 0.3:
            continue
        # Si las etiquetas solo cambian en la tarea y el perfil, su parte común es el nombre.
        common = {re.sub(r"\s*\(tarea .*?\)$", "", c.label) for c in cells}
        label = common.pop() if len(common) == 1 else a["name"]
        attributes.append({"name": a["name"], "label": label, "columns": a["columns"]})
        if _is_coded(list(union)):
            coded.append(label)
    if not attributes:
        return None
    choice, value_map = _choice_for(df, families, grid)
    letters = not all(p.isdigit() for p in grid["profiles"])
    if not choice and (not letters or len(attributes) < 2):
        return None  # puede ser cualquier batería de preguntas numeradas
    columns = {c for a in attributes for by in a["columns"].values() for c in by.values()} | set(choice.values())
    rows = np.any([cols[c].valid for c in (choice.values() or columns)], axis=0)
    flt = _find_filter(df, cols, rows) if rows.mean() < 0.98 else None
    t, p = len(grid["tasks"]), len(grid["profiles"])
    example = next(iter(attributes[0]["columns"][grid["tasks"][0]].values()))
    return {
        "kind": "conjoint", "sure": bool(choice), "name": _name_for(flt, cols, "Elección", used_names), "sample_filter": flt,
        "n_people": int(rows.sum()), "facts": [f"{t} tareas", f"{p} perfiles", _plural(len(attributes), "atributo", "atributos")],
        "details": [a["label"] for a in attributes],
        "why": [f"Hay columnas repetidas por tarea y por perfil, como «{example}».",
                f"La respuesta está en «{next(iter(choice.values()))}» y las demás tareas." if choice
                else "No he encontrado la columna que dice qué perfil se eligió en cada tarea: tendrás que indicarla.", _who(flt, cols)],
        "needs": None, "outcomes": [], "notes": [],
        "mapping": {"tasks": grid["tasks"], "profiles": grid["profiles"], "attributes": attributes,
                    "choice_columns": choice, "choice_value_map": value_map},
        "key_columns": sorted(c for a in attributes for by in a["columns"].values() for c in by.values()),
        "_columns": columns | grid["columns"], "_coded": coded, "_position": min(cols[c].position for c in columns),
    }


def _options_look_like_profiles(levels: list[str]) -> bool:
    """«Opción 1» y «Opción 2», «Perfil A» y «Perfil B»: mismo texto y distinto final."""
    parts = [re.fullmatch(r"(.*[^\W\d_]{3,}.*?)\s*([A-D]|\d)", v) for v in levels]
    return all(parts) and len({m.group(1).casefold() for m in parts}) == 1


def _external(df, cols, families, taken, used_names) -> list[dict]:
    out, done = [], set()
    versions = [c for c in cols.values() if c.name not in taken and c.words & _VERSION_WORDS and 2 <= len(c.levels) <= 500]
    for family in sorted(families.values(), key=len, reverse=True):
        members = [cols[c] for c in family.values()]
        if len(members) < 3 or {c.name for c in members} & done:
            continue
        options = members[0].levels
        if not 2 <= len(options) <= 4 or any(set(c.levels) != set(options) for c in members):
            continue
        rows = np.any([c.valid for c in members], axis=0)
        if np.mean([c.valid[rows].mean() for c in members]) < 0.7:
            continue
        named = _options_look_like_profiles(options)
        near = [v for v in versions if v.valid[rows].mean() > 0.95 and (v.valid.mean() - rows.mean()) < 0.05]
        bare = {v.casefold() for v in options} in ({"a", "b"}, {"1", "2"}, {"a", "b", "c"}, {"1", "2", "3"})
        if not (named or (bare and near)):
            continue
        done |= {c.name for c in members}
        flt = _find_filter(df, cols, rows) if rows.mean() < 0.98 else None
        version = max(near, key=lambda v: len(v.levels)) if near else None
        t, p = len(members), len(options)
        n_versions = len(version.levels) if version else None
        out.append({
            "kind": "conjoint_design", "sure": bool(named and version), "name": _name_for(flt, cols, "Elección", used_names),
            "sample_filter": flt, "n_people": int(rows.sum()),
            "facts": [f"{t} tareas", f"{p} perfiles", *([f"{n_versions} versiones"] if version else [])], "details": [],
            "why": [f"«{members[0].name}» y otras {t - 1} columnas guardan qué opción eligió cada persona ({', '.join(sorted(options))}).",
                    f"«{version.name}» dice qué versión vio cada una." if version else "No he encontrado la columna que dice qué versión vio cada una.",
                    "Las características de las opciones no están en este archivo.", _who(flt, cols)],
            "needs": {
                "title": "Necesitas el archivo del diseño",
                "text": "Sin él se sabe qué opción ganó, pero no cómo era. Suele tenerlo quien programó la encuesta.",
                "rows": f"Debe tener una fila por cada versión, tarea y perfil" + (f": {n_versions} × {t} × {p} = {n_versions * t * p:,} filas.".replace(",", ".") if version else "."),
                "columns": ["versión", "tarea", "perfil", "una columna por característica"],
            },
            "outcomes": [], "notes": ["Si el diseño cambia además por zona u otro grupo, habrá más filas y una columna que lo indique."],
            "mapping": None,
            "key_columns": [c.name for c in members],
            "_columns": {c.name for c in members} | ({version.name} if version else set()), "_position": members[0].position,
        })
    return out


def _vignettes(df, cols, taken, used_names) -> list[dict]:
    def usable(c: _Column) -> bool:
        return c.name not in taken and 2 <= len(c.levels) <= 12 and c.n >= 10 * len(c.levels) and c.n == int(c.counts.sum())

    def is_question(c: _Column) -> bool:
        return "?" in c.label or "¿" in c.label

    def hinted(c: _Column) -> bool:
        short_label = set(_tokens(c.label)) if not is_question(c) and len(c.label) <= 60 else set()
        return bool((c.words | short_label) & _STIMULUS_WORDS) or all(_LEVEL_RE.match(v) for v in c.levels) or any(v.casefold() == "control" for v in c.levels)

    found = {c.name for c in cols.values() if usable(c) and not is_question(c) and hinted(c) and c.balanced()}
    # Una columna pegada a otra versión, repartida por igual entre las mismas personas, suele ser otra parte del estímulo.
    order = list(cols.values())
    for step in (1, -1):
        for c in order[::step]:
            before = c.position - step
            if (c.name not in found and 0 <= before < len(order) and order[before].name in found and usable(c) and not is_question(c)
                    and len(c.levels) <= 6 and not c.words & _PERSON_WORDS and not {"".join(_tokens(v)) for v in c.levels} <= _YES_NO
                    and not c.is_scale() and np.array_equal(c.valid, order[before].valid) and c.balanced(0.05, 1.5)):
                found.add(c.name)

    # Mismas personas = mismo experimento, salvo que haya preguntas entre medias.
    groups: list[list[_Column]] = []
    for c in sorted((cols[n] for n in found), key=lambda c: c.position):
        last = groups[-1] if groups else None
        if last and np.array_equal(last[0].valid, c.valid):
            between = order[last[-1].position + 1: c.position]
            if not any(b.is_scale() and b.name not in taken for b in between):
                last.append(c)
                continue
        groups.append([c])

    out = []
    for g, group in enumerate(groups):
        rows = group[0].valid
        flt = _find_filter(df, cols, rows) if rows.mean() < 0.98 else None
        base = cols[flt["column"]].text.isin([canonical(v) for v in flt["values"]]).to_numpy() if flt else rows
        dropped = _redundant([c.name for c in group], cols, rows)
        attributes = [c for c in group if c.name not in {d[0] for d in dropped}]
        stop = next((h[0].position for h in groups[g + 1:] if np.array_equal(h[0].valid, rows)), len(order))
        later = [c for c in order[group[-1].position + 1: stop] if c.name not in taken and c.name not in found and len(c.levels) >= 2]
        if rows.mean() < 0.98:  # solo preguntas hechas a estas personas
            own = [c for c in later if c.n and not c.valid[~base].any()]
            later = own or later
        later = [c for c in later if not _SCALE_META_SUFFIX_RE.search(c.name)]
        scales = [c for c in later if c.is_scale()]
        others = [c for c in later if c not in scales and len(c.levels) <= 12]
        questions = sorted([*scales, *others], key=lambda c: c.position)
        main = next((c for c in scales if len(c.levels) <= 101), None) or next((c for c in others if len(c.levels) == 2), None)
        notes = [f"He dejado fuera «{name}» porque repite lo que ya dicen {' y '.join(f'«{o}»' for o in others_)}."
                 for name, others_ in dropped]
        out.append({
            "kind": "vignette", "sure": bool(main and all(hinted(c) for c in attributes)), "name": _name_for(flt, cols, "Viñeta", used_names),
            "sample_filter": flt, "n_people": int(rows.sum()),
            "facts": [_plural(len(attributes), "característica", "características"), _plural(len(questions), "pregunta", "preguntas")],
            "details": [f"{c.title}: {', '.join(sorted(c.levels, key=natural_sort_key)[:6])}" for c in attributes],
            "why": [f"{' y '.join(f'«{c.name}»' for c in attributes)} {'reparten' if len(attributes) > 1 else 'reparte'} a las personas en grupos de tamaño parecido, como un sorteo.",
                    _who(flt, cols)],
            "needs": None, "notes": notes + ([] if main else ["No he encontrado una pregunta con escala. Elige tú qué se analiza."]),
            "outcomes": [{"name": c.name, "label": c.label} for c in questions[:40]],
            "mapping": {"outcome_column": main.name if main else None, "outcome_label": main.label if main else "",
                        "attributes": [{"name": c.name, "label": c.title, "column": c.name} for c in attributes]},
            "key_columns": [c.name for c in attributes],
            "_columns": {c.name for c in group} | {c.name for c in questions if flt},
            "_coded": [c.title for c in attributes if _is_coded(c.levels)], "_position": group[0].position,
        })
    return out


def _unresolved(df, cols, proposals, taken) -> list[dict]:
    """Grupos de personas que parecen de otro experimento que no se reconoce."""
    out = []
    splits = {p["sample_filter"]["column"] for p in proposals if p["sample_filter"]}
    splits |= {c.name for c in cols.values() if c.words & _SPLIT_WORDS and 2 <= len(c.levels) <= MAX_EXPERIMENTS and c.n == len(df)}
    for name in splits:
        covered = {v for p in proposals if p["sample_filter"] and p["sample_filter"]["column"] == name for v in p["sample_filter"]["values"]}
        for value, n in df[name].astype(str).value_counts().items():
            if value not in covered and n:
                out.append({"column": name, "title": cols[name].title, "value": value, "shown": canonical(value), "n": int(n)})
    return out


def _files(proposals, weights, coded) -> list[dict]:
    out = []
    waiting = [p["name"] for p in proposals if p["needs"]]
    if waiting:
        out.append({"id": "design", "required": True, "title": "Archivo del diseño",
                    "text": f"Hace falta para calcular {', '.join(f'«{n}»' for n in waiting)}. Súbelo en su propuesta."})
    if coded:
        out.append({"id": "codebook", "required": False, "title": "Libro de códigos",
                    "text": f"Los niveles de {', '.join(f'«{c}»' for c in dict.fromkeys(coded))} son números. Si tienes sus nombres, podrás cargarlos en «Comprobar»."})
    if not weights and proposals:
        out.append({"id": "weight", "required": False, "title": "Peso",
                    "text": "No hay ninguna columna que parezca un peso. Si tu muestra se ponderó y lo tienes aparte, añádelo en «Variables»."})
    return out


def _looks_like_design(df, cols, id_column) -> bool:
    if id_column or len(df) > 20_000 or len(cols) > 40:
        return False
    s = suggest_task_profile_columns(df)
    t, p = s["design_task_column"], s["design_profile_column"]
    named = {"set", "tarea", "screen", "pantalla", "task", "escenario", "posicion", "posición", "perfil", "profile", "position", "alternativa"}
    if not t or not p or t.casefold() not in named or p.casefold() not in named:
        return False
    sizes = df.groupby([t, p], observed=True).size()
    return bool(sizes.nunique() == 1 and len(sizes) == df[t].nunique() * df[p].nunique())


def _multi_response(cols: dict[str, _Column]) -> list[dict]:
    """Preguntas con una columna de sí/no por opción."""
    binary = [c for c in cols if 1 <= len(cols[c].levels) <= 2 and {v.casefold() for v in cols[c].levels} <= _YES_NO | {"sí"}]
    out, used = [], set()
    for key, family in sorted(_families(binary).items(), key=lambda kv: -len(kv[1])):
        members = [cols[c] for c in sorted(family.values(), key=lambda c: cols[c].position)]
        near = members[-1].position - members[0].position <= 2 * len(members)
        if len(members) < 3 or not near or used & set(family.values()) or any(not np.array_equal(c.valid, members[0].valid) for c in members):
            continue
        used |= set(family.values())
        stem = "".join(key[:key.index(None)]).rstrip("_#.- ") or members[0].name
        out.append({"name": stem, "columns": [c.name for c in members]})
    return out


def _checks(df, cols, id_column, is_long) -> list[dict]:
    out = []

    def add(severity, title, detail):
        out.append({"severity": severity, "title": title, "detail": detail})

    def names(items: list[str]) -> str:
        return ", ".join(f"«{c}»" for c in items[:6]) + (f" y {len(items) - 6} más" if len(items) > 6 else "")

    if not id_column:
        add("info", "No hay una columna que identifique a cada persona", "Cada fila se tratará como una persona distinta.")
    elif not is_long and cols[id_column].text.duplicated().any():
        add("info", "Hay varias filas por persona", f"«{id_column}» se repite. Los errores se calcularán agrupando por persona.")
    repeated = int(df.duplicated().sum()) if len(df) * len(cols) <= 5_000_000 else 0
    if repeated:
        add("warning", "Hay filas idénticas", f"{_plural(repeated, 'fila es copia', 'filas son copia')} exacta de otra. Comprueba si el archivo se duplicó.")
    empty = [c.name for c in cols.values() if not c.n]
    if empty:
        add("info", "Hay columnas vacías", names(empty) + ".")
    constant = [c.name for c in cols.values() if c.n == len(df) and len(c.counts) == 1]
    if constant:
        add("info", "Hay columnas con un solo valor", f"{names(constant)}. No sirven para comparar.")
    odd = []
    for c in cols.values():
        if c.name != id_column and 3 <= len(c.counts) <= 40:
            codes = suspicious_codes(c.text)
            if codes:
                odd.append(f"«{c.name}» ({', '.join(codes)})")
    if odd:
        add("warning", "Hay códigos que pueden ser «no contesta»", "; ".join(odd[:6]) + ("…" if len(odd) > 6 else "") + ". Si lo son, quítalos en «Comprobar».")
    return out
