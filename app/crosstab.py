"""Tablas descriptivas para conjuntos de tipo "viñeta": comparar cómo
cambian varias variables de resultado según el atributo del estímulo que le
tocó a cada entrevistado (p. ej. la calidad percibida, la utilidad del
producto, el precio considerado adecuado... todas por "Texto A" vs
"Texto B"), en vez de tener que elegir una única variable dependiente y
correr una regresión por cada una.

También cubre "conjuntos de respuesta múltiple": preguntas donde el
entrevistado puede marcar varias opciones a la vez, cada una guardada en su
propia columna binaria/casi-binaria (p. ej. "¿cuáles crees que son los
usos...?" con una columna por motivo, no vacía si se marcó ese motivo).
"""
import pandas as pd

from .levels import category_levels, canonical_series
from .vignette import coerce_scale_numeric


def _describe(values: pd.Series, weights: pd.Series) -> dict:
    """Media, mediana y desviación típica ponderadas (con pesos iguales, las de siempre)."""
    w = weights[values.index]
    w = w / w.mean()
    mean = float((values * w).sum() / w.sum())
    ordered = values.sort_values()
    position = w[ordered.index].cumsum()
    half = w.sum() / 2
    at = int(position.searchsorted(half * (1 - 1e-12)))
    median = float(ordered.iloc[at])
    if at + 1 < len(ordered) and abs(position.iloc[at] - half) < 1e-9 * half:
        median = (median + float(ordered.iloc[at + 1])) / 2
    sd = float(((w * (values - mean) ** 2).sum() / (len(values) - 1)) ** 0.5) if len(values) > 1 else None
    return {"n": int(len(values)), "mean": mean, "median": median, "sd": sd}


def build_crosstab(
    df: pd.DataFrame,
    outcome_column: str,
    outcome_label: str,
    group_column: str,
    group_label: str,
    weight_column: str | None = None,
) -> dict:
    """Tabla cruzada de `outcome_column` (filas) por `group_column` (columnas):
    recuento y porcentaje de columna, más un resumen numérico (media,
    mediana, desviación típica) si `outcome_column` se puede tratar como
    escala. Las filas de resultado se ordenan numéricamente si son un código
    de escala (0, 1, 2…) y, si no, por el orden en que aparecen en los datos.

    Con `weight_column`, los porcentajes y las medias van ponderados; los
    recuentos siguen siendo casos reales.
    """
    sub = df[[outcome_column, group_column]].copy()
    sub["__w"] = df[weight_column].astype(float) if weight_column else 1.0
    sub = sub[sub["__w"] > 0]
    sub = sub.dropna(subset=[group_column])
    sub[outcome_column] = sub[outcome_column].astype(object)
    sub = sub.dropna(subset=[outcome_column])

    if sub.empty:
        return {
            "outcome_column": outcome_column,
            "outcome_label": outcome_label,
            "group_column": group_column,
            "group_label": group_label,
            "group_levels": [],
            "row_levels": [],
            "counts": {},
            "percentages": {},
            "column_totals": {},
            "numeric_summary": None,
            "weighted": weight_column is not None,
            "n": 0,
        }

    outcome_str = canonical_series(sub[outcome_column])
    group_str = canonical_series(sub[group_column])

    counts = pd.crosstab(outcome_str, group_str)
    column_totals = counts.sum(axis=0)
    weights = sub["__w"]
    weighted = pd.crosstab(outcome_str, group_str, values=weights, aggfunc="sum").reindex_like(counts).fillna(0)
    percentages = weighted.div(weighted.sum(axis=0), axis=1) * 100

    group_levels = [g for g in category_levels(sub[group_column]) if g in counts.columns]
    numeric_outcome = coerce_scale_numeric(sub[outcome_column])
    is_numeric = numeric_outcome.notna().sum() == len(sub)
    if is_numeric:
        # Ordenar por el valor ya coaccionado, no por el texto crudo ("10 Muy
        # buena" no es un `float` válido, aunque represente el nivel 10).
        numeric_by_label = dict(zip(outcome_str, numeric_outcome))
        row_levels = sorted(counts.index.tolist(), key=lambda v: numeric_by_label[v])
    else:
        ordered = category_levels(df[outcome_column])
        row_levels = [r for r in ordered if r in counts.index] + [r for r in counts.index if r not in ordered]

    numeric_summary = None
    if is_numeric:
        numeric_summary = {level: _describe(numeric_outcome[group_str == level], weights) for level in group_levels}
        numeric_summary["__total__"] = _describe(numeric_outcome, weights)

    return {
        "outcome_column": outcome_column,
        "outcome_label": outcome_label,
        "group_column": group_column,
        "group_label": group_label,
        "group_levels": group_levels,
        "row_levels": row_levels,
        "counts": {row: {col: int(counts.loc[row, col]) for col in group_levels} for row in row_levels},
        "percentages": {
            row: {col: float(percentages.loc[row, col]) for col in group_levels} for row in row_levels
        },
        "column_totals": {col: int(column_totals[col]) for col in group_levels},
        "numeric_summary": numeric_summary,
        "weighted": weight_column is not None,
        "n": int(len(sub)),
    }


