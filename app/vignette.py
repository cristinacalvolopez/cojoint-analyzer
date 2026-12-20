"""Mapeo y estimación de experimentos de viñeta.

A diferencia del conjoint, en una viñeta cada entrevistado ve un único
perfil o estímulo (a menudo aleatorizado entre unas pocas versiones, p. ej.
"Texto A"/"Texto B") y lo valora en una variable de resultado continua o de
escala (p. ej. "¿hasta qué punto te gusta este producto? 0-10"). No
hay perfiles enfrentados ni conjuntos de elección, así que no hace falta
reestructurar a formato largo: cada fila del fichero ancho ya es una
observación completa, y el análisis es una regresión OLS del resultado sobre
los niveles de cada atributo del estímulo.
"""
import re

import numpy as np
import pandas as pd
import statsmodels.api as sm

from .amce import build_design_matrix, check_redundancy, format_coefficients, weight_info
from .levels import apply_levels, canonical_series, category_levels, to_numbers
from .mapping import looks_like_missing_value
from .reshape import respondent_keys
from .schema import VignetteMappingConfig
from .weights import read_weights

# Sufijos habituales de metadatos que acompañan a una pregunta de escala
# (p. ej. "P20" con su "P20_NS" de "no sabe/no contesta" aparte) y no deben
# proponerse como variable de resultado en sí.
_SCALE_META_SUFFIX_RE = re.compile(r"(_ns|_dk|_noresponde)$", re.IGNORECASE)

# Mismos nombres típicos de identificador que `mapping._ID_CANDIDATES`: un ID
# de entrevistado es numérico y de recorrido tan amplio como el propio
# fichero, así que sin excluirlo por nombre colaría como "escala" en el
# heurístico de más abajo (nº de niveles no lo distingue: un ID también tiene
# muchos niveles, igual que una variable continua legítima).
_ID_CANDIDATES = (
    "id", "id_encuesta", "caseid", "case_id", "respondent", "respondent_id", "folio", "idnum",
    "numericalid", "key", "uuid", "guid",
)

