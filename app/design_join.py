"""Conjoint de elección cuyo diseño vive en un fichero aparte.

Algunos experimentos de elección no incrustan los atributos de cada perfil
como columnas del fichero de respuestas: solo guardan qué perfil ganó cada
tarea (p. ej. "Opción 1" vs "Opción 2") y un código de versión
aleatoria asignada al entrevistado. Los atributos reales que vio cada
perfil en cada tarea viven en un fichero de diseño/plan de bloques aparte
(el que generó la herramienta de aleatorización), indexado por versión,
tarea y perfil — y a veces también por una variable de bloque adicional
(p. ej. la región, si el diseño reparte bloques por región).

Este módulo cruza ambos ficheros y produce un fichero largo con la misma
forma que `reshape.wide_to_long()` (`respondent_id`, `task`, `profile`,
`choice_set`, `chosen`, más una columna por atributo), así que
`amce.run_amce`/`run_clogit_amce` y `reshape.reshape_summary` funcionan
sin cambios sobre el resultado.
"""
import re
import unicodedata
from itertools import combinations

import numpy as np
import pandas as pd

from .levels import apply_levels, canonical, canonical_series, natural_sort_key, source_order
from .mapping import infer_choice_value_map, looks_like_missing_value
from .reshape import respondent_keys
from .schema import ExternalDesignMappingConfig
from .weights import read_weights

_CATCH_ALL_HINTS = ("resto", "otra", "otro", "other", "rest", "demás", "demas")
_TRAILING_NUMBER_RE = re.compile(r"(\d+)\s*$")


def suggest_task_profile_columns(design_df: pd.DataFrame) -> dict:
    """Heurística ligera para adivinar qué columna del diseño es la tarea/
    pantalla y cuál el perfil/posición: nombres habituales primero, si no,
    la columna con menos niveles distintos suele ser el perfil (2-4) y la
    siguiente con más la tarea (5-20). Es solo una sugerencia editable.
    """
    task_name_hints = ("set", "tarea", "screen", "pantalla", "task", "escenario")
    profile_name_hints = ("posicion", "posición", "perfil", "profile", "position", "candidato")

    task_col = next((c for c in design_df.columns if c.lower() in task_name_hints), None)
    profile_col = next((c for c in design_df.columns if c.lower() in profile_name_hints), None)

    if task_col is None or profile_col is None:
        numeric_cols = [c for c in design_df.columns if pd.api.types.is_numeric_dtype(design_df[c])]
        by_cardinality = sorted(numeric_cols, key=lambda c: design_df[c].nunique())
        if profile_col is None:
            candidates = [c for c in by_cardinality if c != task_col and 2 <= design_df[c].nunique() <= 4]
            profile_col = candidates[0] if candidates else None
        if task_col is None:
            candidates = [c for c in by_cardinality if c != profile_col and 2 <= design_df[c].nunique() <= 50]
            task_col = candidates[-1] if candidates else None

    return {"design_task_column": task_col, "design_profile_column": profile_col}


def suggest_remaining_columns(design_df: pd.DataFrame, task_col: str | None, profile_col: str | None) -> list[str]:
    return [c for c in design_df.columns if c not in (task_col, profile_col)]


def _tokens(text: str) -> list[str]:
    """Palabras y números de un nombre, sin tildes ni mayúsculas:
    "Versión", "VERSION_VISTA" y "version" comparten «version»."""
    plain = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().casefold()
    return re.findall(r"[a-z]+|\d+", plain)


def _name_score(a: str, b: str) -> int:
    """3 = mismo nombre; 1 = comparten una palabra reconocible; 0 = nada."""
    ta, tb = _tokens(a), _tokens(b)
    if ta and ta == tb:
        return 3
    words_a, words_b = [t for t in ta if len(t) >= 4 and t.isalpha()], [t for t in tb if len(t) >= 4 and t.isalpha()]
    return int(any(x.startswith(y) or y.startswith(x) for x in words_a for y in words_b))


def _looks_like_block(design_df: pd.DataFrame, column: str, task_col: str, profile_col: str) -> bool:
    """Una versión o bloque repite todas las tareas y perfiles el mismo número
    de veces; un atributo aparece repartido de forma irregular."""
    cells = design_df.groupby([column, task_col, profile_col], observed=True).size().unstack([task_col, profile_col])
    return bool(cells.eq(cells.median(axis=1), axis=0).to_numpy().mean() >= 0.9)


