"""¿El efecto es igual en todos los grupos de personas?

Se calcula el mismo modelo en cada grupo. Como cada persona está en uno solo,
las estimaciones son independientes y se comparan con un contraste de
homogeneidad: cuánto se separan de su media conjunta, según su precisión.
"""
import numpy as np
import pandas as pd
from scipy import stats

from .explore import as_numbers, blank_to_missing
from .levels import canonical_series, category_levels

MAX_GROUPS = 8
MIN_PEOPLE = 30


def split_people(series: pd.Series, label: str) -> tuple[pd.Series, list[str]]:
    """Grupo de cada fila. Una cantidad con muchos valores se parte en tres."""
    series = blank_to_missing(series)
    text = canonical_series(series).astype(object)
    if series.notna().any() and text.nunique() > MAX_GROUPS:
        numbers = as_numbers(series)
        if numbers is None:
            raise ValueError(f"«{label}» tiene {text.nunique()} respuestas distintas. Elige una variable con {MAX_GROUPS} grupos como mucho.")
        cuts = np.unique(np.nanquantile(numbers, [1 / 3, 2 / 3], method="inverted_cdf"))
        band = pd.Series(np.searchsorted(cuts, numbers), index=series.index).where(numbers.notna())
        names = {}
        for b in sorted(band.dropna().unique()):
            here = numbers[band == b]
            low, high = (f"{v:.10g}".replace(".", ",") for v in (here.min(), here.max()))
            names[b] = low if low == high else f"{low} a {high}"
        return band.map(names), list(names.values())
    levels = category_levels(series)
    if len(levels) < 2:
        raise ValueError(f"«{label}» tiene una sola respuesta en este experimento, así que no hay grupos que comparar.")
    return text, levels


def same_effects(results: list[dict]) -> list[dict]:
    """Contraste por atributo de que su efecto es igual en todos los grupos.
    No depende del nivel de referencia. `results` llevan `cov` (matriz k x k)."""
    out = []
    names = list(dict.fromkeys(c["attribute"] for r in results for c in r["coefficients"]))
    for name in names:
        keys = [{c["level"] for c in r["coefficients"] if c["attribute"] == name} for r in results]
        common = sorted(set.intersection(*keys))
        if not common:
            continue
        b, info = [], []
        for r in results:
            at = {c["level"]: i for i, c in enumerate(r["coefficients"]) if c["attribute"] == name}
            pos = [at[k] for k in common]
            b.append(np.array([r["coefficients"][i]["estimate"] for i in pos]))
            info.append(np.linalg.pinv(r["cov"][np.ix_(pos, pos)]))
        center = np.linalg.pinv(sum(info)) @ sum(v @ e for v, e in zip(info, b))
        q = float(sum((e - center) @ v @ (e - center) for v, e in zip(info, b)))
        out.append({"attribute": name, "p_value": float(stats.chi2.sf(q, (len(results) - 1) * len(common)))})
    return out