# SPSS/Stata suelen poner etiqueta de texto solo en los extremos de una
# escala (p. ej. código 10 -> "10 Muy buena", código 0 -> "0 Nada buena") y
# dejar los valores intermedios como código puro. Una coerción numérica
# directa (`pd.to_numeric`) falla justo en esos extremos, que además suelen
# ser las respuestas más frecuentes (el "muy de acuerdo"/"nada buena" de
# cualquier escala). Por eso, para los valores que no se puedan convertir tal
# cual, reintentamos extrayendo el número inicial de la cadena.
def coerce_scale_numeric(series: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce")
    unresolved = numeric.isna() & series.notna()
    if unresolved.any():
        numeric = numeric.astype(float)
        numeric.loc[unresolved] = to_numbers(series[unresolved])
    return numeric


_YES = {"sí", "si", "yes", "true", "verdadero"}


class TextOutcome(ValueError):
    """Pregunta cuyas respuestas son texto. `levels` son las respuestas si la
    columna trae un orden que se podría usar; vacío si no lo trae."""

    def __init__(self, message: str, levels: list[str]):
        super().__init__(message)
        self.levels = levels


def outcome_numbers(series: pd.Series, ordinal: bool = False) -> tuple[pd.Series, dict | None]:
    """Convierte las respuestas en números y explica cómo lo ha hecho.

    - Escala: el número tal cual (o el que encabeza la etiqueta).
    - Dos respuestas de texto: 1 para una y 0 para la otra.
    - Varias respuestas de texto: 1, 2, 3… solo si el usuario ha confirmado
      (`ordinal`) que tienen orden; si no, `TextOutcome`.
    """
    numeric = coerce_scale_numeric(series)
    if numeric.notna().any():
        return numeric, None
    levels = [v for v in category_levels(series) if not looks_like_missing_value(v)]
    if not levels:
        return numeric, None
    if len(levels) == 2:
        positive = next((v for v in levels if v.strip().casefold() in _YES), levels[1])
        codes = {v: float(v == positive) for v in levels}
        coding = {"kind": "binary", "positive": positive, "levels": levels}
    elif len(levels) > 2 and ordinal:
        codes = {v: float(i) for i, v in enumerate(levels, start=1)}
        coding = {"kind": "ordinal", "levels": levels}
    else:
        has_order = isinstance(series.dtype, pd.CategoricalDtype) and series.cat.ordered and len(levels) > 2
        raise TextOutcome(
            "Sus respuestas son texto. Si van de menos a más (o al revés), se pueden puntuar en ese orden." if has_order
            else "Sus respuestas son texto y no tienen un orden conocido, así que no se puede calcular una media. Mírala en «Descriptivos».",
            levels if has_order else [])
    return canonical_series(series).map(codes).astype(float), coding


def suggest_outcome_columns(df: pd.DataFrame, labels: dict[str, str] | None = None) -> list[str]:
    """Candidatas a variable de resultado: columnas numéricas con recorrido
    amplio (escalas tipo Likert o 0-10), no binarias ni con solo un puñado de
    códigos categóricos (esas son más bien candidatas a atributo) y que no
    sean, por su nombre, un identificador de entrevistado.
    """
    candidates = []
    for col in df.columns:
        if _SCALE_META_SUFFIX_RE.search(col) or col.lower() in _ID_CANDIDATES:
            continue
        series = coerce_scale_numeric(df[col])
        n_valid = series.notna().sum()
        if n_valid == 0:
            continue
        n_levels = series.dropna().nunique()
        if n_levels >= 5:
            candidates.append(col)
    return candidates


def suggest_attribute_columns(df: pd.DataFrame, labels: dict[str, str] | None = None) -> list[str]:
    """Candidatas a atributo del estímulo: columnas con pocos niveles
    distintos (2-8), típico de una versión aleatorizada del estímulo
    (Texto A/B, Foto A/B...), a diferencia de una escala de resultado.
    """
    candidates = []
    for col in df.columns:
        series = df[col].dropna()
        if series.empty:
            continue
        n_levels = series.astype(str).nunique()
        if 2 <= n_levels <= 8:
            candidates.append(col)
    return candidates


def validate_vignette_config(df: pd.DataFrame, config: VignetteMappingConfig) -> list[str]:
    """Devuelve una lista de problemas (cadenas legibles). Lista vacía = ok."""
    issues: list[str] = []

    if config.respondent_id is not None and config.respondent_id not in df.columns:
        issues.append(f'La columna de identificador "{config.respondent_id}" no existe en el fichero.')

    if config.outcome_column is not None:
        if config.outcome_column not in df.columns:
            issues.append(f'La columna de resultado "{config.outcome_column}" no existe en el fichero.')
        else:
            if df[config.outcome_column].isna().all():
                issues.append(f'La columna de resultado "{config.outcome_column}" no tiene ningún valor.')
            else:
                try:
                    outcome_numbers(df[config.outcome_column], config.outcome_column in config.ordinal_outcomes)
                except TextOutcome as e:
                    issues.append(f"La pregunta «{config.outcome_label or config.outcome_column}» no es numérica. {e}")

    for attr in config.attributes:
        if attr.column not in df.columns:
            issues.append(f'La columna "{attr.column}" del atributo "{attr.name}" no existe en el fichero.')

    return issues


def run_vignette_ols(df: pd.DataFrame, config: VignetteMappingConfig, baselines: dict[str, str] | None = None) -> dict:
    if config.outcome_column is None:
        raise ValueError(
            'Este conjunto no tiene una única variable de resultado mapeada. Ve al paso '
            '"Tablas comparativas" y usa "Estimar batería" para estimar cada variable de la batería.'
        )
    baselines = baselines or {}
    attributes = config.attribute_names()

    sub = pd.DataFrame(index=df.index)
    sub["_outcome"], coding = outcome_numbers(df[config.outcome_column], config.outcome_column in config.ordinal_outcomes)
    for attr in config.attributes:
        sub[attr.name] = apply_levels(df[attr.column], attr)
    has_id = config.respondent_id is not None and config.respondent_id in df.columns
    person, _ = respondent_keys(df, config.respondent_id if has_id else None)
    sub["_person"] = person
    sub["_weight"] = read_weights(df, config.weight_column) if config.weight_column else 1.0

    sub = sub.dropna(subset=["_outcome", *attributes])
    sub = sub[sub["_weight"] > 0]
    if sub.empty:
        raise ValueError("No quedan filas completas (sin valores perdidos) para estimar el modelo.")

    y = sub["_outcome"].astype(float)
    continuous = {a.name: a.unit for a in config.attributes if a.continuous}
    X, meta, baseline_map = build_design_matrix(sub, attributes, baselines, continuous)
    check_redundancy(X, meta)
    X = sm.add_constant(X, has_constant="add")

    # Si una persona valora varias viñetas (varias filas con el mismo
    # identificador), sus respuestas no son independientes: los errores se
    # agrupan por persona. Con una fila por persona, robustos (HC1).
    n_people = int(sub["_person"].nunique())
    clustered = n_people < len(sub)
    fit_args = {"cov_type": "cluster", "cov_kwds": {"groups": sub["_person"]}} if clustered else {"cov_type": "HC1"}
    try:
        model = sm.WLS(y, X, weights=sub["_weight"]).fit(**fit_args)
    except Exception as e:
        raise ValueError(f"No se pudo estimar el modelo OLS: {e}")

    conf_int = model.conf_int()
    return {
        "method": "vignette_ols",
        "scale": "share" if coding and coding["kind"] == "binary" else "outcome",
        "outcome_coding": coding,
        "weight": weight_info(sub["_weight"], sub["_person"]) if config.weight_column else None,
        "clustered": clustered,
        "n_respondents": n_people,
        "outcome_label": config.outcome_label or config.outcome_column,
        "n": int(model.nobs),
        "r_squared": float(model.rsquared),
        "outcome_mean": float(np.average(y, weights=sub["_weight"])),
        "baselines": baseline_map,
        "coefficients": format_coefficients(model.params, model.bse, model.pvalues, conf_int, meta),
        "cov": model.cov_params().loc[[m["column"] for m in meta], [m["column"] for m in meta]].to_numpy(),
    }


def run_vignette_battery(
    df: pd.DataFrame,
    config: VignetteMappingConfig,
    outcome_columns: list[str],
    outcome_labels: dict[str, str] | None = None,
    attributes: list[str] | None = None,
    baselines: dict[str, str] | None = None,
) -> dict:
    """Repite `run_vignette_ols` una vez por cada columna de `outcome_columns`,
    reutilizando los mismos atributos ya mapeados en `config` y cambiando
    solo la variable de resultado en cada pasada. Pensado para experimentos
    donde cada entrevistado responde una batería de preguntas (a menudo
    escalas Likert) sobre el único estímulo que le tocó, en vez de tener una
    sola variable dependiente: así se puede comparar, de una vez, cómo el
    mismo atributo del estímulo mueve cada pregunta de la batería.

    Las columnas que no se puedan tratar como escala numérica (o que se
    queden sin filas completas tras quitar los valores perdidos) se omiten
    en `skipped` con el motivo, en vez de abortar toda la batería: es
    frecuente que alguna pregunta de la batería sea categórica pura o tenga
    una tasa de no-respuesta distinta a las demás.
    """
    outcome_labels = outcome_labels or {}
    selected_attrs = attributes or config.attribute_names()
    restricted_config = config.model_copy(
        update={"attributes": [a for a in config.attributes if a.name in selected_attrs]}
    )

    results = []
    skipped = []
    for outcome_col in outcome_columns:
        outcome_label = outcome_labels.get(outcome_col, outcome_col)
        per_outcome_config = restricted_config.model_copy(
            update={"outcome_column": outcome_col, "outcome_label": outcome_label}
        )
        if any(a.column == outcome_col for a in restricted_config.attributes):
            skipped.append({"outcome_column": outcome_col, "outcome_label": outcome_label,
                            "reason": "Es uno de los atributos del experimento, no una pregunta."})
            continue
        try:
            if df[outcome_col].notna().any():
                outcome_numbers(df[outcome_col], outcome_col in config.ordinal_outcomes)
        except TextOutcome as e:
            skipped.append({"outcome_column": outcome_col, "outcome_label": outcome_label, "reason": str(e), "levels": e.levels})
            continue
        issues = validate_vignette_config(df, per_outcome_config)
        if issues:
            skipped.append({"outcome_column": outcome_col, "outcome_label": outcome_label, "reason": "; ".join(issues)})
            continue
        try:
            result = run_vignette_ols(df, per_outcome_config, baselines)
        except ValueError as e:
            skipped.append({"outcome_column": outcome_col, "outcome_label": outcome_label, "reason": str(e)})
            continue
        result["outcome_column"] = outcome_col
        result["outcome_label"] = outcome_label
        results.append(result)

    return {"method": "vignette_battery", "results": results, "skipped": skipped}