def _value_coverage(respondent_df: pd.DataFrame, column: str, design_values: list[str]) -> tuple[float, float]:
    """(parte de las respuestas que encuentra pareja, parte del diseño que se usa)."""
    value_map, _ = suggest_value_map(respondent_df, column, design_values)
    answers = respondent_df[column].dropna().astype(str)
    if answers.empty or not design_values:
        return 0.0, 0.0
    return float(answers.isin(value_map).mean()), len(set(value_map.values())) / len(design_values)


def distinct_values(design_df: pd.DataFrame, column: str) -> list[str]:
    return sorted({canonical(v) for v in design_df[column].dropna().unique()}, key=natural_sort_key)


def find_respondent_column(design_df: pd.DataFrame, design_column: str, respondent_df: pd.DataFrame, by_value: bool = False) -> str | None:
    """Columna de las respuestas equivalente a una del diseño. Vale el mismo
    nombre; uno parecido, solo si además coinciden los valores. `by_value`
    admite que coincidan solo los valores, si hay una única candidata."""
    same = [c for c in respondent_df.columns if _name_score(design_column, c) == 3]
    if same:
        return next((c for c in same if c.casefold() == design_column.casefold()), same[0])
    values = distinct_values(design_df, design_column)
    similar = {c: _value_coverage(respondent_df, c, values) for c in respondent_df.columns if _name_score(design_column, c)}
    good = {c: cov for c, cov in similar.items() if cov[0] >= 0.8 or (cov[0] > 0.1 and cov[1] >= 0.5 and not values[0].isdigit())}
    if good:
        best = max(good.values())
        winners = [c for c, cov in good.items() if cov == best]
        return winners[0] if len(winners) == 1 else None
    if by_value and len(values) >= 5:
        matching = []
        for c in respondent_df.columns:
            if respondent_df[c].nunique() <= 5 * len(values):
                answered, used = _value_coverage(respondent_df, c, values)
                if answered >= 0.98 and used >= 0.9:
                    matching.append(c)
        return matching[0] if len(matching) == 1 else None
    return None


def _has_conflicts(design_df: pd.DataFrame, key_cols: list[str]) -> bool:
    return bool(design_df.drop_duplicates().duplicated(subset=key_cols).any())


def missing_key_columns(design_df: pd.DataFrame, keys: list[str], task_col: str, profile_col: str) -> list[str]:
    """Columnas que faltan como clave para que cada versión, tarea y perfil
    tenga una sola fila en el diseño. Vacío si no falta ninguna, o si no se
    puede saber."""
    base = [*keys, task_col, profile_col]
    if not _has_conflicts(design_df, base):
        return []
    blocks = [c for c in design_df.columns if c not in base and _looks_like_block(design_df, c, task_col, profile_col)]
    for size in (1, 2):
        for extra in combinations(blocks, size):
            if not _has_conflicts(design_df, [*base, *extra]):
                return list(extra)
    return []


def suggest_join_key_columns(
    design_df: pd.DataFrame, respondent_df: pd.DataFrame, remaining_design_columns: list[str],
    task_col: str | None = None, profile_col: str | None = None,
) -> list[str]:
    """Columnas del diseño que son clave de cruce (la versión, la región…) y
    no un atributo del perfil: las que tienen equivalente en las respuestas y,
    además, aquellas sin las que el diseño tendría filas contradictorias.

    Que el nombre coincida no basta: la edad del candidato y la del
    entrevistado pueden llamarse igual. Por eso se comprueba que la columna
    se reparta por el diseño como lo haría una versión.
    """
    known = task_col is not None and profile_col is not None
    found = [
        c for c in remaining_design_columns
        if (not known or _looks_like_block(design_df, c, task_col, profile_col)) and find_respondent_column(design_df, c, respondent_df)
    ]
    if known:
        found += [c for c in missing_key_columns(design_df, found, task_col, profile_col) if c in remaining_design_columns]
    return found


def conflict_message(design_df: pd.DataFrame, config: ExternalDesignMappingConfig, n_conflicts: int) -> str:
    missing = missing_key_columns(design_df, [jk.design_column for jk in config.join_keys], config.design_task_column, config.design_profile_column)
    hint = (f"Marca {' y '.join(f'«{c}»' for c in missing)} como clave de cruce." if missing
            else "Falta marcar como clave de cruce la columna que distingue esas filas (la versión, el bloque…).")
    return (f"El diseño tiene {n_conflicts} filas contradictorias: la misma versión, tarea y perfil con atributos distintos, "
            f"así que no se sabe qué vio cada persona. {hint}")


