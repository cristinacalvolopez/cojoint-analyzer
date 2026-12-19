"""Añadir a los datos variables que están en otro archivo (p. ej. el peso),
emparejando a cada persona por su identificador."""
import pandas as pd

from .levels import canonical, canonical_series


def suggest_keys(df: pd.DataFrame, other: pd.DataFrame) -> tuple[str | None, str | None]:
    """(columna de los datos, columna del otro archivo) que identifican a la
    misma persona: la del otro no se repite y coincide con más filas."""
    best, pair = 0.5, (None, None)
    for there in other.columns:
        ids = canonical_series(other[there]).dropna()
        if len(ids) < 2 or ids.duplicated().any():
            continue
        known = set(ids)
        for here in df.columns:
            if df[here].nunique() < 0.5 * min(len(known), len(df)):
                continue
            found = float(canonical_series(df[here]).isin(known).mean())
            found += 0.01 * (here.casefold() == there.casefold())
            if found > best:
                best, pair = found, (here, there)
    return pair


def values_by_key(other: pd.DataFrame, key: str, column: str) -> dict[str, float | str | None]:
    ids = canonical_series(other[key])
    rows = other.assign(__id=ids)[["__id", column]].dropna(subset=["__id"]).drop_duplicates()
    repeated = rows["__id"][rows["__id"].duplicated()].unique()
    if len(repeated):
        raise ValueError(
            f"En el otro archivo, «{key}» se repite con valores distintos de «{column}» (por ejemplo, {repeated[0]}). "
            "Cada persona debe aparecer una sola vez.")
    numeric = pd.api.types.is_numeric_dtype(other[column])
    return {i: None if pd.isna(v) else float(v) if numeric else canonical(v) for i, v in zip(rows["__id"], rows[column])}


def column_from(df: pd.DataFrame, key: str, values: dict[str, float | str | None]) -> pd.Series:
    out = canonical_series(df[key]).map(values)
    present = [v for v in values.values() if v is not None]
    return out.astype(float) if present and all(isinstance(v, (int, float)) for v in present) else out
