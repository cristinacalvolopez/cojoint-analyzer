"""Almacén en memoria de los datasets subidos y de sus "conjuntos"
(experimentos) de análisis, indexados por sesión.

Un mismo fichero puede contener más de un experimento (p. ej. un conjoint de
elección y una o varias viñetas administradas a submuestras distintas), así
que cada sesión guarda un dataframe original y una colección de conjuntos;
cada conjunto tiene su propio tipo, su propio filtro de submuestra opcional
(p. ej. `MODULO = 1`) y su propio mapeo/resultado, independientes entre
sí.

No hay persistencia en disco ni base de datos: los datos viven solo mientras
el proceso está en marcha, lo cual es deliberado dado que los datos son
respuestas de encuesta, que pueden ser sensibles.
"""
import time
import uuid

import pandas as pd

from .levels import canonical_series
from .schema import ConjointMappingConfig, SampleFilter, VignetteMappingConfig

SESSION_TTL_SECONDS = 4 * 60 * 60  # 4 horas sin usarla
MAX_HISTORY = 50


class NotFound(KeyError):
    """Sesión o conjunto inexistente; la API lo convierte en un 404."""

    def __str__(self) -> str:
        return str(self.args[0])

_SESSIONS: dict[str, dict] = {}


def _purge_expired() -> None:
    now = time.time()
    expired = [sid for sid, s in _SESSIONS.items() if now - s["last_used"] > SESSION_TTL_SECONDS]
    for sid in expired:
        _SESSIONS.pop(sid, None)


def _get_record(session_id: str) -> dict:
    _purge_expired()
    session = _SESSIONS.get(session_id)
    if session is None:
        raise NotFound("La sesión ha caducado. Vuelve a subir el archivo, o abre tu proyecto si lo guardaste.")
    session["last_used"] = time.time()
    return session


def create_session(df: pd.DataFrame, filename: str, labels: dict[str, str] | None = None, content: bytes = b"") -> str:
    _purge_expired()
    session_id = uuid.uuid4().hex
    _SESSIONS[session_id] = {
        "df": df,
        "filename": filename,
        "content": content,  # fichero original, solo para poder guardar el proyecto
        "last_used": time.time(),
        "labels": dict(labels or {}),
        "recodes": [],
        "added_columns": [],  # variables traídas de otro archivo
        "reshape": None,  # receta para pasar a una fila por persona, si se hizo
        "experiments": {},
        "history": [],
    }
    return session_id


def get_df(session_id: str) -> pd.DataFrame:
    return _get_record(session_id)["df"]


def get_labels(session_id: str) -> dict[str, str]:
    return _get_record(session_id)["labels"]


def get_filename(session_id: str) -> str:
    return _get_record(session_id)["filename"]


def delete_session(session_id: str) -> None:
    _SESSIONS.pop(session_id, None)


# ---------- Historial ----------
# Antes de cada cambio se guarda una foto de la sesión. No duplica los datos:
# los dataframes y mapeos nunca se modifican en el sitio, se sustituyen, así
# que la foto solo guarda referencias a los anteriores.


def record(session_id: str, label: str) -> None:
    session = _get_record(session_id)
    snapshot = {
        "df": session["df"],
        "labels": dict(session["labels"]),
        "recodes": list(session["recodes"]),
        "added_columns": list(session["added_columns"]),
        "reshape": session["reshape"],
        "experiments": {eid: dict(e) for eid, e in session["experiments"].items()},
    }
    session["history"].append({"id": uuid.uuid4().hex[:8], "label": label, "time": time.time(), "snapshot": snapshot})
    del session["history"][:-MAX_HISTORY]


def get_history(session_id: str) -> list[dict]:
    """Del más reciente al más antiguo."""
    return [{k: h[k] for k in ("id", "label", "time")} for h in reversed(_get_record(session_id)["history"])]


def undo(session_id: str, entry_id: str | None = None) -> str:
    """Deshace hasta la entrada indicada, incluida (por defecto, la última)."""
    session = _get_record(session_id)
    history = session["history"]
    index = len(history) - 1 if entry_id is None else next((i for i, h in enumerate(history) if h["id"] == entry_id), -1)
    if index < 0:
        raise NotFound("No hay nada que deshacer.")
    entry = history[index]
    session.update(entry["snapshot"])
    del history[index:]
    return entry["label"]