def _same_value(observed: str, design_value: str) -> bool:
    """Coinciden al pie de la letra, salvo tildes y mayúsculas, o por el número final."""
    if _tokens(observed) == _tokens(design_value):
        return True
    m = _TRAILING_NUMBER_RE.search(canonical(observed))
    return bool(m) and canonical(design_value).isdigit() and int(m.group(1)) == int(canonical(design_value))


def _unused_design_values(respondent_df: pd.DataFrame, design_df: pd.DataFrame, jk) -> list[str]:
    """Valores del diseño que no le tocan a nadie, sin contar el de por defecto."""
    if jk.design_column not in design_df.columns or jk.respondent_column not in respondent_df.columns:
        return []
    observed = set(canonical_series(respondent_df[jk.respondent_column]).dropna())
    used = {canonical(v) for k, v in jk.value_map.items() if canonical(k) in observed}
    used.add(canonical(jk.default_design_value or ""))
    return [v for v in distinct_values(design_df, jk.design_column) if v not in used]


def _likeness(a: str, b: str) -> int:
    """Letras iniciales que comparten las palabras más parecidas de dos nombres."""
    best = 0
    for x in _tokens(a):
        for y in _tokens(b):
            n = next((i for i, (p, q) in enumerate(zip(x, y)) if p != q), min(len(x), len(y)))
            if n >= 5 and n >= 0.7 * max(len(x), len(y)):
                best = max(best, n)
    return best


def suggest_value_map(
    respondent_df: pd.DataFrame, respondent_column: str, design_values: list[str]
) -> tuple[dict[str, str], str | None]:
    """Para una clave de cruce, propone a qué valor del diseño corresponde
    cada valor observado en la columna del entrevistado, en orden de
    fiabilidad decreciente:

    1. El mismo texto, sin contar tildes ni mayúsculas.
    2. El número final coincide con un valor de diseño puramente numérico,
       p. ej. "Versión 19" -> "19" (habitual cuando SPSS convierte un código
       de versión a su etiqueta de texto).
    3. Un nombre muy parecido, si la pareja es única por los dos lados y
       ninguno de los dos la tiene ya. La interfaz lo señala para revisarlo.

    Si sobra exactamente un valor de diseño con pinta de "cajón de sastre"
    (contiene "resto", "otra"...), se propone como valor por defecto para lo
    que no case. `validate_external_design_config` avisa si, al usarlo, queda
    algún valor del diseño que no le toca a nadie.
    """
    observed = sorted(respondent_df[respondent_column].dropna().astype(str).unique())
    by_text = {tuple(_tokens(v)) or (v.strip().casefold(),): v for v in design_values}
    by_exact = {v.strip().casefold(): v for v in design_values}
    by_number = {int(canonical(v)): v for v in design_values if canonical(v).isdigit()}

    value_map: dict[str, str] = {}
    for v in observed:
        match = by_exact.get(canonical(v).casefold()) or by_text.get(tuple(_tokens(v)))
        if not match:
            m = _TRAILING_NUMBER_RE.search(canonical(v))
            if m:
                match = by_number.get(int(m.group(1)))
        if match:
            value_map[v] = match

    catch_all = [v for v in design_values if any(t in _CATCH_ALL_HINTS for t in _tokens(v))]
    default_design_value = catch_all[0] if len(catch_all) == 1 else None

    free = [v for v in design_values if v not in value_map.values() and v != default_design_value]
    loose = [v for v in observed if v not in value_map and not looks_like_missing_value(v)]
    if len(free) * len(loose) <= 10_000:
        pairs = [(o, d) for o in loose for d in free if _likeness(o, d)]
        for o, d in pairs:
            if sum(p[0] == o for p in pairs) == 1 and sum(p[1] == d for p in pairs) == 1:
                value_map[o] = d

    return value_map, default_design_value


