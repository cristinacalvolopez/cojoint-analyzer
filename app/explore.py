"""Explorar cualquier variable del archivo, sola o cruzada con otra.

Las pruebas usan errores robustos y, si una persona ocupa varias filas, se
agrupan por persona. Son orientativas: al mirar muchas variables, alguna
saldrá significativa por azar.
"""
import io

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats

from .crosstab import _describe, build_crosstab, build_multi_response_summary
from .levels import canonical_series, category_levels
from .mapping import looks_like_missing_value
from .vignette import coerce_scale_numeric

MAX_LEVELS = 40
MIN_NUMBER_LEVELS = 5
MIN_GROUP = 5


def blank_to_missing(series: pd.Series) -> pd.Series:
    """Un texto vacío es un hueco, no una respuesta."""
    if pd.api.types.is_numeric_dtype(series):
        return series
    text = canonical_series(series)
    return series.mask(text.fillna("x").str.strip() == "")


def as_numbers(series: pd.Series) -> pd.Series | None:
    """La variable como número, o None si no es una cantidad ni una escala."""
    if pd.api.types.is_bool_dtype(series):
        return None
    text = canonical_series(series)
    ok = series.notna() & ~text.map(lambda v: isinstance(v, str) and looks_like_missing_value(v)).astype(bool)
    numbers = coerce_scale_numeric(series.astype(object).where(ok)).astype(float)
    if not ok.any() or numbers[ok].isna().any() or numbers.nunique() < MIN_NUMBER_LEVELS:
        return None
    return numbers


def _quantile(values: pd.Series, weights: pd.Series, q: float) -> float:
    ordered = values.sort_values()
    position = (weights[ordered.index].cumsum() / weights.sum()).to_numpy()
    return float(ordered.iloc[min(int(np.searchsorted(position, q - 1e-12)), len(ordered) - 1)])


def _histogram(values: pd.Series, weights: pd.Series) -> list[dict]:
    low, high = float(values.min()), float(values.max())
    distinct = values.nunique()
    whole = bool((values == values.round()).all())
    if whole and distinct <= 21 and high - low <= 25:
        edges = np.arange(low - 0.5, high + 1)
    else:
        n = int(np.clip(np.ceil(np.log2(len(values)) + 1), 6, 16))
        step = (high - low) / n
        if whole:
            step = max(1, int(np.ceil(step)))
            edges = np.arange(low - 0.5, high + step, step)
        else:
            edges = np.linspace(low, high, n + 1)
    counts, _ = np.histogram(values, edges)
    share, _ = np.histogram(values, edges, weights=weights)
    share = 100 * share / share.sum()
    out = []
    for i, n in enumerate(counts):
        a, b = edges[i], edges[i + 1]
        if whole:
            a, b = a + 0.5, min(b - 0.5, high)
        out.append({"from": float(a), "to": float(b), "n": int(n), "pct": float(share[i])})
    return out


def _frequencies(series: pd.Series, weights: pd.Series) -> dict:
    text = canonical_series(series)
    counts = text.value_counts()
    shares = weights.groupby(text).sum() / weights.sum() * 100
    levels = [v for v in category_levels(series) if v in counts.index]
    if len(levels) > MAX_LEVELS:
        levels = list(counts.index[:MAX_LEVELS])
    return {"rows": [{"value": v, "n": int(counts[v]), "pct": float(shares[v])} for v in levels], "n_levels": int(len(counts))}


def describe_one(series: pd.Series, weights: pd.Series) -> dict:
    n_rows = len(series)
    series = blank_to_missing(series)
    ok = series.notna() & (weights > 0)
    series, w = series[ok], weights[ok]
    out = {"type": "one", "n": int(ok.sum()), "n_missing": int(n_rows - ok.sum()), "numbers": None, "frequencies": None}
    if not len(series):
        return out
    numbers = as_numbers(series)
    if numbers is not None:
        numbers = numbers.dropna()
        wn = w[numbers.index]
        out["numbers"] = {**_describe(numbers, w), "min": float(numbers.min()), "max": float(numbers.max()),
                          "q1": _quantile(numbers, wn, 0.25), "q3": _quantile(numbers, wn, 0.75), "histogram": _histogram(numbers, wn)}
    if numbers is None or canonical_series(series).nunique() <= 25:
        out["frequencies"] = _frequencies(series, w)
    return out


def _p_joint(y: pd.Series, X: pd.DataFrame, w: pd.Series, person: pd.Series) -> dict | None:
    """Contraste conjunto de que ninguna columna de X cambia la media de y."""
    if len(y) < X.shape[1] + 3 or y.nunique() < 2:
        return None
    args = {"cov_type": "cluster", "cov_kwds": {"groups": person}} if person.duplicated().any() else {"cov_type": "HC1"}
    fit = sm.WLS(y.astype(float), sm.add_constant(X.astype(float), has_constant="add"), weights=w).fit(**args, use_t=True)
    cov = fit.cov_params().to_numpy()[1:, 1:]
    if not np.isfinite(cov).all() or np.linalg.matrix_rank(cov) < len(cov):
        return None
    R = np.eye(X.shape[1] + 1)[1:]
    test = fit.f_test(R)
    p = float(test.pvalue)
    return {"p_value": p, "r_squared": float(fit.rsquared)} if np.isfinite(p) else None