def discard_last_record(session_id: str) -> None:
    """Olvida la última foto si el cambio que anunciaba no llegó a hacerse."""
    history = _get_record(session_id)["history"]
    if history:
        history.pop()


def clear_history(session_id: str) -> None:
    _get_record(session_id)["history"].clear()


def get_content(session_id: str) -> bytes:
    return _get_record(session_id)["content"]


def get_recodes(session_id: str) -> list[dict]:
    return _get_record(session_id)["recodes"]


def add_derived_column(session_id: str, name: str, series: pd.Series, label: str, recipe: dict | None = None) -> None:
    """Añade una columna calculada (p. ej. una recodificación) al dataframe
    de la sesión, disponible de inmediato en cualquier selector de columnas
    — incluidos los conjuntos ya mapeados, que releen el fichero filtrado
    en el momento de calcular en vez de guardar una copia estática."""
    session = _get_record(session_id)
    df = session["df"].copy(deep=False)
    df[name] = series
    session["df"] = df
    session["labels"] = {**session["labels"], name: label or name}
    if recipe:
        session["recodes"] = [*session["recodes"], recipe]


def get_added_columns(session_id: str) -> list[dict]:
    return _get_record(session_id)["added_columns"]


def remember_added_column(session_id: str, spec: dict) -> None:
    session = _get_record(session_id)
    session["added_columns"] = [*session["added_columns"], spec]


def get_reshape(session_id: str) -> dict | None:
    return _get_record(session_id)["reshape"]


def set_reshaped(session_id: str, df: pd.DataFrame, labels: dict[str, str], spec: dict) -> None:
    """Sustituye los datos por su versión con una fila por persona. Lo que se
    había añadido antes pasa a formar parte de la receta."""
    session = _get_record(session_id)
    before = {"recodes": session["recodes"], "added_columns": session["added_columns"]}
    session.update(df=df, labels=dict(labels), recodes=[], added_columns=[], reshape={**spec, "before": before})


def cached_advice(session_id: str, compute) -> dict:
    """El análisis inicial solo se repite si cambian los datos."""
    session = _get_record(session_id)
    key, result = session.get("advice", (None, None))
    if key is not session["df"]:
        result = compute(session["df"], session["labels"])
        session["advice"] = (session["df"], result)
    return result


# ---------- Conjuntos (experimentos) ----------


def _new_experiment_record(name: str, kind: str, sample_filter: SampleFilter | None = None) -> dict:
    return {
        "id": uuid.uuid4().hex[:12],
        "name": name,
        "kind": kind,
        "sample_filter": sample_filter,
        "missing_codes": {},  # {columna: [valores que cuentan como sin respuesta]}
        "mapping": None,
        "long_df": None,
        "design_df": None,
        "design_filename": None,
        "design_content": None,
    }


def create_experiment(session_id: str, name: str, kind: str = "conjoint", sample_filter: SampleFilter | None = None) -> str:
    session = _get_record(session_id)
    record = _new_experiment_record(name, kind, sample_filter)
    session["experiments"][record["id"]] = record
    return record["id"]


def _get_experiment_record(session_id: str, experiment_id: str) -> dict:
    session = _get_record(session_id)
    experiment = session["experiments"].get(experiment_id)
    if experiment is None:
        raise NotFound("Este experimento ya no existe.")
    return experiment


def _experiment_summary_dict(e: dict) -> dict:
    return {
        "id": e["id"],
        "name": e["name"],
        "kind": e["kind"],
        "sample_filter": e["sample_filter"].model_dump() if e["sample_filter"] else None,
        "missing_codes": e["missing_codes"],
        "is_mapped": e["mapping"] is not None,
        "has_design_file": e.get("design_df") is not None,
        "design_filename": e.get("design_filename"),
    }


def list_experiments(session_id: str) -> list[dict]:
    session = _get_record(session_id)
    return [_experiment_summary_dict(e) for e in session["experiments"].values()]


def list_experiment_records(session_id: str) -> list[dict]:
    """Los registros crudos (con el `mapping` ya resuelto a su modelo
    pydantic, no un resumen), para exportar la configuración completa de la
    sesión — ver `GET /api/session/{session_id}/config`."""
    return list(_get_record(session_id)["experiments"].values())


def get_experiment_summary(session_id: str, experiment_id: str) -> dict:
    return _experiment_summary_dict(_get_experiment_record(session_id, experiment_id))