# Valores que, en una pregunta de respuesta múltiple, significan «no marcada».
UNMARKED = {"0", "no", "false", "falso", "no mencionado", "no mencionada", "no menciona", "no marcado", "no marcada",
            "no seleccionado", "no seleccionada", "not selected", "unchecked", "not mentioned"}


def build_multi_response_summary(
    df: pd.DataFrame,
    items: list[dict],
    group_column: str | None = None,
    group_label: str | None = None,
    weight_column: str | None = None,
) -> dict:
    """Resumen de un conjunto de respuesta múltiple: para cada opción
    (`items`, cada una `{"column", "label", "selected_value"}`), el
    recuento y "% de casos" (base = entrevistados con al menos una
    respuesta no perdida en el conjunto), y desglosado por `group_column`
    si se indica.

    `selected_value`: si se da, cuenta como "marcada" solo cuando la
    columna vale exactamente ese texto; si es `None`, cuenta como
    marcada con cualquier valor que no sea nulo ni un «no» (0, "No", "No
    mencionado"...): unos ficheros dejan vacía la opción no marcada y otros
    la guardan como 0.
    """
    columns = [it["column"] for it in items]
    present_cols = [c for c in columns if c in df.columns]

    selected_masks = {}
    for it in items:
        col = it["column"]
        if col not in df.columns:
            continue
        series = df[col]
        if it.get("selected_value") is not None:
            selected_masks[col] = series.astype(str) == str(it["selected_value"])
        else:
            selected_masks[col] = series.notna() & ~canonical_series(series).str.strip().str.casefold().isin(UNMARKED)

    any_selected = pd.Series(False, index=df.index)
    for mask in selected_masks.values():
        any_selected = any_selected | mask
    valid_base = df[present_cols].notna().any(axis=1) if present_cols else any_selected
    weights = df[weight_column].astype(float).fillna(0) if weight_column else pd.Series(1.0, index=df.index)
    valid_base = valid_base & (weights > 0)
    base_n = int(valid_base.sum())

    def _summary_for(mask_source: pd.Series) -> dict:
        base = int(mask_source.sum())
        base_w = float(weights[mask_source].sum())
        rows = []
        for it in items:
            col = it["column"]
            mask = selected_masks.get(col)
            n = int((mask & mask_source).sum()) if mask is not None else 0
            rows.append({
                "column": col,
                "label": it.get("label") or col,
                "n": n,
                "pct_of_cases": (float(weights[mask & mask_source].sum()) / base_w * 100 if mask is not None else 0.0) if base else None,
            })
        rows.sort(key=lambda r: r["n"], reverse=True)
        return {"base_n": base, "rows": rows}

    result = {
        "base_n": base_n,
        "overall": _summary_for(valid_base)["rows"],
        "by_group": None,
        "weighted": weight_column is not None,
        "group_column": group_column,
        "group_label": group_label,
    }

    if group_column and group_column in df.columns:
        by_group = {}
        for level in category_levels(df[group_column]):
            level_mask = valid_base & (canonical_series(df[group_column]) == level)
            by_group[level] = _summary_for(level_mask)
        result["by_group"] = by_group

    return result
