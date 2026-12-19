"""Pantalla «Comprobar los datos»: busca problemas habituales antes de estimar.

Cada comprobación devuelve qué pasa, a cuántos casos afecta y cómo se
arregla, con una acción que la interfaz convierte en un botón. Nada se
corrige solo.
"""
import re

import pandas as pd

from .levels import canonical, canonical_series
from .mapping import classify_unmapped_choice_values, looks_like_missing_value

SUSPICIOUS_CODES = {77, 88, 97, 98, 99, 777, 888, 997, 998, 999, 9998, 9999, -1, -8, -9, -88, -98, -99, -999}
RARE_LEVEL_N = 30
MANY_LEVELS = 8


def _is_number(value) -> bool:
    return bool(re.fullmatch(r"-?\d+([.,]\d+)?", canonical(value)))


def review_weight(weights: pd.Series, column: str, label: str) -> dict:
    """Estado del peso muestral (las personas sin peso quedan fuera)."""
    lost = int((~(weights > 0)).sum())
    used = weights[weights > 0]
    ratio = float(used.max() / used.mean())
    if lost:
        return _issue("weight", "warning", f"Hay personas sin peso en «{label}»", "Con el peso vacío o a cero no entran en el análisis.",
                      "Comprueba que has elegido la columna correcta.", lost, "filas", _goto("Cambiar el peso", "weight"))
    if ratio > 10:
        return _issue("weight", "info", "Hay pesos muy grandes", f"El mayor es {ratio:.0f} veces la media: unas pocas personas influyen mucho en el resultado.",
                      "Compara los resultados con y sin peso.", action=_goto("Cambiar el peso", "weight"))
    return _issue("weight", "ok", f"Resultados ponderados con «{label}»")


