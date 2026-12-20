"""Archivos de elección con una fila por perfil mostrado («formato largo»).

La aplicación trabaja con una fila por persona, así que se reconoce la
estructura y se convierte: las características pasan a columnas
`t1_A_marca`, `t1_B_marca`… y la respuesta a `t1_eleccion`."""
from itertools import combinations

import numpy as np
import pandas as pd

from .design_join import _tokens
from .levels import canonical_series, natural_sort_key

_TASK_WORDS = {"task", "tarea", "set", "screen", "pantalla", "ronda", "round", "escenario", "choiceset", "contest"}
_PROFILE_WORDS = {"profile", "perfil", "alt", "alternativa", "alternative", "opcion", "option", "posicion", "position"}
_CHOICE_WORDS = {"chosen", "choice", "elegido", "eleccion", "selected", "seleccionado", "elige", "y", "win", "winner"}
_ID_WORDS = {"id", "respondent", "resp", "persona", "caseid", "key", "encuesta", "participant", "participante", "responseid", "idnum", "folio"}
_YES = {"1", "si", "sí", "yes", "true", "elegido", "chosen"}
_NO = {"0", "no", "false", "no elegido", "not chosen"}
MAX_CELLS = 400


def _codes(series: pd.Series) -> np.ndarray:
    return pd.factorize(canonical_series(series))[0]


def _varies(codes: np.ndarray, order: np.ndarray, starts: np.ndarray) -> float:
    """Parte de los grupos en que la columna toma más de un valor."""
    s = codes[order]
    return float((np.minimum.reduceat(s, starts) != np.maximum.reduceat(s, starts)).mean())