def _independence(a: pd.Series, b: pd.Series, w: pd.Series, person: pd.Series) -> dict | None:
    """Ji cuadrado de Pearson con la corrección de Rao-Scott (segundo orden),
    que lo hace válido con pesos y con varias filas por persona."""
    ra, la = pd.factorize(a)
    rb, lb = pd.factorize(b)
    r, c, n = len(la), len(lb), len(a)
    if min(r, c) < 2 or r * c > 600:
        return None
    w = w.to_numpy(float)
    cell = ra * c + rb
    mean = np.bincount(cell, w, r * c) / w.sum()
    table = mean.reshape(r, c)
    expected = np.outer(table.sum(1), table.sum(0))
    phi2 = float(((table - expected) ** 2 / expected).sum())
    counts = np.bincount(cell, minlength=r * c).reshape(r, c)
    low = float((np.outer(counts.sum(1), counts.sum(0)) / n < 5).mean())
    out = {"cramer_v": (phi2 / (min(r, c) - 1)) ** 0.5, "few_cases": low > 0.2, "p_value": None}
    plain = np.allclose(w, w[0]) and not person.duplicated().any()
    if plain:
        out["p_value"] = float(stats.chi2.sf(n * phi2, (r - 1) * (c - 1)))
        return out
    who, _ = pd.factorize(person)
    people = who.max() + 1
    if people <= (r - 1) * (c - 1) + 1:
        return out
    scores = np.zeros((people, r * c))
    np.add.at(scores, (who, cell), w / w.sum())
    scores -= np.outer(np.bincount(who, w, people) / w.sum(), mean)
    V = people / (people - 1) * scores.T @ scores
    rows, cols = np.eye(r)[:, 1:].repeat(c, 0), np.tile(np.eye(c)[:, 1:], (r, 1))
    main = np.column_stack([np.ones(r * c), rows, cols])
    inter = np.column_stack([rows[:, [i]] * cols for i in range(r - 1)])
    C = inter - main @ np.linalg.lstsq(main, inter, rcond=None)[0]
    inv = np.where(mean > 0, 1 / np.where(mean > 0, mean, 1), 0)
    bottom = C.T @ (C * (inv / n)[:, None])
    top = (C * inv[:, None]).T @ V @ (C * inv[:, None])
    try:
        delta = np.linalg.solve(bottom, top)
    except np.linalg.LinAlgError:
        return out
    trace = np.trace(delta)
    d0 = trace**2 / np.trace(delta @ delta)
    out["p_value"] = float(stats.f.sf(n * phi2 / trace, d0, d0 * (people - 1)))
    return out