def suggest_choice_columns(respondent_df: pd.DataFrame, tasks: list[str], profiles: list[str] | None = None) -> dict[str, str]:
    """Para cada tarea (tal y como aparece en la columna de tarea del
    diseño, p. ej. "1".."10"), busca en el fichero de respuestas la columna
    correspondiente, asumiendo el patrón habitual de una columna por
    pantalla con un mismo prefijo y el número de tarea al final (p. ej.
    "TAREA_1".."TAREA_10").

    Un cuestionario real tiene muchas columnas que terminan en "1", "2"…
    (p. ej. "P8_1", "P9#1"). Por eso se agrupan por su "familia"
    (incluyendo el separador antes del número) y solo valen las que cubren
    todas las tareas. Si hay varias, se prefiere la única cuyas respuestas
    son exactamente los `profiles`; si sigue habiendo duda, no se propone
    nada y hay que elegirlas a mano.
    """
    def number(text: str) -> str:
        return str(int(text)) if text.isdigit() else text

    wanted = {str(t): number(canonical(t)) for t in tasks}

    families: dict[str, dict[str, str]] = {}
    for col in respondent_df.columns:
        m = _TRAILING_NUMBER_RE.search(col)
        if m:
            families.setdefault(col[: m.start(1)], {})[number(m.group(1))] = col

    covering = [f for f in families.values() if set(wanted.values()) <= set(f)]
    if len(covering) > 1 and profiles:
        def fits(family: dict[str, str]) -> bool:
            columns = {t: family[n] for t, n in wanted.items()}
            answers = {v for c in columns.values() for v in respondent_df[c].dropna().astype(str).unique()}
            answers = {v for v in answers if not looks_like_missing_value(v)}
            if len(answers) != len(profiles):
                return False
            value_map, unmapped = infer_choice_value_map(respondent_df, columns, profiles)
            return not unmapped and len(value_map) == len(profiles)

        covering = [f for f in covering if fits(f)]
    if len(covering) != 1:
        return {}
    return {t: covering[0][n] for t, n in wanted.items()}


def validate_external_design_config(
    respondent_df: pd.DataFrame, design_df: pd.DataFrame, config: ExternalDesignMappingConfig
) -> list[dict]:
    """Devuelve `[{"text":..., "severity": "warning"|"info"}, ...]`. Lista
    vacía = ok. No lanza excepción: dejamos que la interfaz muestre los
    avisos y la usuaria decida.
    """
    issues: list[dict] = []
    report = join_report(respondent_df, design_df, config)

    def warn(text: str) -> None:
        issues.append({"text": text, "severity": "warning"})

    def info(text: str) -> None:
        issues.append({"text": text, "severity": "info"})

    if config.design_task_column not in design_df.columns:
        warn(f'La columna de tarea "{config.design_task_column}" no existe en el fichero de diseño.')
    if config.design_profile_column not in design_df.columns:
        warn(f'La columna de perfil "{config.design_profile_column}" no existe en el fichero de diseño.')

    for attr in config.attributes:
        if attr.design_column not in design_df.columns:
            warn(f'La columna "{attr.design_column}" del atributo "{attr.name}" no existe en el fichero de diseño.')

    for jk in config.join_keys:
        if jk.design_column not in design_df.columns:
            warn(f'La columna de cruce "{jk.design_column}" no existe en el fichero de diseño.')
        if jk.respondent_column not in respondent_df.columns:
            warn(f'La columna de cruce "{jk.respondent_column}" no existe en el fichero de respuestas.')
        elif jk.value_map or jk.default_design_value:
            observed_series = respondent_df[jk.respondent_column].dropna().astype(str)
            observed = set(observed_series.unique())
            translated = {canonical(k) for k in jk.value_map}
            unmapped = {v for v in observed if canonical(v) not in translated}
            if jk.default_design_value:
                # Nada de lo no traducido se pierde (cae en el valor por defecto),
                # pero un valor que solo caiga ahí porque nunca se comprobó de
                # verdad (p. ej. "Costa del Norte" cayendo en "Resto de zonas" en
                # vez de en "Zona Norte") es un error silencioso: lo señalamos
                # como aviso informativo para que se revise la tabla, no porque
                # vaya a romper nada.
                defaulted = sorted(v for v in unmapped if not looks_like_missing_value(v))
                n_defaulted = int(observed_series.isin(defaulted).sum())
                unused = _unused_design_values(respondent_df, design_df, jk)
                if defaulted and unused:
                    # Sobran valores a los dos lados: lo más probable es que sean el mismo escrito de otra forma.
                    warn(
                        f"Nadie tiene asignado {', '.join(f'«{v}»' for v in unused)} del diseño (columna «{jk.design_column}»). "
                        f"Puede estar escrito de otra forma en las respuestas: {n_defaulted} fila(s) reciben el valor por defecto "
                        f"«{jk.default_design_value}» con estos valores: {', '.join(defaulted)}. Si alguno es el mismo, emparéjalo en la tabla del cruce."
                    )
                elif defaulted:
                    info(
                        f'La clave de cruce "{jk.respondent_column}" asigna el valor por defecto '
                        f'"{jk.default_design_value}" a {n_defaulted} fila(s) con estos valores: '
                        f"{', '.join(defaulted)}. Revisa si alguno debería cruzar con otro valor del diseño "
                        "en vez de con el valor por defecto."
                    )
            by_likeness = [(k, v) for k, v in jk.value_map.items() if canonical(k) in {canonical(o) for o in observed} and not _same_value(k, v)]
            if by_likeness:
                info(
                    "Hay valores emparejados con nombres distintos: " + ", ".join(f"«{k}» con «{v}»" for k, v in by_likeness[:8])
                    + ". Comprueba que son lo mismo."
                )
            if unmapped and not jk.default_design_value:
                missing_like = sorted(v for v in unmapped if looks_like_missing_value(v))
                unrecognized = sorted(v for v in unmapped if not looks_like_missing_value(v))
                # Si el cruce real los deja fuera, el aviso de abajo ya lo cuenta.
                if unrecognized and not report["n_unmatched"]:
                    warn(
                        f'La clave de cruce "{jk.respondent_column}" tiene valores sin traducir y sin un valor '
                        f"por defecto: {', '.join(unrecognized)}. Esas filas no podrán cruzarse con el diseño."
                    )
                if missing_like:
                    info(f'La clave de cruce "{jk.respondent_column}" tiene valores de no respuesta: {", ".join(missing_like)}.')

    for task, choice_col in config.choice_columns.items():
        if choice_col not in respondent_df.columns:
            warn(f'La columna de elección "{choice_col}" de la tarea "{task}" no existe en el fichero de respuestas.')

    if report["n_unmatched"]:
        warn(
            f"{report['n_unmatched']} de {report['n_people']} personas vieron una versión que no está en el fichero de "
            f"diseño. Valores sin pareja: {', '.join(report['unmatched_values'])}. Esas personas quedan fuera del análisis."
        )
    if report["n_missing_key"]:
        warn(
            f"{report['n_missing_key']} personas no tienen dato en la clave de cruce. No se puede saber qué "
            "perfiles vieron, así que quedarán fuera del análisis. Si hicieron otro experimento, indícalo en «Submuestra»."
        )
    if report["n_conflicts"]:
        warn(conflict_message(design_df, config, report["n_conflicts"]))

    return issues


