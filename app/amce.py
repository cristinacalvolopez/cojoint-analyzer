"""Estimación del Efecto Marginal Medio (AMCE) sobre el fichero largo.

Dos métodos, ambos estándar en la literatura de conjoint (Hainmueller,
Hopkins & Yamamoto 2014):

- ``ols``: regresión lineal de `chosen` (0/1) sobre variables dummy de cada
  atributo (una por nivel, salvo el nivel de referencia), con errores
  estándar agrupados (cluster-robust) por entrevistado, ya que cada persona
  responde a varias tareas y esas observaciones no son independientes.
- ``clogit``: logit condicional dentro de cada conjunto de elección
  (entrevistado x tarea), que explota directamente el diseño de elección
  forzada entre perfiles. Los errores también se agrupan por entrevistado.

Si el fichero largo trae una columna `weight`, los dos la usan como peso
muestral. Los atributos indicados en `continuous` entran como una recta.

Los coeficientes de ambos métodos se devuelven en la misma forma (nivel,
atributo, referencia, estimación, error estándar, IC 95%, p-valor) para que
la capa de visualización no necesite distinguir el método usado.
"""
import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats

from .levels import canonical_series, category_levels


def check_redundancy(X: pd.DataFrame, meta: list[dict], within: pd.Series | None = None) -> None:
    """Detiene la estimación si los atributos no se pueden separar.

    Cuando dos atributos llevan la misma información, OLS reparte el efecto
    entre ambos sin avisar y los dos parecen resultados válidos. Es preferible
    no estimar y decir cuáles son. `within` comprueba la variación dentro de
    cada conjunto de elección, que es la única que usa el logit condicional.
    """
    raw = X.to_numpy(dtype=float)
    M = raw - (X.groupby(within.to_numpy()).transform("mean").to_numpy() if within is not None else raw.mean(axis=0))
    # A la misma escala: un precio en miles no debe tapar una variable 0/1.
    size = np.linalg.norm(M, axis=0)
    flat = size <= 1e-10 * np.maximum(np.linalg.norm(raw, axis=0), 1e-300)
    M = np.where(flat, 0.0, M / np.where(flat, 1.0, size))
    M = np.linalg.qr(M, mode="r")  # mismo rango, pero solo k x k: no depende del número de filas
    _, sv, vt = np.linalg.svd(M, full_matrices=True)
    tol = len(X) * np.finfo(float).eps * (sv.max() if sv.size else 0)
    rank = int((sv > max(tol, 1e-9)).sum())
    if rank == M.shape[1]:
        return
    involved = np.abs(vt[rank:]).max(axis=0) > 1e-6
    names = list(dict.fromkeys(m["attribute"] for m, hit in zip(meta, involved) if hit))
    quoted = ", ".join(f"«{n}»" for n in names)
    if len(names) == 1:
        raise ValueError(f"El atributo {quoted} no varía lo suficiente para estimar su efecto. Desmárcalo y vuelve a estimar.")
    raise ValueError(
        f"Los atributos {quoted} llevan información repetida (al conocer unos niveles se deducen otros), así que no se "
        "puede separar el efecto de cada uno. Desmarca uno de ellos, o agrupa niveles, y vuelve a estimar."
    )


def build_design_matrix(
    df: pd.DataFrame, attributes: list[str], baselines: dict[str, str], continuous: dict[str, float] | None = None
) -> tuple[pd.DataFrame, list[dict], dict[str, str]]:
    """Una columna 0/1 por nivel (salvo el de referencia), o una sola columna
    numérica para los atributos de `continuous` ({nombre: unidad})."""
    X = pd.DataFrame(index=df.index)
    meta: list[dict] = []
    baseline_map: dict[str, str] = {}

    for attr in attributes:
        if attr in (continuous or {}):
            unit = float(continuous[attr])
            col = f"{attr}[continuo]"
            X[col] = df[attr].astype(float) / unit
            step = "unidad" if unit == 1 else f"{unit:.10g}".replace(".", ",")
            meta.append({"attribute": attr, "level": f"por cada {step} más", "baseline": None, "column": col, "unit": unit})
            continue
        levels = category_levels(df[attr])
        series = canonical_series(df[attr])
        if not levels:
            raise ValueError(f'El atributo "{attr}" no tiene valores no nulos en los datos.')

        requested = baselines.get(attr)
        baseline = requested if requested in levels else levels[0]
        baseline_map[attr] = baseline

        for level in levels:
            if level == baseline:
                continue
            col = f"{attr}[{level}]"
            X[col] = (series == level).astype(float)
            meta.append({"attribute": attr, "level": level, "baseline": baseline, "column": col})

    if X.shape[1] == 0:
        raise ValueError("No hay predictores válidos para el modelo (revisa los atributos elegidos).")
    return X, meta, baseline_map


