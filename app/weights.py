"""Peso muestral: se comprueba antes de usarlo, porque un peso mal leído
cambia todos los resultados sin que se note."""
import pandas as pd

from .levels import canonical_series, to_numbers
from .mapping import looks_like_missing_value


def read_weights(df: pd.DataFrame, column: str) -> pd.Series:
    """Peso de cada fila. Los huecos siguen vacíos; un texto o un número
    negativo detienen el cálculo, porque indican que la columna no es un peso."""
    if column not in df.columns:
        raise ValueError(f"La columna de peso «{column}» no existe en el archivo.")
    weights = to_numbers(df[column])
    text = canonical_series(df[column])
    bad = sorted({v for v in text[weights.isna()].dropna() if not looks_like_missing_value(v)})
    if bad:
        raise ValueError(f"«{column}» no sirve como peso: tiene valores que no son números ({', '.join(bad[:5])}).")
    if (weights < 0).any():
        raise ValueError(f"«{column}» no sirve como peso: tiene números negativos.")
    if not (weights > 0).any():
        raise ValueError(f"«{column}» no sirve como peso: no hay ningún valor mayor que cero.")
    return weights