def describe_two(df: pd.DataFrame, column: str, by: str, labels: dict[str, str], weights: pd.Series, person: pd.Series) -> dict:
    """Cómo cambia `column` según `by`."""
    data = pd.DataFrame({"y": blank_to_missing(df[column]), "x": blank_to_missing(df[by])})
    ok = data.notna().all(axis=1) & (weights > 0)
    data, w, person = data[ok], weights[ok], person[ok]
    out = {"type": "two", "n": int(ok.sum()), "n_missing": int(len(df) - ok.sum()), "swapped": False, "test": None}
    if data.empty:
        raise ValueError("Ninguna fila tiene las dos respuestas, así que no se pueden cruzar.")
    y, x = as_numbers(data["y"]), as_numbers(data["x"])
    n_y, n_x = canonical_series(data["y"]).nunique(), canonical_series(data["x"]).nunique()
    x_groups = n_x <= 12
    if y is None and x is not None and not x_groups:
        # Una cantidad según grupos se entiende mejor que al revés.
        column, by, data, y, x, n_y, n_x, x_groups = by, column, data.rename(columns={"x": "y", "y": "x"}), x, None, n_x, n_y, True
        out["swapped"] = True
    out.update(column=column, by=by, column_label=labels.get(column, column), by_label=labels.get(by, by))

    if y is not None and x is not None and not x_groups:
        use = y.notna() & x.notna()
        y, x, w, person = y[use], x[use], w[use], person[use]
        mx, my = np.average(x, weights=w), np.average(y, weights=w)
        cov = np.average((x - mx) * (y - my), weights=w)
        size = (np.average((x - mx) ** 2, weights=w) * np.average((y - my) ** 2, weights=w)) ** 0.5
        edges = np.unique([_quantile(x, w, q) for q in (0.2, 0.4, 0.6, 0.8)])
        band = np.searchsorted(edges, x)
        groups = []
        for b in np.unique(band):
            here = band == b
            low, high = x[here].min(), x[here].max()
            groups.append({"value": [float(low), float(high)], **_describe(y[here], w)})
        test = _p_joint(y, x.to_frame("x"), w, person)
        return {**out, "mode": "numbers", "r": float(cov / size) if size > 0 else None, "groups": groups, "n": int(len(y)),
                "test": {"kind": "correlación", "p_value": test["p_value"]} if test else None}

    if n_x > MAX_LEVELS:
        raise ValueError(f"«{labels.get(by, by)}» tiene {n_x} respuestas distintas: demasiadas para comparar grupos. Elige otra, o agrúpala con «Crear variable».")
    if y is None and n_y > MAX_LEVELS:
        raise ValueError(f"«{labels.get(column, column)}» tiene {n_y} respuestas de texto distintas, demasiadas para una tabla.")
    frame = data.assign(w=w)
    table = build_crosstab(frame, "y", out["column_label"], "x", out["by_label"], "w")
    group = canonical_series(data["x"])
    if y is not None:
        use = y.notna()
        g = group[use]
        # Con dos o tres casos, la variación de un grupo no se puede medir.
        enough = use & (group.map(g.value_counts()) >= MIN_GROUP)
        dummies = pd.get_dummies(group[enough]).iloc[:, 1:]
        test = _p_joint(y[enough], dummies, w[enough], person[enough]) if dummies.shape[1] else None
        summary = {v: _describe(y[use][g == v], w) for v in table["group_levels"] if (g == v).any()}
        return {**out, "mode": "means", "table": table if n_y <= 25 else None,
                "groups": [{"value": v, **s} for v, s in summary.items()], "total": _describe(y[use], w),
                "test": {"kind": "diferencia de medias", "p_value": test["p_value"], "r_squared": test["r_squared"],
                         "few_cases": bool(enough.sum() < use.sum())} if test else None}
    found = _independence(canonical_series(data["y"]), group, w, person)
    return {**out, "mode": "table", "table": table, "test": {"kind": "ji cuadrado", **found} if found else None}


def describe_multi(df: pd.DataFrame, columns: list[str], labels: dict[str, str], weights: pd.Series, by: str | None) -> dict:
    frame = pd.DataFrame({c: blank_to_missing(df[c]) for c in columns}).assign(__w=weights)
    if by:
        frame["__g"] = blank_to_missing(df[by])
        if frame["__g"].nunique() > 12:
            raise ValueError(f"«{labels.get(by, by)}» tiene demasiadas respuestas distintas para separar por grupos.")
    items = [{"column": c, "label": labels.get(c, c)} for c in columns]
    out = build_multi_response_summary(frame, items, "__g" if by else None, labels.get(by, by) if by else None, "__w")
    return {"type": "multi", "n": out["base_n"], "n_missing": int(len(df) - out["base_n"]), **out}


def summary_workbook(df: pd.DataFrame, labels: dict[str, str], weights: pd.Series) -> bytes:
    """Todas las variables en un Excel: una hoja con una fila por variable y
    otra con las frecuencias de las que tienen categorías."""
    rows, freq = [], []
    for c in df.columns:
        d = describe_one(df[c], weights)
        num, f = d["numbers"] or {}, d["frequencies"]
        rows.append({"Variable": c, "Etiqueta": labels.get(c, c), "Con dato": d["n"], "Sin dato": d["n_missing"],
                     "Respuestas distintas": f["n_levels"] if f else int(canonical_series(df[c]).nunique()),
                     "Media": num.get("mean"), "Desviación típica": num.get("sd"), "Mínimo": num.get("min"), "Cuartil 1": num.get("q1"),
                     "Mediana": num.get("median"), "Cuartil 3": num.get("q3"), "Máximo": num.get("max")})
        if f and f["n_levels"] <= MAX_LEVELS:
            freq += [{"Variable": c, "Etiqueta": labels.get(c, c), "Respuesta": r["value"], "n": r["n"], "%": r["pct"]} for r in f["rows"]]
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as book:
        for name, data in (("Variables", rows), ("Frecuencias", freq or [{"Variable": ""}])):
            table = pd.DataFrame(data)
            # Un texto que empieza por = se abriría como fórmula.
            for col in table.select_dtypes("object"):
                table[col] = table[col].map(lambda v: f"'{v}" if isinstance(v, str) and v[:1] in "=+@" else v)
            table.to_excel(book, sheet_name=name, index=False)
            sheet = book.sheets[name]
            sheet.freeze_panes = "A2"
            for i, col in enumerate(table.columns, start=1):
                sheet.column_dimensions[sheet.cell(1, i).column_letter].width = 34 if col in ("Etiqueta", "Respuesta") else 18
    return buf.getvalue()