def _prepare_data(long_df: pd.DataFrame, attributes: list[str]) -> pd.DataFrame:
    required = ["chosen", "choice_set", "respondent_id", *attributes]
    missing_cols = [c for c in required if c not in long_df.columns]
    if missing_cols:
        raise ValueError(f"Faltan columnas en el fichero largo: {', '.join(missing_cols)}.")
    sub = long_df.dropna(subset=["chosen", *attributes])
    if "weight" in sub:
        sub = sub[sub["weight"] > 0]  # sin peso, o con peso 0, no cuenta
    sub = sub.copy()
    if sub.empty:
        raise ValueError("No quedan filas completas (sin valores perdidos) para estimar el modelo.")
    return sub


def weight_info(weights: pd.Series, people: pd.Series) -> dict:
    """Muestra efectiva (Kish): a cuántas personas sin ponderar equivale."""
    w = weights.astype(float).groupby(people.to_numpy()).mean()
    return {"n_effective": float(w.sum() ** 2 / (w**2).sum()), "min": float(w.min() / w.mean()), "max": float(w.max() / w.mean())}


def format_coefficients(
    params: pd.Series, bse: pd.Series, pvalues: pd.Series, conf_int: pd.DataFrame, meta: list[dict]
) -> list[dict]:
    meta_by_col = {m["column"]: m for m in meta}
    rows = []
    for name in params.index:
        entry = meta_by_col.get(name)
        if entry is None:
            continue  # término const u otro no perteneciente a un atributo mapeado
        rows.append(
            {
                "term": f'{entry["attribute"]}: {entry["level"]}'
                + (f' (ref: {entry["baseline"]})' if entry["baseline"] is not None else ""),
                "continuous": "unit" in entry,
                "unit": entry.get("unit"),
                "attribute": entry["attribute"],
                "level": entry["level"],
                "baseline": entry["baseline"],
                "estimate": float(params[name]),
                "std_err": float(bse[name]),
                "ci_low": float(conf_int.loc[name, 0]),
                "ci_high": float(conf_int.loc[name, 1]),
                "p_value": float(pvalues[name]),
                "significant_at_05": bool(pvalues[name] < 0.05),
            }
        )
    return rows


def run_ols_amce(
    long_df: pd.DataFrame, attributes: list[str], baselines: dict[str, str] | None = None,
    continuous: dict[str, float] | None = None,
) -> dict:
    sub = _prepare_data(long_df, attributes)

    y = sub["chosen"].astype(float)
    X, meta, baseline_map = build_design_matrix(sub, attributes, baselines or {}, continuous)
    check_redundancy(X, meta)
    X = sm.add_constant(X, has_constant="add")

    weighted = "weight" in sub
    try:
        model = sm.WLS(y, X, weights=sub["weight"].astype(float) if weighted else 1.0).fit(
            cov_type="cluster", cov_kwds={"groups": sub["respondent_id"]})
    except Exception as e:
        raise ValueError(f"No se pudo estimar el modelo OLS: {e}")

    conf_int = model.conf_int()
    return {
        "method": "ols",
        "scale": "probability",
        "n_profiles": int(sub["profile"].nunique()) if "profile" in sub else None,
        "n": int(model.nobs),
        "n_respondents": int(sub["respondent_id"].nunique()),
        "n_choice_sets": int(sub["choice_set"].nunique()),
        "r_squared": float(model.rsquared),
        "weight": weight_info(sub["weight"], sub["respondent_id"]) if weighted else None,
        "baselines": baseline_map,
        "coefficients": format_coefficients(model.params, model.bse, model.pvalues, conf_int, meta),
        "cov": model.cov_params().loc[[m["column"] for m in meta], [m["column"] for m in meta]].to_numpy(),
    }