def join_report(respondent_df: pd.DataFrame, design_df: pd.DataFrame, config: ExternalDesignMappingConfig) -> dict:
    """Comprueba el cruce de verdad, no solo que existan las columnas:
    cuántas personas no encuentran su versión en el diseño, por qué, y si el
    diseño tiene filas contradictorias para una misma combinación."""
    join_cols = [jk.design_column for jk in config.join_keys]
    report = {"n_people": len(respondent_df), "n_missing_key": 0, "n_unmatched": 0, "unmatched_values": [], "n_conflicts": 0}
    key_cols = [*join_cols, config.design_task_column, config.design_profile_column]
    attr_cols = [a.design_column for a in config.attributes]
    if any(c not in design_df.columns for c in [*key_cols, *attr_cols]):
        return report
    unique_rows = design_df[list(dict.fromkeys([*key_cols, *attr_cols]))].drop_duplicates()
    report["n_conflicts"] = int(unique_rows.duplicated(subset=key_cols).sum())
    if join_cols:
        join_df = _resolve_join_frame(respondent_df, config)
        missing = join_df.isna().any(axis=1)
        raw_missing = pd.Series(False, index=respondent_df.index)
        for jk in config.join_keys:
            if jk.respondent_column in respondent_df.columns:
                raw_missing |= respondent_df[jk.respondent_column].isna()
        available = set(map(tuple, pd.DataFrame({c: canonical_series(design_df[c]) for c in join_cols}).dropna().to_numpy()))
        found = pd.Series([tuple(r) in available for r in join_df.to_numpy()], index=join_df.index)
        unmatched = ~raw_missing & (missing | ~found)
        report["n_missing_key"] = int(raw_missing.sum())
        report["n_unmatched"] = int(unmatched.sum())
        cols = [jk.respondent_column for jk in config.join_keys if jk.respondent_column in respondent_df.columns]
        rows = respondent_df.loc[unmatched, cols].drop_duplicates().head(8)
        report["unmatched_values"] = [" / ".join(canonical(v) for v in r) for r in rows.to_numpy()]
    return report