def _n(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def suspicious_codes(series: pd.Series) -> list[str]:
    """Valores que parecen «no sabe / no contesta»: textos habituales, o
    códigos como 99 que quedan muy lejos del resto de valores."""
    values = [canonical(v) for v in series.dropna().unique()]
    found = {v for v in values if looks_like_missing_value(re.sub(r"^-?\d+\s*[.:-]?\s*(?=\D)", "", v))}
    numbers = {}
    for v in values:
        try:
            numbers[v] = float(v)
        except ValueError:
            continue
    regular = [x for x in numbers.values() if x not in SUSPICIOUS_CODES]
    if regular:
        for v, x in numbers.items():
            if x in SUSPICIOUS_CODES and ((x < 0 <= min(regular)) or (x > 0 and max(regular) < x * 0.6)):
                found.add(v)
    return sorted(found)


def _issue(id_, severity, title, detail="", how="", n=None, unit="", action=None) -> dict:
    return {"id": id_, "severity": severity, "title": title, "detail": detail, "how": how,
            "n": n, "unit": unit, "action": action}


def _goto(label: str, target: str, attribute: str | None = None) -> dict:
    return {"type": "goto", "label": label, "target": target, "attribute": attribute}


def _level_checks(values_by_attr: dict, config, out: list[dict], columns_by_attr: dict | None) -> None:
    for attr in config.attributes:
        series = values_by_attr[attr.name]
        codes = suspicious_codes(series)
        if codes:
            n = int(canonical_series(series).isin(codes).sum())
            columns = (columns_by_attr or {}).get(attr.name)
            action = (
                {"type": "missing", "label": "Contar como «sin respuesta»", "columns": columns, "values": codes}
                if columns else _goto("Ver los niveles", "levels", attr.name)
            )
            out.append(_issue(
                f"codes-{attr.name}", "warning", f"«{attr.label}» tiene valores que parecen «no sabe / no contesta»",
                f"Valores: {', '.join(codes)}. Ahora cuentan como un nivel más del atributo.",
                "Si son falta de respuesta, quítalos del análisis. Si son niveles reales, déjalos.", n, "casos", action))
        counts = series.value_counts()
        if attr.continuous:
            counts = counts.iloc[:0]
        elif len(counts) >= MANY_LEVELS and all(_is_number(v) for v in counts.index):
            out.append(_issue(
                f"numeric-{attr.name}", "info", f"«{attr.label}» tiene {len(counts)} valores numéricos",
                "Ahora se calcula un efecto para cada uno.",
                "Si es una cantidad (una edad, un precio…), puedes tratarla como número y obtener un solo efecto.", None, "",
                _goto("Tratar como número", "levels", attr.name)))
        rare = counts[(counts > 0) & (counts < RARE_LEVEL_N)]
        if len(rare):
            out.append(_issue(
                f"rare-{attr.name}", "info", f"«{attr.label}» tiene niveles con muy pocos casos",
                ", ".join(f"{level} ({int(k)})" for level, k in rare.items()) + f". Con menos de {RARE_LEVEL_N} casos, su efecto será muy impreciso.",
                "Puedes agruparlos con otro nivel parecido dándoles la misma etiqueta.", int(rare.sum()), "casos",
                _goto("Agrupar niveles", "levels", attr.name)))
        missing = int(series.isna().sum())
        if missing:
            out.append(_issue(
                f"missing-{attr.name}", "warning" if missing > len(series) * 0.05 else "info",
                f"«{attr.label}» tiene casos sin dato", "Esas filas no entran en el análisis."
                + (" Se está tratando como número: un texto que no lo sea también cuenta como sin dato." if attr.continuous else ""),
                "Si son muchas, revisa que sus columnas estén bien elegidas.", missing, "filas",
                _goto("Revisar los valores", "levels", attr.name) if attr.continuous else _goto("Revisar las columnas", "attributes", attr.name)))


def review_choice(df: pd.DataFrame, long_df: pd.DataFrame, config, columns_by_attr: dict | None = None) -> list[dict]:
    out: list[dict] = []
    n_people = len(df)

    if config.respondent_id and config.respondent_id in df.columns:
        ids = df[config.respondent_id]
        repeated = int(ids.dropna().duplicated(keep=False).sum())
        if repeated:
            out.append(_issue(
                "ids", "warning", "Hay identificadores repetidos",
                f"{_n(repeated)} filas comparten identificador con otra. Se tratarán como la misma persona al calcular los errores.",
                "Comprueba si son respuestas duplicadas o si has elegido otra columna por error.", repeated, "filas",
                _goto("Cambiar el identificador", "identifier")))
        else:
            out.append(_issue("ids", "ok", "Cada persona tiene un identificador distinto"))

    per_set = long_df.groupby("choice_set")["chosen"].agg(["sum", "count"])
    unanswered = int((per_set["count"] == 0).sum())
    n_sets = len(per_set)
    if unanswered:
        unmapped = classify_unmapped_choice_values(df, config)
        bad = unmapped["unrecognized"]
        if bad:
            out.append(_issue(
                "choice", "warning", "Hay respuestas que no corresponden a ningún perfil",
                f"Valores sin asignar: {', '.join(bad[:8])}. {_n(unanswered)} de {_n(n_sets)} elecciones quedan sin perfil elegido.",
                "Indica a qué perfil corresponde cada valor de la columna de elección.", unanswered, "elecciones",
                _goto("Asignar los valores", "choice")))
        else:
            out.append(_issue(
                "choice", "info", "Hay tareas sin responder",
                f"{_n(unanswered)} de {_n(n_sets)} elecciones están vacías o son no respuesta. No entran en el análisis.",
                "Es normal en una encuesta: no hace falta hacer nada.", unanswered, "elecciones"))
        by_task = long_df[long_df["chosen"].isna()].drop_duplicates("choice_set").groupby("task").size()
        empty = [str(t) for t, k in by_task.items() if k >= n_people]
        if empty:
            out.append(_issue(
                "empty-task", "warning", "Hay tareas sin ninguna respuesta", f"Tareas: {', '.join(empty)}.",
                "Elige su columna de elección, o quita la tarea si no se usó.", len(empty), "tareas",
                _goto("Revisar la elección", "choice")))
    else:
        out.append(_issue("choice", "ok", "Todas las tareas tienen un perfil elegido"))

    attrs = config.attribute_names()
    _level_checks({a: long_df[a] for a in attrs}, config, out, columns_by_attr)

    complete = long_df.dropna(subset=attrs)
    if len(complete):
        same = complete.groupby("choice_set")[attrs].nunique().max(axis=1)
        sizes = complete.groupby("choice_set").size()
        identical = int(((same == 1) & (sizes > 1)).sum())
        if identical:
            out.append(_issue(
                "identical", "info", "Algunas tareas enfrentan perfiles idénticos",
                f"En {_n(identical)} de {_n(n_sets)} elecciones los perfiles coinciden en todos los atributos.",
                "Ocurre por azar cuando hay pocos atributos. No sesga, pero esas tareas no informan.", identical, "elecciones"))

    n_tasks = len(config.tasks)
    if n_tasks >= 4:
        chosen = long_df[long_df["chosen"] == 1]
        by_person = chosen.groupby("respondent_id")["profile"].agg(["nunique", "count"])
        same_side = int(((by_person["nunique"] == 1) & (by_person["count"] >= 4)).sum())
        expected = len(by_person) * len(config.profiles) ** (1 - n_tasks)
        if same_side > max(5, 2 * expected):
            out.append(_issue(
                "straight", "info", "Hay personas que eligen siempre el mismo lado",
                f"{_n(same_side)} personas marcan la misma posición en todas sus tareas, más de lo esperable por azar.",
                "Puede indicar poca atención. Prueba a estimar sin ellas para ver si cambia algo.", same_side, "personas"))
    return _sorted(out)


def review_vignette(df: pd.DataFrame, values_by_attr: dict, config, outcome: pd.Series | None) -> list[dict]:
    out: list[dict] = []
    if config.respondent_id and config.respondent_id in df.columns:
        ids = df[config.respondent_id]
        repeated = int(ids.dropna().duplicated(keep=False).sum())
        if repeated:
            out.append(_issue(
                "ids", "info", "Hay personas con varias filas",
                f"{_n(ids.nunique())} personas en {_n(len(df))} filas. Los errores se agrupan por persona.",
                "Es correcto si cada persona valoró varias viñetas.", repeated, "filas",
                _goto("Cambiar el identificador", "identifier")))
        else:
            out.append(_issue("ids", "ok", "Cada persona tiene una sola fila"))
    if outcome is not None:
        column = config.outcome_column
        codes = [c for c in suspicious_codes(df[column]) if re.fullmatch(r"-?\d+(\.\d+)?", c)]
        if codes:
            n = int(canonical_series(df[column]).isin(codes).sum())
            out.append(_issue(
                "codes-outcome", "warning", "La variable de resultado tiene códigos fuera de la escala",
                f"Valores: {', '.join(codes)}. Se están promediando como si fueran puntuaciones.",
                "Lo habitual es que signifiquen «no sabe / no contesta».", n, "casos",
                {"type": "missing", "label": "Contar como «sin respuesta»", "columns": [column], "values": codes}))
        missing = int(outcome.isna().sum())
        if missing:
            out.append(_issue(
                "outcome", "info", "Hay personas que no valoraron el resultado",
                f"{_n(missing)} de {_n(len(df))} filas no tienen un número en la variable de resultado.",
                "No entran en el análisis.", missing, "filas", _goto("Cambiar el resultado", "outcome")))
        else:
            out.append(_issue("outcome", "ok", "Todas las filas tienen un resultado válido"))
    _level_checks(values_by_attr, config, out, {a.name: [a.column] for a in config.attributes})
    return _sorted(out)


def from_issues(issues: list[dict], prefix: str, action: dict | None = None) -> list[dict]:
    """La primera frase hace de título; el resto, de detalle."""
    out = []
    for i, it in enumerate(issues):
        title, _, detail = it["text"].partition(". ")
        out.append(_issue(f"{prefix}-{i}", it["severity"], title.rstrip("."), detail, action=action))
    return out


def _sorted(issues: list[dict]) -> list[dict]:
    rank = {"warning": 0, "info": 1, "ok": 2}
    return sorted(issues, key=lambda it: rank[it["severity"]])