SEPARATION_MESSAGE = (
    "El logit condicional no tiene solución con estos datos: algún nivel se elige siempre, o nunca. "
    "Agrúpalo con otro nivel, desmarca ese atributo, o usa el AMCE."
)


def fit_conditional_logit(
    X: np.ndarray, chosen: np.ndarray, sets: np.ndarray, people: np.ndarray, weights: np.ndarray | None = None
) -> dict:
    """Logit condicional con un perfil elegido por conjunto, por Newton.

    La verosimilitud es cóncava, así que Newton llega al máximo en pocos pasos;
    se comprueba que ha llegado en vez de darlo por hecho. Los errores van
    agrupados por persona. `sets` y `people` son códigos 0..n-1 por fila.
    """
    n_sets, k = sets.max() + 1, X.shape[1]
    w = np.ones(n_sets)
    if weights is not None:
        w[sets] = weights
        w = w / w.mean()

    def set_sums(values: np.ndarray) -> np.ndarray:
        return np.column_stack([np.bincount(sets, weights=c, minlength=n_sets) for c in values.T])

    # Solo cuentan las diferencias dentro de cada conjunto: se centra y se
    # pone todo a la misma escala para que el cálculo sea estable.
    Z = X - (set_sums(X) / np.bincount(sets, minlength=n_sets)[:, None])[sets]
    scale = Z.std(axis=0)
    Z = Z / scale
    picked = set_sums(Z * chosen[:, None])

    def evaluate(beta):
        eta = Z @ beta
        top = np.full(n_sets, -np.inf)
        np.maximum.at(top, sets, eta)
        e = np.exp(eta - top[sets])
        total = np.bincount(sets, weights=e, minlength=n_sets)
        p = e / total[sets]
        llf = float(np.sum(w * (picked @ beta - top - np.log(total))))
        mean = set_sums(Z * p[:, None])
        centered = Z - mean[sets]
        hessian = (centered * (p * w[sets])[:, None]).T @ centered
        return llf, picked - mean, hessian

    beta = np.zeros(k)
    llf, scores, hessian = evaluate(beta)
    converged = False
    try:
        for _ in range(60):
            gradient = w @ scores
            step = np.linalg.solve(hessian, gradient)
            if gradient @ step < 1e-15 * max(1.0, abs(llf)):
                converged = True
                break
            size, new = 1.0, evaluate(beta + step)
            while not new[0] >= llf and size > 1e-8:
                size /= 2
                new = evaluate(beta + size * step)
            beta = beta + size * step
            llf, scores, hessian = new
            if not np.isfinite(llf) or np.abs(beta).max() > 50:
                raise ValueError(SEPARATION_MESSAGE)
        bread = np.linalg.inv(hessian)
    except np.linalg.LinAlgError:
        raise ValueError(SEPARATION_MESSAGE)
    # Con las columnas estandarizadas, un error así solo aparece si el máximo está en el infinito.
    if np.sqrt(np.abs(np.diag(bread))).max() > 20:
        raise ValueError(SEPARATION_MESSAGE)
    if not converged:
        raise ValueError("El logit condicional no ha llegado a una solución estable. Agrupa los niveles con pocos casos, o usa el AMCE.")

    n_people = people.max() + 1
    cov = bread
    if n_people > 1:
        set_person = np.zeros(n_sets, dtype=int)
        set_person[sets] = people
        by_person = np.column_stack([np.bincount(set_person, weights=c, minlength=n_people) for c in (scores * w[:, None]).T])
        cov = bread @ (by_person.T @ by_person) @ bread * n_people / (n_people - 1)
    return {"params": beta / scale, "bse": np.sqrt(np.diag(cov)) / scale, "cov": cov / np.outer(scale, scale), "llf": llf}