def _resolve_join_frame(respondent_df: pd.DataFrame, config: ExternalDesignMappingConfig) -> pd.DataFrame:
    join_df = pd.DataFrame(index=respondent_df.index)
    for jk in config.join_keys:
        if jk.respondent_column not in respondent_df.columns:
            join_df[jk.design_column] = np.nan
            continue
        raw = canonical_series(respondent_df[jk.respondent_column])
        if jk.value_map or jk.default_design_value:
            value_map = {canonical(k): canonical(v) for k, v in jk.value_map.items()}
            mapped = raw.map(value_map)
            if jk.default_design_value:
                # Solo para quien tiene un valor que no se tradujo. A quien no
                # tiene dato no se le puede suponer ninguno: queda sin cruzar.
                # Un «NS/NC» tampoco dice qué versión vio.
                fallback = mapped.isna() & raw.notna() & ~raw.map(lambda v: isinstance(v, str) and looks_like_missing_value(v))
                mapped[fallback] = canonical(jk.default_design_value)
        else:
            mapped = raw
        join_df[jk.design_column] = mapped.astype(object)
    return join_df


def build_long_df(
    respondent_df: pd.DataFrame, design_df: pd.DataFrame, config: ExternalDesignMappingConfig
) -> pd.DataFrame:
    respondent, row_key = respondent_keys(respondent_df, config.respondent_id)

    weights = read_weights(respondent_df, config.weight_column) if config.weight_column else None

    join_df = _resolve_join_frame(respondent_df, config)
    join_cols = [jk.design_column for jk in config.join_keys]
    attr_cols = [a.design_column for a in config.attributes]
    task_col = config.design_task_column
    profile_col = config.design_profile_column

    blocks: list[pd.DataFrame] = []
    for task in config.tasks:
        choice_col = config.choice_columns.get(task)
        raw_choice = (
            respondent_df[choice_col].astype(str) if choice_col and choice_col in respondent_df.columns else None
        )
        chosen_profile = raw_choice.map(config.choice_value_map) if raw_choice is not None else None

        design_task_subset = design_df[design_df[task_col].astype(str) == str(task)]

        for profile in config.profiles:
            profile_rows = design_task_subset[design_task_subset[profile_col].astype(str) == str(profile)]

            block = pd.DataFrame(index=respondent_df.index)
            block["respondent_id"] = respondent
            block["task"] = str(task)
            block["profile"] = str(profile)
            block["choice_set"] = row_key + "__" + str(task)

            if join_cols:
                merge_left = join_df.copy()
                merge_left["_respondent_idx"] = respondent_df.index
                # El fichero de diseño casi siempre trae las claves de cruce como
                # número (int); el lado de las respuestas ya se ha convertido a
                # texto (por si hubo que traducir valores como "Versión 19" ->
                # "19"). Se homogeneiza a texto en ambos lados para poder cruzar.
                design_side = profile_rows[join_cols + attr_cols].copy()
                for col in join_cols:
                    design_side[col] = canonical_series(design_side[col])
                merged = merge_left.merge(
                    design_side.dropna(subset=join_cols).drop_duplicates(subset=join_cols),
                    on=join_cols,
                    how="left",
                )
                merged = merged.set_index("_respondent_idx")
                for attr in config.attributes:
                    block[attr.name] = merged[attr.design_column]
            else:
                # Sin clave de cruce: el diseño no varía por entrevistado (una sola
                # combinación de atributos por tarea+perfil para todo el mundo).
                for attr in config.attributes:
                    value = profile_rows[attr.design_column].iloc[0] if not profile_rows.empty else np.nan
                    block[attr.name] = value

            if chosen_profile is not None:
                block["chosen"] = (chosen_profile == str(profile)).astype("Int64")
                block.loc[chosen_profile.isna(), "chosen"] = pd.NA
            else:
                block["chosen"] = pd.NA
            if weights is not None:
                block["weight"] = weights

            blocks.append(block)

    long_df = pd.concat(blocks, ignore_index=True)
    for attr in config.attributes:
        long_df[attr.name] = apply_levels(long_df[attr.name], attr, source_order([design_df[attr.design_column]]))
    long_df = long_df.sort_values(["respondent_id", "task", "profile"]).reset_index(drop=True)
    return long_df
