"""Niveles de un atributo: cómo se escriben, en qué orden van y cuáles se agrupan.

Un mismo nivel puede llegar escrito de varias formas según el formato del
fichero: una columna entera con huecos pasa a decimal ("35" -> "35.0"), y
SPSS guarda cualquier número como decimal. `canonical` deja una única forma,
tanto para mostrar los niveles como para cruzar respuestas y diseño.

Las ediciones del usuario (etiqueta, orden, agrupación) viven en el mapeo de
cada atributo (`level_labels`, `level_order`), nunca en los datos originales.
Dos niveles con la misma etiqueta quedan agrupados en uno.
"""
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
    categórica ordenada. `attr` puede no tener ediciones."""
    text = canonical_series(series)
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
    return [{"value": v, "label": attr.level_labels.get(v) or v, "n": int(counts[v])} for v in full]