def _grouping(*keys: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    order = np.lexsort(keys[::-1])
    change = np.any([k[order][1:] != k[order][:-1] for k in keys], axis=0)
    return order, np.r_[0, np.flatnonzero(change) + 1]


def detect_long(df: pd.DataFrame, labels: dict[str, str]) -> dict | None:
    n = len(df)
    if n < 20 or df.shape[1] < 4:
        return None
    codes = {c: _codes(df[c]) for c in df.columns}
    n_levels = {c: int(v.max()) + 1 for c, v in codes.items()}
    complete = {c for c, v in codes.items() if (v >= 0).all()}
    hint = lambda c, words: bool(set(_tokens(c)) & words)

    choices = []
    for c in df.columns:
        if n_levels[c] != 2:
            continue
        values = {v.casefold() for v in canonical_series(df[c]).dropna().unique()}
        if values <= _YES | _NO and len(values & _YES) == 1:
            choices.append(c)
    choices.sort(key=lambda c: not hint(c, _CHOICE_WORDS))
    if not choices:
        return None
    ids = []
    for c in complete:
        if 2 <= n_levels[c] <= n / 4:
            counts = np.bincount(codes[c])
            if counts.min() >= 2 and (counts == np.bincount(counts).argmax()).mean() > 0.8 and (hint(c, _ID_WORDS) or n_levels[c] > 30):
                ids.append(c)
    ids.sort(key=lambda c: (not hint(c, _ID_WORDS), -n_levels[c], list(df.columns).index(c)))

    for id_col in ids[:4]:
        per_person = np.bincount(np.bincount(codes[id_col])).argmax()
        tasks = [c for c in complete if c != id_col and 2 <= n_levels[c] and (n_levels[c] <= 60 or hint(c, _TASK_WORDS))]
        tasks.sort(key=lambda c: (not hint(c, _TASK_WORDS), n_levels[c]))
        for task in tasks:
            order, starts = _grouping(codes[id_col], codes[task])
            sizes = np.diff(np.r_[starts, n])
            size = int(np.bincount(sizes).argmax())
            if not 2 <= size <= 5 or (sizes == size).mean() < 0.95 or per_person / size < 1.5 or per_person > MAX_CELLS:
                continue
            for choice in choices:
                if choice == task:
                    continue
                won = canonical_series(df[choice]).str.casefold().isin(_YES).to_numpy().astype(int)
                totals = np.add.reduceat(won[order], starts)
                if (totals == 1).mean() < 0.8 or totals.max() > 1:
                    continue
                return _describe(df, labels, codes, n_levels, id_col, task, choice, size, per_person // size, order, starts, won, hint)
    return None


def _describe(df, labels, codes, n_levels, id_col, task, choice, size, n_tasks, order, starts, won, hint) -> dict | None:
    n = len(df)
    profile = None
    for c in sorted(df.columns, key=lambda c: not hint(c, _PROFILE_WORDS)):
        if c in (id_col, task, choice) or n_levels[c] != size or (codes[c] < 0).any():
            continue
        if len(np.unique(np.column_stack([codes[id_col], codes[task], codes[c]]), axis=0)) == n:
            profile = c
            break
    by_person = _grouping(codes[id_col])
    attributes, person, other = [], [], []
    for c in df.columns:
        if c in (id_col, task, choice, profile):
            continue
        if n_levels[c] < 1 or _varies(codes[c], *by_person) == 0:
            person.append(c)
        elif _varies(codes[c], order, starts) < 0.05 or n_levels[c] > 100 or n_levels[c] < 2 or _copies(codes[c], won) or (profile and _copies(codes[c], codes[profile])):
            other.append(c)
        else:
            attributes.append(c)
    if not attributes:
        return None
    # Lo que se deduce de otras columnas no puede entrar a la vez: primero salen
    # las combinaciones («color y tamaño» si ya están las dos), luego los
    # resúmenes (la edad por tramos, si está la edad).
    kept = sorted(attributes, key=lambda c: -n_levels[c])
    for c in list(kept):
        rest = [k for k in kept if k != c]
        pairs = ((a, b) for a, b in combinations(rest, 2) if n_levels[a] * n_levels[b] <= n / 50)
        if any(_determines(_pair(codes[a], codes[b]), codes[c]) for a, b in pairs):
            kept.remove(c)
    for c in list(kept):
        if any(_determines(codes[k], codes[c]) for k in kept if k != c):
            kept.remove(c)
    other += [c for c in attributes if c not in kept]
    position = {c: i for i, c in enumerate(df.columns)}
    return {
        "id": id_col, "task": task, "profile": profile, "choice": choice, "attributes": sorted(kept, key=position.get),
        "person": person, "left_out": sorted(other, key=position.get),
        "n_people": n_levels[id_col], "n_tasks": int(n_tasks), "n_profiles": size,
        "attribute_labels": [labels.get(c, c) for c in sorted(kept, key=position.get)],
    }


def _pair(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.where((a >= 0) & (b >= 0), a * (b.max() + 1) + b, -1)


def _determines(a: np.ndarray, b: np.ndarray) -> bool:
    ok = (a >= 0) & (b >= 0)
    return len(np.unique(np.column_stack([a[ok], b[ok]]), axis=0)) == len(np.unique(a[ok]))


def _copies(a: np.ndarray, b: np.ndarray) -> bool:
    return _determines(a, b) and _determines(b, a)


def to_wide(df: pd.DataFrame, labels: dict[str, str], spec: dict) -> tuple[pd.DataFrame, dict[str, str]]:
    """Una fila por persona. `spec` es lo que devuelve `detect_long`."""
    missing = [c for c in [spec["id"], spec["task"], spec["choice"], *spec["attributes"]] if c not in df.columns]
    if missing:
        raise ValueError(f"Faltan columnas para convertir el archivo: {', '.join(missing)}.")
    ids = canonical_series(df[spec["id"]])
    people = pd.Index(ids.drop_duplicates())
    work = pd.DataFrame({"id": ids, "task": canonical_series(df[spec["task"]]), "pos": np.arange(len(df))})
    # La tarea se numera dentro de cada persona: vale igual un 1, 2, 3… que un código único por tarea.
    names = sorted(work["task"].dropna().unique(), key=natural_sort_key)
    work["t"] = work["task"].map({v: i for i, v in enumerate(names)})
    if len(names) > spec["n_tasks"]:
        work["t"] = work.groupby("id")["t"].rank(method="dense").astype(int) - 1
    if spec.get("profile"):
        profiles = canonical_series(df[spec["profile"]])
        work["p"] = profiles.map({v: i for i, v in enumerate(sorted(profiles.dropna().unique(), key=natural_sort_key))})
    else:
        work["p"] = work.groupby(["id", "t"]).cumcount()
    if work.duplicated(["id", "t", "p"]).any():
        raise ValueError("Hay filas repetidas para la misma persona, tarea y perfil.")
    won = canonical_series(df[spec["choice"]]).str.casefold().isin(_YES)

    first = df.loc[~ids.duplicated()].set_axis(people)
    out = {c: first[c] for c in df.columns if c == spec["id"] or c in spec["person"]}
    out_labels = {c: labels.get(c, c) for c in out}
    for t in range(int(work["t"].max()) + 1):
        choice = pd.Series(None, index=people, dtype=object)
        for p in range(int(work["p"].max()) + 1):
            letter = chr(65 + p)
            here = ((work["t"] == t) & (work["p"] == p)).to_numpy()
            for a in spec["attributes"]:
                name = f"t{t + 1}_{letter}_{a}"
                out[name] = df.loc[here, a].set_axis(ids[here]).reindex(people)
                out_labels[name] = f"{labels.get(a, a)} (tarea {t + 1}, perfil {letter})"
            choice[ids[here & won.to_numpy()]] = letter
        out[f"t{t + 1}_eleccion"] = choice
        out_labels[f"t{t + 1}_eleccion"] = f"Elección (tarea {t + 1})"
    return pd.DataFrame(out).reset_index(drop=True), out_labels