def run_clogit_amce(
    long_df: pd.DataFrame, attributes: list[str], baselines: dict[str, str] | None = None,
    continuous: dict[str, float] | None = None,
) -> dict:
    sub = _prepare_data(long_df, attributes)

    # El logit condicional necesita, dentro de cada conjunto de elección, un
    # perfil elegido y al menos otro que no; se descartan los conjuntos
    # incompletos o sin elección registrada.
    set_stats = sub.groupby("choice_set")["chosen"].agg(["sum", "count"])
    valid_sets = set_stats[(set_stats["sum"] == 1) & (set_stats["count"] > 1)].index
    dropped = sub["choice_set"].nunique() - len(valid_sets)
    sub = sub[sub["choice_set"].isin(valid_sets)]
    if sub.empty:
        raise ValueError(
            "Ningún conjunto de elección tiene la variación necesaria (un perfil elegido y otro no) "
            "para estimar el logit condicional."
        )

    X, meta, baseline_map = build_design_matrix(sub, attributes, baselines or {}, continuous)
    check_redundancy(X, meta, within=sub["choice_set"])

    weighted = "weight" in sub
    fit = fit_conditional_logit(
        X.to_numpy(dtype=float), sub["chosen"].to_numpy(dtype=float), pd.factorize(sub["choice_set"])[0],
        pd.factorize(sub["respondent_id"])[0], sub["weight"].to_numpy(dtype=float) if weighted else None)
    params = pd.Series(fit["params"], index=X.columns)
    bse = pd.Series(fit["bse"], index=X.columns)
    pvalues = pd.Series(2 * stats.norm.sf(np.abs(params / bse)), index=X.columns)
    margin = stats.norm.ppf(0.975) * bse
    return {
        "method": "clogit",
        "scale": "logodds",
        "n": int(sub.shape[0]),
        "n_respondents": int(sub["respondent_id"].nunique()),
        "n_choice_sets": int(len(valid_sets)),
        "choice_sets_dropped": int(dropped),
        "log_likelihood": fit["llf"],
        "weight": weight_info(sub["weight"], sub["respondent_id"]) if weighted else None,
        "baselines": baseline_map,
        "coefficients": format_coefficients(params, bse, pvalues, pd.DataFrame({0: params - margin, 1: params + margin}), meta),
        "cov": fit["cov"],
    }


def run_amce(
    long_df: pd.DataFrame, method: str, attributes: list[str], baselines: dict[str, str] | None = None,
    continuous: dict[str, float] | None = None,
) -> dict:
    if method == "ols":
        return run_ols_amce(long_df, attributes, baselines, continuous)
    if method == "clogit":
        return run_clogit_amce(long_df, attributes, baselines, continuous)
    raise ValueError(f'Método no soportado: "{method}". Usa "ols" o "clogit".')


def to_plot_rows(result: dict) -> list[dict]:
    """Añade una fila de referencia (estimación 0, sin IC) por atributo para
    que el dot plot muestre también el nivel base, como es convención en
    los gráficos de AMCE publicados.
    """
    rows = []
    seen_attrs: set[str] = set()
    for coef in result["coefficients"]:
        attr = coef["attribute"]
        if attr not in seen_attrs and not coef.get("continuous"):  # una recta no tiene nivel de referencia
            rows.append(
                {
                    "attribute": attr,
                    "level": coef["baseline"],
                    "is_baseline": True,
                    "estimate": 0.0,
                    "ci_low": None,
                    "ci_high": None,
                    "p_value": None,
                    "significant_at_05": False,
                }
            )
            seen_attrs.add(attr)
        rows.append(
            {
                "attribute": attr,
                "level": coef["level"],
                "is_baseline": False,
                "continuous": bool(coef.get("continuous")),
                "estimate": coef["estimate"],
                "ci_low": coef["ci_low"],
                "ci_high": coef["ci_high"],
                "p_value": coef["p_value"],
                "significant_at_05": coef["significant_at_05"],
            }
        )
    return rows
