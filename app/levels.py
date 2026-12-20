"""Niveles de un atributo: cómo se escriben, en qué orden van y cuáles se agrupan.

Un mismo nivel puede llegar escrito de varias formas según el formato del
fichero: una columna entera con huecos pasa a decimal ("35" -> "35.0"), y
SPSS guarda cualquier número como decimal. `canonical` deja una única forma,
tanto para mostrar los niveles como para cruzar respuestas y diseño.

Las ediciones del usuario (etiqueta, orden, agrupación) viven en el mapeo de
cada atributo (`level_labels`, `level_order`), nunca en los datos originales.
Dos niveles con la misma etiqueta quedan agrupados en uno.
"""
import math
import re

import pandas as pd

_NUMBER_RE = re.compile(r"-?\d+(\.\d+)?")
_WHOLE_DECIMAL_RE = re.compile(r"(-?\d+)\.0+")


def canonical(value) -> str:
    text = str(value).strip()
    m = _WHOLE_DECIMAL_RE.fullmatch(text)
    return m.group(1) if m else text


def canonical_series(series: pd.Series) -> pd.Series:
    """Texto canónico por fila; los perdidos siguen siendo perdidos."""
    out = pd.Series(None, index=series.index, dtype=object)
    present = series.notna()
    uniques = {v: canonical(v) for v in series[present].unique()}
    out[present] = series[present].astype(object).map(uniques)
    return out


_LEADING_NUMBER_RE = re.compile(r"\s*([-−]?\d+(?:[.,]\d+)*)(.*)", re.DOTALL)
_RANGE_RE = re.compile(r"\s*(?:[-–—/_]|a|to|y|and)\s*\d", re.IGNORECASE)
_THOUSANDS_RE = re.compile(r"[-−]?\d{1,3}([.,]\d{3})+")


def read_number(value) -> float | None:
    """Número que encabeza un texto: "30 años" -> 30, "10 Muy buena" -> 10.

    Un intervalo ("18-24") no es un número, y leerlo como 18 daría un
    resultado falso: devuelve None. En un texto con unidades, "1.200 €" son
    mil doscientos.
    """
    text = canonical(value)
    try:
        number = float(text)
        return number if math.isfinite(number) else None
    except ValueError:
        pass
    m = _LEADING_NUMBER_RE.fullmatch(text)
    if not m or _RANGE_RE.match(m.group(2)):
        return None
    digits, rest = m.group(1).replace("−", "-"), m.group(2).strip()
    marks = digits.count(".") + digits.count(",")
    if _THOUSANDS_RE.fullmatch(digits) and (rest or marks > 1) and not ("." in digits and "," in digits):
        digits = digits.replace(".", "").replace(",", "")
    elif marks > 1:  # "1.234,5" o "1,234.5": el último signo es el decimal
        cut = max(digits.rfind("."), digits.rfind(","))
        digits = digits[:cut].replace(".", "").replace(",", "") + "." + digits[cut + 1:]
    return float(digits.replace(",", "."))


def to_numbers(series: pd.Series) -> pd.Series:
    """Número de cada fila; lo que no se puede leer como número queda vacío."""
    text = canonical_series(series)
    numbers = {v: read_number(v) for v in text.dropna().unique()}
    return pd.to_numeric(text.map(numbers), errors="coerce").astype(float)


def natural_sort_key(value: str):
    return (0, float(value), "") if _NUMBER_RE.fullmatch(value) else (1, 0.0, value)


def category_levels(series: pd.Series) -> list[str]:
    """Niveles presentes en los datos. Si la columna trae un orden propio
    (etiquetas de SPSS/Stata, o el que haya fijado el usuario) se respeta;
    si no, orden numérico o alfabético."""
    observed = {canonical(v) for v in series.dropna().unique()}
    if isinstance(series.dtype, pd.CategoricalDtype) and series.cat.ordered:
        ordered = dict.fromkeys(canonical(c) for c in series.cat.categories)
        return [c for c in ordered if c in observed]
    return sorted(observed, key=natural_sort_key)


def source_order(columns: list[pd.Series]) -> list[str]:
    """Orden común de un atributo repartido en varias columnas (una por tarea
    y perfil). Al unirlas, pandas pierde el orden de las categorías."""
    order: dict[str, None] = {}
    loose: set[str] = set()
    for col in columns:
        if isinstance(col.dtype, pd.CategoricalDtype) and col.cat.ordered:
            order.update(dict.fromkeys(canonical(c) for c in col.cat.categories))
        else:
            loose |= {canonical(v) for v in col.dropna().unique()}
    rest = sorted((v for v in loose if v not in order), key=natural_sort_key)
    return [*order, *rest]


def apply_levels(series: pd.Series, attr, order: list[str] | None = None) -> pd.Series:
    """Aplica orden, etiquetas y agrupación de `attr` y devuelve una
    categórica ordenada (o números, si el atributo es continuo). `attr` puede
    no tener ediciones."""
    text = canonical_series(series)
    if getattr(attr, "continuous", False):
        # La etiqueta manda: así un código 1 etiquetado «30 años» vale 30.
        edits = {k: v for k, v in attr.level_labels.items() if v and v.strip()}
        return to_numbers(text.map(lambda v: edits.get(v, v) if isinstance(v, str) else None))
    present = set(text.dropna().unique())
    base = order if order is not None else source_order([series])
    wanted = list(getattr(attr, "level_order", None) or [])
    full = [v for v in dict.fromkeys([*wanted, *base]) if v in present]
    labels = {k: v.strip() for k, v in (getattr(attr, "level_labels", None) or {}).items() if v and v.strip()}
    categories = list(dict.fromkeys(labels.get(v, v) for v in full))
    values = text.map(lambda v: labels.get(v, v) if isinstance(v, str) else None)
    return pd.Series(pd.Categorical(values, categories=categories, ordered=True), index=series.index)


def level_table(series: pd.Series, attr, order: list[str] | None = None) -> list[dict]:
    """Filas para el editor de niveles: valor original, etiqueta y casos."""
    text = canonical_series(series)
    counts = text.value_counts()
    base = order if order is not None else source_order([series])
    full = [v for v in dict.fromkeys([*(attr.level_order or []), *base]) if v in counts.index]
    rows = []
    for v in full:
        label = attr.level_labels.get(v) or v
        rows.append({"value": v, "label": label, "n": int(counts[v]), "number": read_number(label)})
    return rows


MAX_NUMERIC_GROUPS = 10


def grouped(series: pd.Series) -> pd.Series:
    """Para tablas descriptivas: un atributo continuo con muchos valores se
    reparte en cinco tramos con un número parecido de casos."""
    if isinstance(series.dtype, pd.CategoricalDtype) or not pd.api.types.is_numeric_dtype(series) or series.nunique() <= MAX_NUMERIC_GROUPS:
        return series
    bins = pd.qcut(series, 5, labels=False, duplicates="drop")
    limits = series.groupby(bins).agg(["min", "max"])
    names = {i: f"{r['min']:.10g}" if r["min"] == r["max"] else f"{r['min']:.10g} a {r['max']:.10g}" for i, r in limits.iterrows()}
    return pd.Series(pd.Categorical(bins.map(names), categories=list(names.values()), ordered=True), index=series.index)