def rename_experiment(session_id: str, experiment_id: str, name: str) -> None:
    _get_experiment_record(session_id, experiment_id)["name"] = name


def set_experiment_filter(session_id: str, experiment_id: str, sample_filter: SampleFilter | None) -> None:
    experiment = _get_experiment_record(session_id, experiment_id)
    experiment["sample_filter"] = sample_filter
    # Cambiar el filtro invalida cualquier mapeo ya aplicado sobre la submuestra anterior.
    experiment["mapping"] = None
    experiment["long_df"] = None


def duplicate_experiment(session_id: str, experiment_id: str, new_name: str) -> str:
    source = _get_experiment_record(session_id, experiment_id)
    session = _get_record(session_id)
    record = _new_experiment_record(new_name, source["kind"], source["sample_filter"])
    record["missing_codes"] = dict(source["missing_codes"])
    record["mapping"] = source["mapping"]
    record["long_df"] = source["long_df"].copy() if source["long_df"] is not None else None
    record["design_df"] = source["design_df"].copy() if source["design_df"] is not None else None
    record["design_filename"] = source["design_filename"]
    record["design_content"] = source["design_content"]
    session["experiments"][record["id"]] = record
    return record["id"]


def delete_experiment(session_id: str, experiment_id: str) -> None:
    session = _get_record(session_id)
    session["experiments"].pop(experiment_id, None)


def get_experiment_kind(session_id: str, experiment_id: str) -> str:
    return _get_experiment_record(session_id, experiment_id)["kind"]


def get_experiment_filter(session_id: str, experiment_id: str) -> SampleFilter | None:
    return _get_experiment_record(session_id, experiment_id)["sample_filter"]


def set_missing_codes(session_id: str, experiment_id: str, columns: list[str], values: list[str]) -> None:
    experiment = _get_experiment_record(session_id, experiment_id)
    codes = dict(experiment["missing_codes"])
    for column in columns:
        if values:
            codes[column] = values
        else:
            codes.pop(column, None)
    experiment["missing_codes"] = codes


def get_filtered_df(session_id: str, experiment_id: str) -> pd.DataFrame:
    """El dataframe original recortado por el filtro de submuestra del
    conjunto (p. ej. `MODULO == 1`), si tiene uno definido."""
    df = get_df(session_id)
    sample_filter = get_experiment_filter(session_id, experiment_id)
    if sample_filter is not None and sample_filter.column in df.columns:
        df = df[df[sample_filter.column].astype(str).isin(sample_filter.values)]
    codes = _get_experiment_record(session_id, experiment_id)["missing_codes"]
    changed = {c: df[c].mask(canonical_series(df[c]).isin(v)) for c, v in codes.items() if c in df.columns}
    return df.assign(**changed) if changed else df


def set_experiment_mapping(
    session_id: str, experiment_id: str, mapping: ConjointMappingConfig | VignetteMappingConfig, long_df: pd.DataFrame
) -> None:
    experiment = _get_experiment_record(session_id, experiment_id)
    experiment["mapping"] = mapping
    experiment["long_df"] = long_df


def get_experiment_mapping(session_id: str, experiment_id: str) -> ConjointMappingConfig | VignetteMappingConfig | None:
    return _get_experiment_record(session_id, experiment_id)["mapping"]


def get_experiment_long_df(session_id: str, experiment_id: str) -> pd.DataFrame | None:
    return _get_experiment_record(session_id, experiment_id)["long_df"]


def set_experiment_design_df(session_id: str, experiment_id: str, design_df: pd.DataFrame, filename: str, content: bytes = b"") -> None:
    """Fichero de diseño/plan de bloques de un conjunto de tipo
    "conjoint_design": los atributos que vio cada perfil en cada tarea, para
    cruzarlos con las respuestas (ver `app/design_join.py`)."""
    experiment = _get_experiment_record(session_id, experiment_id)
    experiment["design_df"] = design_df
    experiment["design_filename"] = filename
    experiment["design_content"] = content
    # Un nuevo fichero de diseño invalida cualquier mapeo ya aplicado.
    experiment["mapping"] = None
    experiment["long_df"] = None


def get_experiment_design_df(session_id: str, experiment_id: str) -> pd.DataFrame | None:
    return _get_experiment_record(session_id, experiment_id)["design_df"]
