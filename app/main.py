import json
import logging
import sys
from pathlib import Path
from urllib.parse import quote

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

import numpy as np
import pandas as pd

from . import advisor as advisormod
from . import amce as amcemod
from . import codebook as codebookmod
from . import crosstab as crosstabmod
from . import design_join as designmod
from . import explain as explainmod
from . import explore as exploremod
from . import export as exportmod
from . import groups as groupsmod
from . import levels as levelsmod
from . import longform as longmod
from . import mapping as mappingmod
from . import merge as mergemod
from . import project as projectmod
from . import reshape as reshapemod
from . import review as reviewmod
from . import store
from . import vignette as vignettemod
from .readers import read_dataset
from .schema import (
    AcceptProposals,
    AddedColumn,
    AmceRequest,
    ConjointMappingConfig,
    BatteryEstimateRequest,
    CodebookApply,
    CrosstabRequest,
    ExperimentCreate,
    ExperimentDuplicate,
    ExperimentUpdate,
    ExploreRequest,
    ExternalDesignMappingConfig,
    GroupsRequest,
    LevelsUpdate,
    MissingCodes,
    MultiResponseRequest,
    OrdinalOutcome,
    RecodeRequest,
    SampleFilter,
    SessionConfig,
    TableExportRequest,
    VignetteEstimateRequest,
    VignetteMappingConfig,
)
from .samples import SAMPLES
from .weights import read_weights

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys._MEIPASS)  # type: ignore[attr-defined]
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
SAMPLES_DIR = BASE_DIR / "sample_data"
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB

app = FastAPI(title="Cojoint Analyzer")


@app.exception_handler(store.NotFound)
async def not_found(_request, exc: store.NotFound):
    return JSONResponse({"detail": str(exc)}, status_code=404)


def _get_df_or_404(session_id: str):
    try:
        return store.get_df(session_id)
    except KeyError as e:
        raise HTTPException(404, str(e))


def _get_experiment_or_404(session_id: str, experiment_id: str) -> dict:
    _get_df_or_404(session_id)
    try:
        return store.get_experiment_summary(session_id, experiment_id)
    except KeyError as e:
        raise HTTPException(404, str(e))


_KIND_LABELS = {"conjoint": "elección", "vignette": "viñeta", "conjoint_design": "elección con diseño externo"}


def _require_kind(session_id: str, experiment_id: str, kind: str | tuple[str, ...]) -> None:
    allowed = (kind,) if isinstance(kind, str) else kind
    actual = store.get_experiment_kind(session_id, experiment_id)
    if actual not in allowed:
        wanted = " o ".join(f'"{_KIND_LABELS.get(k, k)}"' for k in allowed)
        raise HTTPException(400, f'Este conjunto es de tipo "{_KIND_LABELS.get(actual, actual)}", no {wanted}.')


def _get_long_df_or_400(session_id: str, experiment_id: str):
    _get_experiment_or_404(session_id, experiment_id)
    long_df = store.get_experiment_long_df(session_id, experiment_id)
    if long_df is None:
        raise HTTPException(400, "Confirma primero el diseño de este experimento.")
    return long_df


# ---------- Carga de datos ----------


def _read_or_400(filename: str, content: bytes):
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "El archivo supera el límite de 50 MB.")
    try:
        df, labels = read_dataset(filename, content)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(400, f"No se pudo leer el archivo: {e}")
    if df.shape[1] == 0:
        raise HTTPException(400, "El archivo no contiene columnas.")
    return df, labels


def _open_session(filename: str, content: bytes) -> str:
    df, labels = _read_or_400(filename, content)
    return store.create_session(df, filename, labels, content)


def _columns(session_id: str) -> list[dict]:
    labels = store.get_labels(session_id)
    return [{"name": c, "label": labels.get(c, c)} for c in store.get_df(session_id).columns]


def _session_payload(session_id: str) -> dict:
    df = store.get_df(session_id)
    return {
        "session_id": session_id,
        "filename": store.get_filename(session_id),
        "n_rows": int(df.shape[0]),
        "n_cols": int(df.shape[1]),
        "columns": _columns(session_id),
        # No se crea ningún conjunto todavía: el primer paso, antes de nada,
        # es que el usuario elija de qué tipo es su primer conjunto (ver
        # POST /api/experiments/{session_id}). Antes se creaba uno "de
        # elección" por defecto en silencio, lo que confundía cuando el
        # primer experimento del fichero era en realidad una viñeta.
        "experiments": store.list_experiments(session_id),
        "history": store.get_history(session_id),
    }


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    return _session_payload(_open_session(file.filename, await file.read()))


@app.get("/api/session/{session_id}")
async def get_session(session_id: str):
    return _session_payload(session_id)


@app.get("/api/columns/{session_id}/overview")
async def columns_overview(session_id: str):
    """Ficha de cada variable para el paso «Datos»: tipo, niveles y huecos."""
    df = _get_df_or_404(session_id)
    labels = store.get_labels(session_id)
    out = []
    for c in df.columns:
        col = exploremod.blank_to_missing(df[c])
        counts = col.value_counts()
        counts = counts[counts > 0]
        numeric = pd.api.types.is_numeric_dtype(col) and not pd.api.types.is_bool_dtype(col)
        kind = "constante" if len(counts) <= 1 else "numérica" if numeric and len(counts) > 10 else "categorías" if len(counts) <= 20 else "texto"
        item = {"name": c, "label": labels.get(c, c), "kind": kind, "n_valid": int(col.notna().sum()),
                "n_missing": int(col.isna().sum()), "n_levels": int(len(counts))}
        if kind == "numérica":
            item["range"] = [float(col.min()), float(col.max())]
            item["mean"] = float(col.mean())
        else:
            item["top"] = [{"value": levelsmod.canonical(v), "n": int(n)} for v, n in counts.head(3).items()]
        out.append(item)
    return {"columns": out, "n_rows": int(len(df))}


@app.get("/api/variables/{session_id}")
async def variables(session_id: str):
    df = _get_df_or_404(session_id)
    labels = store.get_labels(session_id)
    columns = [{"name": c, "label": labels.get(c, c)} for c in df.columns]
    return {"n_rows": int(df.shape[0]), "columns": columns}


@app.get("/api/columns/{session_id}/values")
async def column_values(session_id: str, column: str, limit: int = 2000):
    df = _get_df_or_404(session_id)
    if column not in df.columns:
        raise HTTPException(404, f'La columna "{column}" no existe en el fichero.')
    counts = df[column].astype(str).value_counts(dropna=False)
    values = [{"value": v, "n": int(n)} for v, n in counts.items()]
    return {"values": values[:limit], "n_distinct": int(len(counts))}


_RECODE_OPERATORS = {
    ">=": lambda s, t: s >= t,
    ">": lambda s, t: s > t,
    "<=": lambda s, t: s <= t,
    "<": lambda s, t: s < t,
    "==": lambda s, t: s == t,
}


@app.post("/api/columns/{session_id}/recode")
async def recode_column(session_id: str, payload: RecodeRequest):
    return _recode(session_id, payload)


def _recode(session_id: str, payload: RecodeRequest) -> dict:
    df = _get_df_or_404(session_id)
    if payload.source_column not in df.columns:
        raise HTTPException(404, f'La columna "{payload.source_column}" no existe en el fichero.')
    if payload.new_column in df.columns:
        raise HTTPException(400, f'Ya existe una columna llamada "{payload.new_column}".')

    numeric = vignettemod.coerce_scale_numeric(df[payload.source_column])
    if numeric.notna().sum() == 0:
        raise HTTPException(400, f'La columna "{payload.source_column}" no tiene ningún valor numérico que recodificar.')

    store.record(session_id, f"Nueva variable «{payload.new_column}»")
    condition = _RECODE_OPERATORS[payload.operator](numeric, payload.threshold)
    recoded = pd.Series(pd.NA, index=df.index, dtype="object")
    recoded[numeric.notna() & condition] = payload.true_label
    recoded[numeric.notna() & ~condition] = payload.false_label

    label = payload.new_label or f"{payload.new_column} ({payload.source_column} {payload.operator} {payload.threshold:g})"
    store.add_derived_column(session_id, payload.new_column, recoded, label, payload.model_dump())
    return {"columns": _columns(session_id), "new_column": payload.new_column}


# ---------- Variables de otro archivo (p. ej. el peso) ----------


@app.post("/api/columns/{session_id}/other-file")
async def inspect_other_file(session_id: str, file: UploadFile = File(...)):
    """Columnas de otro archivo y cómo emparejarlo con los datos. No guarda nada."""
    df = _get_df_or_404(session_id)
    other, labels = _read_or_400(file.filename, await file.read())
    here, there = mergemod.suggest_keys(df, other)
    return {"n_rows": int(len(other)), "key_here": here, "key_there": there,
            "columns": [{"name": c, "label": labels.get(c, c)} for c in other.columns]}


@app.post("/api/columns/{session_id}/add")
async def add_columns(session_id: str, file: UploadFile = File(...), key_here: str = Form(...), key_there: str = Form(...), columns: str = Form(...)):
    """Añade a los datos las `columns` (lista JSON) del otro archivo."""
    df = _get_df_or_404(session_id)
    other, labels = _read_or_400(file.filename, await file.read())
    try:
        wanted = [str(c) for c in json.loads(columns)]
    except (json.JSONDecodeError, TypeError):
        raise HTTPException(400, "La lista de variables no es válida.")
    if key_here not in df.columns or key_there not in other.columns or any(c not in other.columns for c in wanted):
        raise HTTPException(400, "Alguna de las columnas elegidas no existe.")
    if not wanted:
        raise HTTPException(400, "Elige al menos una variable.")
    specs, taken = [], set(df.columns)
    try:
        for c in wanted:
            name, i = c, 2
            while name in taken:
                name, i = f"{c}_{i}", i + 1
            taken.add(name)
            label = labels.get(c, c)
            specs.append(AddedColumn(key_column=key_here, new_column=name, label=name if label == c else label,
                                     values=mergemod.values_by_key(other, key_there, c)))
    except ValueError as e:
        raise HTTPException(400, str(e))
    matched = int(levelsmod.canonical_series(df[key_here]).isin(set(specs[0].values)).sum())
    if not matched:
        raise HTTPException(400, f"Ninguna persona coincide entre «{key_here}» y «{key_there}». Elige otras columnas de identificación.")
    store.record(session_id, f"Añadir {', '.join(f'«{s.new_column}»' for s in specs)} desde otro archivo")
    for spec in specs:
        _add_column(session_id, spec)
    return {"columns": _columns(session_id), "added": [s.new_column for s in specs], "n_matched": matched, "n_rows": int(len(df))}


def _add_column(session_id: str, spec: AddedColumn) -> None:
    series = mergemod.column_from(store.get_df(session_id), spec.key_column, spec.values)
    store.add_derived_column(session_id, spec.new_column, series, spec.label)
    store.remember_added_column(session_id, spec.model_dump())


@app.delete("/api/session/{session_id}")
async def remove_session(session_id: str):
    store.delete_session(session_id)
    return {"ok": True}


# ---------- Primer análisis: propuestas ----------


def _used_by(proposal: dict, experiments: list[dict]) -> str | None:
    """Experimento que ya recoge esta propuesta, se creara como se creara."""
    for e in experiments:
        if e["kind"] != proposal["kind"]:
            continue
        m = e["mapping"]
        if m is None:
            if (e["sample_filter"].model_dump() if e["sample_filter"] else None) == proposal["sample_filter"]:
                return e["id"]
            continue
        columns = (set(m.choice_columns.values()) if e["kind"] == "conjoint_design" else {a.column for a in m.attributes} if e["kind"] == "vignette"
                   else {c for a in m.attributes for by in a.columns.values() for c in by.values()})
        if columns & set(proposal["key_columns"]):
            return e["id"]
    return None


@app.get("/api/session/{session_id}/advice")
def get_advice(session_id: str):
    """Qué experimentos parece contener el archivo y qué falta. No cambia nada."""
    try:
        advice = store.cached_advice(session_id, advisormod.analyze)
    except store.NotFound:
        raise
    except Exception:
        logging.exception("No se pudo analizar el archivo")
        return {"error": True, "proposals": [], "unresolved": [], "files": [], "checks": [], "multi": [], "weights": [],
                "weight": None, "id_column": None, "long": None, "is_design": False, "n_people": int(len(store.get_df(session_id)))}
    experiments = store.list_experiment_records(session_id)
    proposals = []
    for p in advice["proposals"]:
        used = _used_by(p, experiments)
        experiments = [e for e in experiments if e["id"] != used]
        proposals.append({**p, "used_by": used})
    return {**advice, "proposals": proposals, "error": False}


@app.post("/api/session/{session_id}/accept")
def accept_proposals(session_id: str, payload: AcceptProposals):
    """Crea los experimentos propuestos. Los que no se puedan confirmar (falta
    el diseño, o un dato) se crean igualmente, para completarlos a mano."""
    proposals = [p for p in get_advice(session_id)["proposals"] if p["id"] in payload.ids and not p["used_by"]]
    if not proposals:
        raise HTTPException(400, "Esta propuesta ya no está disponible. Vuelve a abrir «Datos».")
    names = ", ".join(f"«{p['name']}»" for p in proposals)
    store.record(session_id, f"Usar la propuesta {names}" if len(proposals) == 1 else f"Usar las propuestas {names}")
    created = []
    for p in proposals:
        sample_filter = SampleFilter(**p["sample_filter"]) if p["sample_filter"] else None
        experiment_id = store.create_experiment(session_id, p["name"], p["kind"], sample_filter)
        item = {"id": experiment_id, "proposal": p["id"], "name": p["name"], "confirmed": False, "problem": None}
        complete = p["mapping"] is not None and (p["kind"] != "conjoint" or p["mapping"]["choice_columns"])
        if payload.confirm and complete:
            try:
                _apply(session_id, experiment_id, _MAPPING_MODELS[p["kind"]](**p["mapping"]))
                item["confirmed"] = True
            except HTTPException as e:
                item["problem"] = str(e.detail)
        created.append(item)
    return {**_session_payload(session_id), "created": created}


def _reshape_long(session_id: str, spec: dict) -> None:
    wide, labels = longmod.to_wide(store.get_df(session_id), store.get_labels(session_id), spec)
    store.set_reshaped(session_id, wide, labels, {k: v for k, v in spec.items() if k != "before"})


@app.post("/api/session/{session_id}/to-wide")
def reshape_to_wide(session_id: str):
    """Pasa un archivo con una fila por perfil a una fila por persona."""
    spec = get_advice(session_id)["long"]
    if not spec:
        raise HTTPException(400, "Este archivo ya tiene una fila por persona.")
    if store.list_experiments(session_id):
        raise HTTPException(400, "Elimina antes los experimentos que hayas creado: se hicieron con el archivo tal como está.")
    store.record(session_id, "Pasar a una fila por persona")
    try:
        _reshape_long(session_id, spec)
    except ValueError as e:
        store.discard_last_record(session_id)
        raise HTTPException(400, str(e))
    return _session_payload(session_id)


# ---------- Explorar ----------


def _weights_or_400(df: pd.DataFrame, column: str | None) -> pd.Series:
    if not column:
        return pd.Series(1.0, index=df.index)
    try:
        return read_weights(df, column).fillna(0)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/explore/{session_id}")
def explore(session_id: str, payload: ExploreRequest):
    df, labels = _get_df_or_404(session_id), store.get_labels(session_id)
    flt = payload.sample_filter
    needed = [*payload.columns, payload.by, payload.weight_column, payload.person_column, flt.column if flt else None]
    unknown = [c for c in needed if c and c not in df.columns]
    if unknown:
        raise HTTPException(400, f"No existe la variable «{unknown[0]}».")
    if flt:
        df = df[df[flt.column].astype(str).isin(flt.values)]
        if df.empty:
            raise HTTPException(400, "Ninguna fila cumple ese filtro.")
    df = df.reset_index(drop=True)
    weights = _weights_or_400(df, payload.weight_column)
    person, _ = reshapemod.respondent_keys(df, payload.person_column)
    first = payload.columns[0]
    try:
        if len(payload.columns) > 1:
            out = exploremod.describe_multi(df, payload.columns, labels, weights, payload.by)
        elif payload.by and payload.by != first:
            out = exploremod.describe_two(df, first, payload.by, labels, weights, person)
        else:
            out = exploremod.describe_one(df[first], weights)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"column": first, "column_label": labels.get(first, first), **out, "weighted": bool(payload.weight_column), "n_rows": int(len(df))}


@app.get("/api/explore/{session_id}/summary")
def explore_summary(session_id: str, weight_column: str | None = None):
    df = _get_df_or_404(session_id).reset_index(drop=True)
    if weight_column and weight_column not in df.columns:
        raise HTTPException(400, "Esa variable de peso no existe.")
    content = exploremod.summary_workbook(df, store.get_labels(session_id), _weights_or_400(df, weight_column))
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers=_attachment(f"{Path(store.get_filename(session_id)).stem}_resumen.xlsx"))


@app.get("/api/session/{session_id}/config")
async def export_session_config(session_id: str):
    """Configuración de todos los conjuntos de la sesión (tipo, filtro de
    submuestra y mapeo ya aplicado), para descargar y poder continuar
    trabajando en otra sesión más adelante: basta con volver a subir el
    mismo fichero de datos y reimportar este JSON para recrear los
    conjuntos sin rehacer el mapeo a mano. No incluye los datos en sí, ni
    el fichero de diseño de un conjunto "elección con diseño externo" (hay
    que volver a subirlo aparte; por eso su mapeo no se puede reaplicar
    solo con este archivo)."""
    return _config(session_id)


def _config(session_id: str) -> dict:
    records = store.list_experiment_records(session_id)
    return {
        "app": "cojoint-analyzer",
        "config_version": 2,
        "source_filename": store.get_filename(session_id),
        "reshape": store.get_reshape(session_id),
        "recodes": store.get_recodes(session_id),
        "experiments": [
            {
                "name": e["name"],
                "kind": e["kind"],
                "sample_filter": e["sample_filter"].model_dump() if e["sample_filter"] else None,
                "missing_codes": e["missing_codes"],
                "mapping": e["mapping"].model_dump() if e["mapping"] else None,
                "design_filename": e.get("design_filename"),
            }
            for e in records
        ],
    }


_MAPPING_MODELS = {"conjoint": ConjointMappingConfig, "vignette": VignetteMappingConfig, "conjoint_design": ExternalDesignMappingConfig}


def _restore(session_id: str, config: SessionConfig, designs: dict[int, tuple[str, bytes]] | None = None) -> dict:
    """Recrea los experimentos de una configuración guardada. Lo que no se
    pueda recrear se explica, sin impedir que se recupere el resto."""
    restored, pending, failed = [], [], []
    if config.reshape and store.get_reshape(session_id) is None:
        try:
            before = SessionConfig(experiments=[], **config.reshape.get("before", {}))
            failed += _restore(session_id, before)["failed"]
            _reshape_long(session_id, config.reshape)
        except (KeyError, TypeError, ValueError) as e:
            return {"restored": [], "pending_design": [], "failed": [f"No se ha podido pasar a una fila por persona: {e}"]}
    existing = set(store.get_df(session_id).columns)
    for spec in config.added_columns:
        if spec.new_column in existing:
            continue
        if spec.key_column in existing:
            _add_column(session_id, spec)
        else:
            failed.append(f"Variable «{spec.new_column}»: falta la columna «{spec.key_column}».")
    for recode in config.recodes:
        if recode.new_column in existing:
            continue
        try:
            _recode(session_id, recode)
        except HTTPException as e:
            failed.append(f"Variable «{recode.new_column}»: {e.detail}")
    for index, spec in enumerate(config.experiments):
        name = str(spec.get("name") or f"Experimento {index + 1}")
        try:
            kind = spec["kind"]
            sample_filter = SampleFilter(**spec["sample_filter"]) if spec.get("sample_filter") else None
            experiment_id = store.create_experiment(session_id, name, kind, sample_filter)
            for column, values in (spec.get("missing_codes") or {}).items():
                store.set_missing_codes(session_id, experiment_id, [column], values)
            if designs and index in designs:
                filename, content = designs[index]
                design_df, _ = _read_or_400(filename, content)
                store.set_experiment_design_df(session_id, experiment_id, design_df, filename, content)
            elif kind == "conjoint_design":
                pending.append(name)
                continue
            if spec.get("mapping"):
                _apply(session_id, experiment_id, _MAPPING_MODELS[kind](**spec["mapping"]))
            restored.append(name)
        except HTTPException as e:
            failed.append(f"«{name}»: {e.detail}")
        except (KeyError, TypeError, ValueError):
            failed.append(f"«{name}»: su configuración no es válida.")
    return {"restored": restored, "pending_design": pending, "failed": failed}


@app.post("/api/session/{session_id}/config")
async def import_session_config(session_id: str, payload: SessionConfig):
    store.record(session_id, "Importar configuración")
    report = _restore(session_id, payload)
    return {**_session_payload(session_id), "report": report}


@app.get("/api/session/{session_id}/project")
async def download_project(session_id: str):
    config = {**_config(session_id), "added_columns": store.get_added_columns(session_id)}
    designs = {i: e["design_content"] for i, e in enumerate(store.list_experiment_records(session_id)) if e["design_content"]}
    content = projectmod.pack(config, store.get_content(session_id), designs)
    stem = Path(store.get_filename(session_id)).stem
    return Response(content, media_type="application/octet-stream", headers=_attachment(f"{stem}.cojoint"))


@app.post("/api/project/open")
async def open_project(file: UploadFile = File(...)):
    try:
        raw, data, design_files = projectmod.unpack(await file.read())
        config = SessionConfig(experiments=raw["experiments"], recodes=raw.get("recodes", []), added_columns=raw.get("added_columns", []),
                               reshape=raw.get("reshape"))
        filename = str(raw["source_filename"])
    except (KeyError, TypeError):
        raise HTTPException(400, "Este archivo no es un proyecto de Cojoint Analyzer.")
    except ValueError as e:
        raise HTTPException(400, str(e) if "Cojoint" in str(e) or "grande" in str(e) else "El proyecto está dañado.")
    session_id = _open_session(filename, data)
    names = {i: (str(config.experiments[i].get("design_filename") or "diseno.csv"), c) for i, c in design_files.items()}
    report = _restore(session_id, config, names)
    store.clear_history(session_id)
    return {**_session_payload(session_id), "report": report}


@app.post("/api/sample/{kind}")
async def open_sample(kind: str):
    """Abre los datos inventados de un tipo de experimento, ya configurados."""
    sample = SAMPLES.get(kind)
    if sample is None:
        raise HTTPException(404, "No hay datos de ejemplo de ese tipo.")
    session_id = _open_session(sample["file"], (SAMPLES_DIR / sample["file"]).read_bytes())
    design = sample.get("design")
    designs = {0: (design, (SAMPLES_DIR / design).read_bytes())} if design else None
    spec = {"name": sample["name"], "kind": kind, "mapping": sample["mapping"]}
    _restore(session_id, SessionConfig(experiments=[spec]), designs)
    store.clear_history(session_id)
    return _session_payload(session_id)


@app.post("/api/session/{session_id}/undo")
async def undo(session_id: str, entry_id: str | None = None):
    label = store.undo(session_id, entry_id)
    return {**_session_payload(session_id), "undone": label}


# ---------- Conjuntos (experimentos) ----------


@app.get("/api/experiments/{session_id}")
async def list_experiments(session_id: str):
    _get_df_or_404(session_id)
    return {"experiments": store.list_experiments(session_id)}


@app.post("/api/experiments/{session_id}")
async def create_experiment(session_id: str, payload: ExperimentCreate):
    _get_df_or_404(session_id)
    store.record(session_id, f"Crear «{payload.name}»")
    experiment_id = store.create_experiment(session_id, payload.name, payload.kind, payload.sample_filter)
    return store.get_experiment_summary(session_id, experiment_id)


@app.patch("/api/experiments/{session_id}/{experiment_id}")
async def update_experiment(session_id: str, experiment_id: str, payload: ExperimentUpdate):
    current = _get_experiment_or_404(session_id, experiment_id)
    if payload.clear_sample_filter or payload.sample_filter is not None:
        store.record(session_id, f"Cambiar la submuestra de «{current['name']}»")
    elif payload.name is not None:
        store.record(session_id, f"Renombrar «{current['name']}» a «{payload.name}»")
    if payload.name is not None:
        store.rename_experiment(session_id, experiment_id, payload.name)
    if payload.clear_sample_filter:
        store.set_experiment_filter(session_id, experiment_id, None)
    elif payload.sample_filter is not None:
        store.set_experiment_filter(session_id, experiment_id, payload.sample_filter)
    return store.get_experiment_summary(session_id, experiment_id)


@app.post("/api/experiments/{session_id}/{experiment_id}/duplicate")
async def duplicate_experiment(session_id: str, experiment_id: str, payload: ExperimentDuplicate):
    current = _get_experiment_or_404(session_id, experiment_id)
    store.record(session_id, f"Duplicar «{current['name']}»")
    new_id = store.duplicate_experiment(session_id, experiment_id, payload.name)
    return store.get_experiment_summary(session_id, new_id)


@app.delete("/api/experiments/{session_id}/{experiment_id}")
async def remove_experiment(session_id: str, experiment_id: str):
    current = _get_experiment_or_404(session_id, experiment_id)
    store.record(session_id, f"Eliminar «{current['name']}»")
    store.delete_experiment(session_id, experiment_id)
    return {"ok": True}


# ---------- Diseño aplicado: cálculo común a los tres tipos ----------


def _compute_long(session_id: str, experiment_id: str, config) -> pd.DataFrame:
    """Fichero de análisis a partir de los datos actuales y la configuración."""
    kind = store.get_experiment_kind(session_id, experiment_id)
    df = store.get_filtered_df(session_id, experiment_id)
    if kind == "vignette":
        if config.weight_column:
            read_weights(df, config.weight_column)  # si no vale, se dice ahora y no al estimar
        return df
    if kind == "conjoint":
        return reshapemod.wide_to_long(df, config)
    return designmod.build_long_df(df, _get_design_df_or_400(session_id, experiment_id), config)


def _issues(session_id: str, experiment_id: str, config) -> list[dict]:
    kind = store.get_experiment_kind(session_id, experiment_id)
    df = store.get_filtered_df(session_id, experiment_id)
    if kind == "vignette":
        return [{"text": t, "severity": "warning"} for t in vignettemod.validate_vignette_config(df, config)]
    if kind == "conjoint":
        return mappingmod.validate_config(df, config)
    return designmod.validate_external_design_config(df, _get_design_df_or_400(session_id, experiment_id), config)


def _summary(session_id: str, experiment_id: str, config, long_df: pd.DataFrame) -> dict:
    kind = store.get_experiment_kind(session_id, experiment_id)
    if kind == "vignette":
        cols = [c for c in [config.outcome_column, *[a.column for a in config.attributes]] if c and c in long_df.columns]
        n_valid = int(long_df[cols].dropna().shape[0]) if cols else 0
        coverage = {}
        for a in config.attributes:
            if a.column in long_df.columns:
                values = levelsmod.apply_levels(long_df[a.column], a)
                levels = levelsmod.category_levels(values)
                coverage[a.name] = {"n_missing": int(values.isna().sum()), "n_levels": len(levels), "levels": levels}
        return {"n_rows": int(len(long_df)), "n_valid_rows": n_valid, "attribute_coverage": coverage}
    summary = reshapemod.reshape_summary(long_df, config)
    summary["unmapped_choice_values"] = mappingmod.classify_unmapped_choice_values(
        store.get_filtered_df(session_id, experiment_id), config)
    return summary


def _check_usable(session_id: str, experiment_id: str, config, long_df: pd.DataFrame) -> None:
    """Detiene lo que daría un resultado equivocado en vez de solo avisar."""
    kind = store.get_experiment_kind(session_id, experiment_id)
    if kind == "conjoint_design":
        design_df = store.get_experiment_design_df(session_id, experiment_id)
        n = designmod.join_report(store.get_filtered_df(session_id, experiment_id), design_df, config)["n_conflicts"]
        if n:
            raise ValueError(designmod.conflict_message(design_df, config, n))
    for a in config.attributes:
        if a.continuous:
            values = levelsmod.apply_levels(long_df[a.column], a) if kind == "vignette" else long_df[a.name]
            if values.notna().sum() == 0:
                raise ValueError(f"«{a.label}» no se puede tratar como número: ninguno de sus valores lo es. Escribe el número en el nombre de cada nivel.")


def _apply(session_id: str, experiment_id: str, config) -> dict:
    names = config.attribute_names()
    repeated = sorted({n for n in names if names.count(n) > 1})
    if repeated:
        raise HTTPException(400, f"Hay dos atributos con el mismo nombre: {', '.join(repeated)}. Cambia uno de ellos.")
    try:
        long_df = _compute_long(session_id, experiment_id, config)
        _check_usable(session_id, experiment_id, config, long_df)
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(400, str(e))
    except KeyError as e:
        raise HTTPException(400, f"No existe la columna {e} en el archivo. Elige otra en el paso «Diseño».")
    except Exception as e:
        raise HTTPException(400, f"No se pudieron preparar los datos: {e}")
    store.set_experiment_mapping(session_id, experiment_id, config, long_df)
    return {
        "issues": _issues(session_id, experiment_id, config),
        "summary": _summary(session_id, experiment_id, config, long_df),
        "attributes": [{"name": a.name, "label": a.label} for a in config.attributes],
    }


def _apply_and_record(session_id: str, experiment_id: str, config, label: str) -> dict:
    """Aplica el cambio y lo apunta en el historial; si falla, no queda rastro."""
    store.record(session_id, label)
    try:
        return _apply(session_id, experiment_id, config)
    except HTTPException:
        store.discard_last_record(session_id)
        raise


def _confirm_label(session_id: str, experiment_id: str) -> str:
    return f"Confirmar el diseño de «{_get_experiment_or_404(session_id, experiment_id)['name']}»"


def _mapping_or_400(session_id: str, experiment_id: str):
    config = store.get_experiment_mapping(session_id, experiment_id)
    if config is None:
        raise HTTPException(400, "Confirma primero el diseño de este experimento.")
    return config


@app.get("/api/experiments/{session_id}/{experiment_id}/state")
async def experiment_state(session_id: str, experiment_id: str):
    """Todo lo que la interfaz necesita para mostrar un experimento tal como
    está en el servidor (al deshacer, duplicar, importar o abrir un proyecto)."""
    out = {"experiment": _get_experiment_or_404(session_id, experiment_id), "mapping": None, "summary": None, "issues": []}
    config = store.get_experiment_mapping(session_id, experiment_id)
    if config is not None:
        long_df = store.get_experiment_long_df(session_id, experiment_id)
        out["mapping"] = config.model_dump()
        out["summary"] = _summary(session_id, experiment_id, config, long_df)
        out["issues"] = _issues(session_id, experiment_id, config)
    design_df = store.get_experiment_design_df(session_id, experiment_id)
    if design_df is not None:
        out["design"] = {"filename": out["experiment"]["design_filename"], "n_rows": int(len(design_df)), "columns": list(design_df.columns)}
    return out


@app.post("/api/experiments/{session_id}/{experiment_id}/glimpse")
async def design_glimpse(session_id: str, experiment_id: str, payload: dict = Body(...)):
    """Cómo se ve el diseño detectado, antes de confirmarlo: una tarea real
    con sus perfiles y los niveles de cada atributo. No guarda nada."""
    _get_experiment_or_404(session_id, experiment_id)
    kind = store.get_experiment_kind(session_id, experiment_id)
    notices, weight = [], None
    try:
        config = _MAPPING_MODELS[kind](**payload)
        if config.weight_column:
            try:
                values = read_weights(store.get_filtered_df(session_id, experiment_id), config.weight_column)
                weight = {"mean": float(values.mean()), "min": float(values.min()), "max": float(values.max()), "n_missing": int((~(values > 0)).sum())}
            except ValueError as e:
                notices += reviewmod.from_issues([{"text": str(e), "severity": "warning"}], "weight")
                config = config.model_copy(update={"weight_column": None})
        long_df = _compute_long(session_id, experiment_id, config)
    except (ValueError, KeyError):
        return {"attributes": [], "examples": [], "choices": [], "n_people": 0, "notices": notices, "weight": weight}
    if kind == "conjoint_design":
        notices += reviewmod.from_issues(_issues(session_id, experiment_id, config), "join")

    if kind == "vignette":
        values = {a.name: levelsmod.apply_levels(long_df[a.column], a) for a in config.attributes if a.column in long_df.columns}
    else:
        values = {a.name: long_df[a.name] for a in config.attributes}
    attributes = []
    for a in config.attributes:
        if a.name not in values:
            continue
        counts = levelsmod.canonical_series(values[a.name]).value_counts()
        attributes.append({"name": a.name, "label": a.label, "n_missing": int(values[a.name].isna().sum()), "n": int(len(long_df)),
                           "levels": [{"value": v, "n": int(counts[v])} for v in levelsmod.category_levels(values[a.name])]})

    examples, choices = [], []
    if kind == "vignette":
        outcome = config.outcome_column if config.outcome_column in long_df.columns else None
        frame = pd.DataFrame(values)
        complete = frame.dropna().index[:20]
        for idx in complete:
            examples.append({"title": "", "profiles": [{"id": "", "chosen": False, "values": [levelsmod.canonical(frame.at[idx, a["name"]]) for a in attributes]}],
                             "outcome": None if outcome is None or pd.isna(long_df.at[idx, outcome]) else levelsmod.canonical(long_df.at[idx, outcome])})
    else:
        answered = long_df[long_df["chosen"].notna()]
        ok = answered.dropna(subset=list(values))
        source = ok if len(ok) else long_df
        for set_id in list(dict.fromkeys(source["choice_set"]))[:20]:
            rows = long_df[long_df["choice_set"] == set_id]
            examples.append({"title": str(rows["task"].iloc[0]), "outcome": None, "profiles": [
                {"id": r["profile"], "chosen": bool(r["chosen"] == 1) if pd.notna(r["chosen"]) else False,
                 "values": ["" if pd.isna(r[n]) else levelsmod.canonical(r[n]) for n in values]} for _, r in rows.iterrows()]})
        wins = long_df[long_df["chosen"] == 1]["profile"].value_counts()
        n_sets = int(long_df["choice_set"].nunique())
        choices = [{"label": f"Perfil {p}", "n": int(wins.get(p, 0))} for p in config.profiles]
        choices.append({"label": "Sin respuesta", "n": n_sets - int(wins.sum())})
    return {"attributes": attributes, "examples": examples, "choices": choices, "notices": notices, "weight": weight,
            "n_people": int(len(store.get_filtered_df(session_id, experiment_id)))}


@app.get("/api/experiments/{session_id}/{experiment_id}/review")
async def review(session_id: str, experiment_id: str):
    long_df = _get_long_df_or_400(session_id, experiment_id)
    config = _mapping_or_400(session_id, experiment_id)
    kind = store.get_experiment_kind(session_id, experiment_id)
    df = store.get_filtered_df(session_id, experiment_id)
    if kind == "vignette":
        values = {a.name: levelsmod.apply_levels(df[a.column], a) for a in config.attributes}
        outcome = None
        if config.outcome_column in df.columns:
            try:
                outcome, _ = vignettemod.outcome_numbers(df[config.outcome_column], config.outcome_column in config.ordinal_outcomes)
            except vignettemod.TextOutcome as e:
                text_outcome = {"text": f"La pregunta que elegiste responde con texto. {e}", "severity": "warning"}
        items = reviewmod.review_vignette(df, values, config, outcome)
        if outcome is None and config.outcome_column in df.columns:
            items = reviewmod.from_issues([text_outcome], "text-outcome") + items
    else:
        columns = None
        if kind == "conjoint":
            columns = {a.name: [c for by in a.columns.values() for c in by.values() if c in df.columns] for a in config.attributes}
        items = reviewmod.review_choice(df, long_df, config, columns)
        if kind == "conjoint_design":
            goto = {"type": "goto", "label": "Revisar el cruce", "target": "join", "attribute": None}
            # Los avisos de no respuesta en la elección ya salen arriba.
            join = _issues(session_id, experiment_id, config)
            # Quien no encuentra su versión se queda sin atributos: ya lo dice
            # el aviso del cruce, no hace falta repetirlo por cada atributo.
            report = designmod.join_report(df, store.get_experiment_design_df(session_id, experiment_id), config)
            lost = (report["n_unmatched"] + report["n_missing_key"]) * len(config.tasks) * len(config.profiles)
            items = [i for i in items if not (i["id"].startswith("missing-") and i["n"] <= lost)]
            items = reviewmod.from_issues(join, "join", goto) + items
    if config.weight_column:
        label = store.get_labels(session_id).get(config.weight_column, config.weight_column)
        items = [reviewmod.review_weight(read_weights(df, config.weight_column), config.weight_column, label), *items]
    codes = store.get_experiment_summary(session_id, experiment_id)["missing_codes"]
    return {"items": items, "missing_codes": [{"columns": [c], "values": v} for c, v in codes.items()]}


@app.post("/api/experiments/{session_id}/{experiment_id}/missing")
async def set_missing(session_id: str, experiment_id: str, payload: MissingCodes):
    """Cuenta unos valores como «sin respuesta» en este experimento. Los datos
    originales no se tocan y se puede deshacer."""
    config = _mapping_or_400(session_id, experiment_id)
    store.record(session_id, f"Marcar sin respuesta: {', '.join(payload.values)}" if payload.values else "Recuperar valores sin respuesta")
    store.set_missing_codes(session_id, experiment_id, payload.columns, payload.values)
    try:
        return _apply(session_id, experiment_id, config)
    except HTTPException:
        store.undo(session_id)
        raise


@app.get("/api/experiments/{session_id}/{experiment_id}/levels")
async def get_levels(session_id: str, experiment_id: str):
    config = _mapping_or_400(session_id, experiment_id)
    plain = config.model_copy(update={"attributes": [a.model_copy(update={"level_order": [], "level_labels": {}, "continuous": False}) for a in config.attributes]})
    long_df = _compute_long(session_id, experiment_id, plain)
    vignette = store.get_experiment_kind(session_id, experiment_id) == "vignette"
    return {"attributes": [
        {"name": a.name, "label": a.label, "continuous": a.continuous, "unit": a.unit, "levels": levelsmod.level_table(long_df[a.column if vignette else a.name], a)}
        for a in config.attributes]}


@app.post("/api/experiments/{session_id}/{experiment_id}/levels")
async def set_levels(session_id: str, experiment_id: str, payload: LevelsUpdate):
    config = _mapping_or_400(session_id, experiment_id)
    if payload.name not in config.attribute_names():
        raise HTTPException(404, f"No existe el atributo «{payload.name}».")
    update = {"label": payload.label.strip() or payload.name, "level_order": payload.level_order, "level_labels": payload.level_labels,
              "continuous": payload.continuous, "unit": payload.unit}
    new = config.model_copy(update={"attributes": [
        a.model_copy(update=update) if a.name == payload.name else a for a in config.attributes]})
    return _apply_and_record(session_id, experiment_id, new, f"Editar los niveles de «{update['label']}»")


@app.post("/api/experiments/{session_id}/{experiment_id}/codebook/read")
async def read_codebook(session_id: str, experiment_id: str, file: UploadFile = File(...)):
    """Lee un libro de códigos y propone a qué atributo va cada bloque. No guarda nada."""
    attributes = (await get_levels(session_id, experiment_id))["attributes"]
    content = await file.read()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "El archivo supera el límite de 50 MB.")
    try:
        blocks = codebookmod.parse(file.filename, content)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(400, "No se pudo leer el libro de códigos. Comprueba que se abre bien en Excel.")
    known = [{"name": a["name"], "label": a["label"], "values": [v["value"] for v in a["levels"]]} for a in attributes]
    return {"blocks": codebookmod.match(blocks, known), "attributes": known}


@app.post("/api/experiments/{session_id}/{experiment_id}/codebook/apply")
async def apply_codebook(session_id: str, experiment_id: str, payload: CodebookApply):
    """Pone las etiquetas de varios atributos de una vez. Los niveles que el
    libro no menciona conservan el nombre que tuvieran."""
    config = _mapping_or_400(session_id, experiment_id)
    unknown = [n for n in payload.labels if n not in config.attribute_names()]
    if unknown:
        raise HTTPException(404, f"No existe el atributo «{unknown[0]}».")
    new = config.model_copy(update={"attributes": [
        a.model_copy(update={"level_labels": {**a.level_labels, **payload.labels[a.name]},
                             "label": payload.names.get(a.name, "").strip() or a.label}) if a.name in payload.labels else a
        for a in config.attributes]})
    return _apply_and_record(session_id, experiment_id, new, "Etiquetar con un libro de códigos")


@app.post("/api/vignette/{session_id}/{experiment_id}/ordinal")
async def set_ordinal_outcome(session_id: str, experiment_id: str, payload: OrdinalOutcome):
    """El usuario confirma (o retira) que las respuestas de una pregunta tienen orden."""
    _require_kind(session_id, experiment_id, "vignette")
    config = _mapping_or_400(session_id, experiment_id)
    columns = [c for c in config.ordinal_outcomes if c != payload.column] + ([payload.column] if payload.ordinal else [])
    label = store.get_labels(session_id).get(payload.column, payload.column)
    return _apply_and_record(session_id, experiment_id, config.model_copy(update={"ordinal_outcomes": columns}),
                             f"{'Puntuar por orden' if payload.ordinal else 'Dejar de puntuar'} «{label}»")


# ---------- Mapeo y reestructuración (conjuntos de tipo "elección") ----------


@app.get("/api/mapping/{session_id}/{experiment_id}/suggest")
async def suggest_mapping(session_id: str, experiment_id: str):
    _get_experiment_or_404(session_id, experiment_id)
    _require_kind(session_id, experiment_id, "conjoint")
    df = store.get_filtered_df(session_id, experiment_id)
    return mappingmod.suggest_mapping(list(df.columns), df)


@app.post("/api/mapping/{session_id}/{experiment_id}/apply")
async def apply_mapping(session_id: str, experiment_id: str, payload: ConjointMappingConfig):
    _get_experiment_or_404(session_id, experiment_id)
    _require_kind(session_id, experiment_id, "conjoint")
    return _apply_and_record(session_id, experiment_id, payload, _confirm_label(session_id, experiment_id))


@app.get("/api/reshape/{session_id}/{experiment_id}/preview")
async def reshape_preview(session_id: str, experiment_id: str, limit: int = 50):
    long_df = _get_long_df_or_400(session_id, experiment_id)
    preview = long_df.head(limit).copy()
    preview = preview.astype(object).where(preview.notna(), None)
    return {"rows": preview.to_dict(orient="records"), "n_total": int(len(long_df))}


def _attachment(filename: str) -> dict:
    """Cabecera de descarga que admite tildes y otros signos en el nombre."""
    plain = filename.encode("ascii", "ignore").decode().replace('"', "").replace("\\", "") or "archivo"
    plain = "".join(ch for ch in plain if ch.isprintable())
    extra = "" if plain == filename else f"; filename*=UTF-8''{quote(filename, safe='')}"
    return {"Content-Disposition": f'attachment; filename="{plain}"{extra}'}


def _continuous(config) -> dict[str, float]:
    return {a.name: a.unit for a in config.attributes if a.continuous}


def _finish_result(result: dict, config, column_labels: dict[str, str]) -> dict:
    """Añade las etiquetas visibles, las filas del gráfico y la explicación."""
    result.pop("cov", None)  # solo sirve para comparar grupos
    labels = {a.name: a.label for a in config.attributes}
    if result.get("weight"):
        result["weight"]["label"] = column_labels.get(config.weight_column, config.weight_column)
    for c in result["coefficients"]:
        c["attribute_label"] = labels.get(c["attribute"], c["attribute"])
        if result["scale"] == "logodds":
            c["odds_ratio"] = float(np.exp(c["estimate"]))
    result["plot_rows"] = amcemod.to_plot_rows(result)
    for row in result["plot_rows"]:
        row["attribute_label"] = labels.get(row["attribute"], row["attribute"])
        if result["scale"] == "logodds" and not row["is_baseline"]:
            row["odds_ratio"] = float(np.exp(row["estimate"]))
    result["explanation"] = explainmod.explain_effects(result)
    return result


def _download_response(df, fmt: str, filename_stem: str) -> Response:
    try:
        content, content_type = exportmod.export_dataframe(df, fmt)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return Response(
        content=content,
        media_type=content_type,
        headers=_attachment(f"{filename_stem}.{fmt}"),
    )


@app.get("/api/reshape/{session_id}/{experiment_id}/download")
async def download_reshaped(session_id: str, experiment_id: str, format: str = "csv"):
    long_df = _get_long_df_or_400(session_id, experiment_id)
    return _download_response(long_df, format, "conjoint_reestructurado")


@app.post("/api/export/table")
async def export_table(payload: TableExportRequest):
    """Exportación genérica de cualquier tabla ya construida en el cliente
    (no depende de sesión ni de conjunto): coeficientes del AMCE, resultados
    de una estimación por batería, etc."""
    df = pd.DataFrame(payload.rows)
    return _download_response(df, payload.format, payload.filename)


# ---------- Estimación del AMCE (conjuntos de tipo "elección") ----------


@app.post("/api/amce/{session_id}/{experiment_id}")
async def estimate_amce(session_id: str, experiment_id: str, payload: AmceRequest):
    _require_kind(session_id, experiment_id, ("conjoint", "conjoint_design"))
    long_df = _get_long_df_or_400(session_id, experiment_id)
    mapping_config = store.get_experiment_mapping(session_id, experiment_id)

    attributes = payload.attributes or mapping_config.attribute_names()
    unknown = [a for a in attributes if a not in mapping_config.attribute_names()]
    if unknown:
        raise HTTPException(400, f"Atributo no mapeado: {', '.join(unknown)}.")

    try:
        result = amcemod.run_amce(long_df, payload.method, attributes, payload.baselines, _continuous(mapping_config))
    except ValueError as e:
        raise HTTPException(400, str(e))

    return _finish_result(result, mapping_config, store.get_labels(session_id))


@app.get("/api/amce/{session_id}/{experiment_id}/crosstab")
async def choice_crosstab(session_id: str, experiment_id: str):
    """Tabla descriptiva de % elegido por cada nivel de cada atributo ya
    mapeado — sin ajustar ningún modelo, a diferencia del AMCE: útil como
    primera vista rápida antes (o en vez) de la estimación, y porque el
    fichero largo de un conjunto de elección ya tiene exactamente la forma
    (una fila por perfil, con `chosen` 0/1) que necesita `build_crosstab`."""
    _require_kind(session_id, experiment_id, ("conjoint", "conjoint_design"))
    long_df = _get_long_df_or_400(session_id, experiment_id)
    mapping_config = store.get_experiment_mapping(session_id, experiment_id)

    # Traducimos 0/1 a texto antes de cruzar: así la tabla se lee como
    # "Elegido"/"No elegido" en vez de códigos, y de paso evita que
    # build_crosstab intente tratar "chosen" como una escala numérica (no
    # tiene sentido una "media" de una indicadora de elección).
    long_df = long_df.copy()
    long_df["chosen_label"] = long_df["chosen"].map({1: "Elegido", 0: "No elegido"})

    for attr in mapping_config.attributes:
        long_df[attr.name] = levelsmod.grouped(long_df[attr.name])
    weight = "weight" if mapping_config.weight_column else None
    tables = [
        crosstabmod.build_crosstab(long_df, "chosen_label", "Elegido", attr.name, attr.label or attr.name, weight)
        for attr in mapping_config.attributes
    ]
    n_profiles = len(mapping_config.profiles)
    return {"tables": tables, "n_profiles": n_profiles, "explanation": explainmod.explain_choice_tables(tables, n_profiles)}


# ---------- Mapeo y estimación (conjuntos de tipo "viñeta") ----------


@app.get("/api/vignette/{session_id}/{experiment_id}/suggest")
async def suggest_vignette(session_id: str, experiment_id: str):
    _get_experiment_or_404(session_id, experiment_id)
    _require_kind(session_id, experiment_id, "vignette")
    labels = store.get_labels(session_id)
    df = store.get_filtered_df(session_id, experiment_id)
    return {
        "candidate_outcome_columns": vignettemod.suggest_outcome_columns(df, labels),
        "candidate_attribute_columns": vignettemod.suggest_attribute_columns(df, labels),
    }


@app.post("/api/vignette/{session_id}/{experiment_id}/apply")
async def apply_vignette(session_id: str, experiment_id: str, payload: VignetteMappingConfig):
    _get_experiment_or_404(session_id, experiment_id)
    _require_kind(session_id, experiment_id, "vignette")
    return _apply_and_record(session_id, experiment_id, payload, _confirm_label(session_id, experiment_id))


@app.get("/api/vignette/{session_id}/{experiment_id}/preview")
async def vignette_preview(session_id: str, experiment_id: str, limit: int = 50):
    _require_kind(session_id, experiment_id, "vignette")
    df = _get_long_df_or_400(session_id, experiment_id)
    mapping_config = store.get_experiment_mapping(session_id, experiment_id)
    cols = [mapping_config.outcome_column, *[a.column for a in mapping_config.attributes], mapping_config.weight_column]
    cols = [c for c in cols if c and c in df.columns]
    preview = df[cols].head(limit).copy()
    preview = preview.astype(object).where(preview.notna(), None)
    return {"rows": preview.to_dict(orient="records"), "n_total": int(len(df))}


@app.get("/api/vignette/{session_id}/{experiment_id}/download")
async def download_vignette(session_id: str, experiment_id: str, format: str = "csv"):
    _require_kind(session_id, experiment_id, "vignette")
    df = _get_long_df_or_400(session_id, experiment_id)
    mapping_config = store.get_experiment_mapping(session_id, experiment_id)
    cols = [mapping_config.outcome_column, *[a.column for a in mapping_config.attributes], mapping_config.weight_column]
    cols = [c for c in cols if c and c in df.columns]
    return _download_response(df[cols], format, "vineta_datos")


@app.post("/api/vignette/{session_id}/{experiment_id}/estimate")
async def estimate_vignette(session_id: str, experiment_id: str, payload: VignetteEstimateRequest):
    _require_kind(session_id, experiment_id, "vignette")
    df = _get_long_df_or_400(session_id, experiment_id)
    mapping_config = store.get_experiment_mapping(session_id, experiment_id)

    attributes = payload.attributes or mapping_config.attribute_names()
    unknown = [a for a in attributes if a not in mapping_config.attribute_names()]
    if unknown:
        raise HTTPException(400, f"Atributo no mapeado: {', '.join(unknown)}.")

    restricted_config = mapping_config.model_copy(
        update={"attributes": [a for a in mapping_config.attributes if a.name in attributes]}
    )

    try:
        result = vignettemod.run_vignette_ols(df, restricted_config, payload.baselines)
    except ValueError as e:
        raise HTTPException(400, str(e))

    return _finish_result(result, restricted_config, store.get_labels(session_id))


@app.post("/api/vignette/{session_id}/{experiment_id}/crosstab")
async def vignette_crosstab(session_id: str, experiment_id: str, payload: CrosstabRequest):
    """Tabla cruzada de cada variable de `outcome_columns` por cada atributo
    ya mapeado en este conjunto — no hace falta elegir una única variable de
    resultado ni volver a mapear nada. Relee el fichero filtrado en el
    momento (no la copia guardada al aplicar el mapeo) para que una
    recodificación añadida después también esté disponible."""
    _require_kind(session_id, experiment_id, "vignette")
    _get_long_df_or_400(session_id, experiment_id)  # exige que ya se haya aplicado el mapeo
    mapping_config = store.get_experiment_mapping(session_id, experiment_id)
    df = store.get_filtered_df(session_id, experiment_id)
    labels = store.get_labels(session_id)

    unknown = [c for c in payload.outcome_columns if c not in df.columns]
    if unknown:
        raise HTTPException(400, f"Columna no encontrada: {', '.join(unknown)}.")

    group_names = {a.name: f"__grupo_{i}" for i, a in enumerate(mapping_config.attributes)}
    grouped = df.assign(**{group_names[a.name]: levelsmod.grouped(levelsmod.apply_levels(df[a.column], a)) for a in mapping_config.attributes})
    weight = None
    if mapping_config.weight_column:
        weight = "__peso"
        grouped[weight] = read_weights(df, mapping_config.weight_column)

    tables = []
    for outcome_col in payload.outcome_columns:
        outcome_label = labels.get(outcome_col, outcome_col)
        for attr in mapping_config.attributes:
            tables.append(
                crosstabmod.build_crosstab(grouped, outcome_col, outcome_label, group_names[attr.name], attr.label or attr.name, weight)
            )
            tables[-1]["group_column"] = attr.column
    return {"tables": tables, "explanation": explainmod.explain_vignette_tables(tables)}


@app.post("/api/vignette/{session_id}/{experiment_id}/battery")
async def vignette_battery(session_id: str, experiment_id: str, payload: BatteryEstimateRequest):
    """Regresión de cada variable de `outcome_columns` sobre los atributos ya
    mapeados, una pasada por variable: para experimentos donde el interés no
    es una única variable dependiente sino una batería de preguntas (a
    menudo escalas Likert) sobre el mismo estímulo. Relee el fichero
    filtrado en el momento para que una recodificación añadida después
    también esté disponible."""
    _require_kind(session_id, experiment_id, "vignette")
    df = _get_long_df_or_400(session_id, experiment_id)  # exige que ya se haya aplicado el mapeo
    mapping_config = store.get_experiment_mapping(session_id, experiment_id)
    df = store.get_filtered_df(session_id, experiment_id)
    labels = store.get_labels(session_id)

    unknown_cols = [c for c in payload.outcome_columns if c not in df.columns]
    if unknown_cols:
        raise HTTPException(400, f"Columna no encontrada: {', '.join(unknown_cols)}.")

    attributes = payload.attributes or mapping_config.attribute_names()
    unknown_attrs = [a for a in attributes if a not in mapping_config.attribute_names()]
    if unknown_attrs:
        raise HTTPException(400, f"Atributo no mapeado: {', '.join(unknown_attrs)}.")

    outcome_labels = {c: labels.get(c, c) for c in payload.outcome_columns}
    result = vignettemod.run_vignette_battery(
        df, mapping_config, payload.outcome_columns, outcome_labels, attributes, payload.baselines
    )
    for r in result["results"]:
        _finish_result(r, mapping_config, labels)
    return result


@app.post("/api/vignette/{session_id}/{experiment_id}/multi-response")
async def vignette_multi_response(session_id: str, experiment_id: str, payload: MultiResponseRequest):
    """Resumen de un conjunto de respuesta múltiple (p. ej. "¿cuáles crees
    que son los usos...?" con una columna binaria por motivo), desglosado
    opcionalmente por un atributo ya mapeado en este conjunto."""
    _require_kind(session_id, experiment_id, "vignette")
    _get_long_df_or_400(session_id, experiment_id)
    mapping_config = store.get_experiment_mapping(session_id, experiment_id)
    df = store.get_filtered_df(session_id, experiment_id)

    unknown = [it.column for it in payload.items if it.column not in df.columns]
    if unknown:
        raise HTTPException(400, f"Columna no encontrada: {', '.join(unknown)}.")

    group_column = None
    group_label = None
    if payload.group_attribute:
        attr = next((a for a in mapping_config.attributes if a.name == payload.group_attribute), None)
        if attr is None:
            raise HTTPException(400, f'Atributo no mapeado: "{payload.group_attribute}".')
        group_column, group_label = "__grupo", attr.label or attr.name
        df = df.assign(__grupo=levelsmod.grouped(levelsmod.apply_levels(df[attr.column], attr)))

    weight = None
    if mapping_config.weight_column:
        weight = "__peso"
        df = df.assign(__peso=read_weights(df, mapping_config.weight_column))
    items = [{"column": it.column, "label": it.label, "selected_value": it.selected_value} for it in payload.items]
    result = crosstabmod.build_multi_response_summary(df, items, group_column, group_label, weight)
    if group_column:
        result["group_column"] = attr.column
    return result


# ---------- Comparar el efecto entre grupos de personas (los tres tipos) ----------


@app.post("/api/groups/{session_id}/{experiment_id}")
def compare_groups(session_id: str, experiment_id: str, payload: GroupsRequest):
    """El mismo modelo en cada grupo de `column`, y si sus efectos difieren."""
    long_df = _get_long_df_or_400(session_id, experiment_id)
    config = store.get_experiment_mapping(session_id, experiment_id)
    vignette = store.get_experiment_kind(session_id, experiment_id) == "vignette"
    people = store.get_filtered_df(session_id, experiment_id)
    labels = store.get_labels(session_id)
    if payload.column not in people.columns:
        raise HTTPException(400, f"No existe la variable «{payload.column}».")
    if vignette and payload.column in [config.outcome_column, *[a.column for a in config.attributes]]:
        raise HTTPException(400, "Elige una característica de la persona, no una parte del experimento.")
    if vignette and not config.outcome_column:
        raise HTTPException(400, "Elige antes una sola pregunta en «Diseño».")
    label = labels.get(payload.column, payload.column)
    attributes = [a for a in config.attributes if not payload.attributes or a.name in payload.attributes]
    names = [a.name for a in attributes]
    try:
        group, levels = groupsmod.split_people(people[payload.column], label)
        if vignette:
            row_group = group
            source = {a.name: levelsmod.apply_levels(long_df[a.column], a) for a in attributes}
        else:
            _, row_key = reshapemod.respondent_keys(people, config.respondent_id)
            by_row = dict(zip(row_key, group))
            row_group = pd.Series([by_row.get(s[: len(s) - len(str(t)) - 2]) for s, t in zip(long_df["choice_set"], long_df["task"])], index=long_df.index)
            source = {a.name: long_df[a.name] for a in attributes}
        # La referencia es la misma en todos los grupos, aunque a alguno le falten niveles.
        baselines = {}
        for a in attributes:
            if not a.continuous:
                all_levels = levelsmod.category_levels(source[a.name])
                wanted = payload.baselines.get(a.name)
                baselines[a.name] = wanted if wanted in all_levels else all_levels[0]
    except (ValueError, IndexError) as e:
        raise HTTPException(400, str(e) or "No hay datos suficientes para comparar.")

    results, skipped = [], []
    for level in levels:
        here = long_df[(row_group == level).to_numpy()]
        n = len(here) if vignette else here["respondent_id"].nunique()
        if n < groupsmod.MIN_PEOPLE:
            skipped.append({"group": level, "reason": f"Solo tiene {n} personas. Hacen falta al menos {groupsmod.MIN_PEOPLE}."})
            continue
        missing = [a.label for a in attributes if not a.continuous and baselines[a.name] not in levelsmod.category_levels(source[a.name][here.index])]
        if missing:
            skipped.append({"group": level, "reason": f"Nadie vio el nivel de referencia de «{missing[0]}». Elige otra referencia en «Opciones»."})
            continue
        try:
            if vignette:
                r = vignettemod.run_vignette_ols(here, config.model_copy(update={"attributes": attributes}), baselines)
            else:
                r = amcemod.run_amce(here, payload.method, names, baselines, _continuous(config))
        except ValueError as e:
            skipped.append({"group": level, "reason": str(e)})
            continue
        r["group"] = level
        results.append(r)
    test = groupsmod.same_effects(results) if len(results) > 1 else []
    shown = {a.name: a.label for a in attributes}
    out = [_finish_result(r, config, labels) for r in results]
    return {"results": out, "skipped": skipped, "label": label, "test": [{**t, "label": shown[t["attribute"]]} for t in test],
            "n_without_group": int(group.isna().sum())}


# ---------- Mapeo (conjuntos de tipo "elección con diseño externo") ----------


def _get_design_df_or_400(session_id: str, experiment_id: str):
    _get_experiment_or_404(session_id, experiment_id)
    design_df = store.get_experiment_design_df(session_id, experiment_id)
    if design_df is None:
        raise HTTPException(400, "Todavía no se ha subido el fichero de diseño para este conjunto.")
    return design_df


@app.post("/api/design/{session_id}/{experiment_id}/upload")
async def upload_design_file(session_id: str, experiment_id: str, file: UploadFile = File(...)):
    _get_experiment_or_404(session_id, experiment_id)
    _require_kind(session_id, experiment_id, "conjoint_design")
    content = await file.read()
    design_df, _ = _read_or_400(file.filename, content)
    store.record(session_id, f"Subir el diseño «{file.filename}»")
    store.set_experiment_design_df(session_id, experiment_id, design_df, file.filename, content)
    task_profile = designmod.suggest_task_profile_columns(design_df)
    return {
        "filename": file.filename,
        "n_rows": int(design_df.shape[0]),
        "design_columns": list(design_df.columns),
        **task_profile,
    }


@app.get("/api/design/{session_id}/{experiment_id}/design-values")
async def design_column_values(session_id: str, experiment_id: str, column: str, limit: int = 2000):
    """Valores distintos de una columna del fichero de diseño, y una
    sugerencia de a qué valor de esos corresponde cada valor observado en
    una columna del fichero de respuestas — para cuando el usuario marca a
    mano una columna del diseño como clave de cruce (las auto-detectadas ya
    vienen con esto resuelto en `/suggest`)."""
    _require_kind(session_id, experiment_id, "conjoint_design")
    design_df = _get_design_df_or_400(session_id, experiment_id)
    if column not in design_df.columns:
        raise HTTPException(404, f'La columna "{column}" no existe en el fichero de diseño.')
    design_values = designmod.distinct_values(design_df, column)[:limit]

    respondent_column = None
    value_map: dict[str, str] = {}
    default_design_value = None
    suggested_respondent_column = designmod.find_respondent_column(
        design_df, column, store.get_filtered_df(session_id, experiment_id), by_value=True)
    if suggested_respondent_column:
        respondent_column = suggested_respondent_column
        value_map, default_design_value = designmod.suggest_value_map(
            store.get_filtered_df(session_id, experiment_id), respondent_column, design_values
        )

    return {
        "design_values": design_values,
        "suggested_respondent_column": respondent_column,
        "value_map": value_map,
        "default_design_value": default_design_value,
    }


@app.get("/api/design/{session_id}/{experiment_id}/value-map-suggestion")
async def design_value_map_suggestion(session_id: str, experiment_id: str, respondent_column: str, design_column: str):
    """Recalcula la sugerencia de correspondencia de valores cuando el
    usuario elige a mano una columna de respuestas distinta a la sugerida
    inicialmente para una clave de cruce."""
    _require_kind(session_id, experiment_id, "conjoint_design")
    respondent_df = store.get_filtered_df(session_id, experiment_id)
    design_df = _get_design_df_or_400(session_id, experiment_id)
    if respondent_column not in respondent_df.columns:
        raise HTTPException(404, f'La columna "{respondent_column}" no existe en el fichero de respuestas.')
    if design_column not in design_df.columns:
        raise HTTPException(404, f'La columna "{design_column}" no existe en el fichero de diseño.')
    design_values = designmod.distinct_values(design_df, design_column)
    value_map, default_design_value = designmod.suggest_value_map(respondent_df, respondent_column, design_values)
    return {"design_values": design_values, "value_map": value_map, "default_design_value": default_design_value}


@app.get("/api/design/{session_id}/{experiment_id}/suggest")
async def suggest_design_mapping(session_id: str, experiment_id: str, task_column: str, profile_column: str):
    _require_kind(session_id, experiment_id, "conjoint_design")
    respondent_df = store.get_filtered_df(session_id, experiment_id)
    design_df = _get_design_df_or_400(session_id, experiment_id)

    if task_column not in design_df.columns or profile_column not in design_df.columns:
        raise HTTPException(400, "La columna de tarea o de perfil no existe en el fichero de diseño.")

    tasks = sorted(design_df[task_column].astype(str).unique(), key=lambda x: (len(x), x))
    profiles = sorted(design_df[profile_column].astype(str).unique())

    remaining = designmod.suggest_remaining_columns(design_df, task_column, profile_column)
    join_candidates = designmod.suggest_join_key_columns(design_df, respondent_df, remaining, task_column, profile_column)

    choice_columns = designmod.suggest_choice_columns(respondent_df, tasks, profiles)
    choice_value_map, unmatched_choice_values = mappingmod.infer_choice_value_map(respondent_df, choice_columns, profiles)

    join_key_suggestions = []
    for design_col in join_candidates:
        resp_col = designmod.find_respondent_column(design_df, design_col, respondent_df, by_value=True)
        design_values = designmod.distinct_values(design_df, design_col)
        value_map, default_value = ({}, None)
        if resp_col:
            value_map, default_value = designmod.suggest_value_map(respondent_df, resp_col, design_values)
        join_key_suggestions.append({
            "design_column": design_col,
            "respondent_column": resp_col,
            "design_values": design_values,
            "value_map": value_map,
            "default_design_value": default_value,
        })

    return {
        "tasks": tasks,
        "profiles": profiles,
        "remaining_columns": remaining,
        "join_key_candidates": join_key_suggestions,
        "choice_columns": choice_columns,
        "choice_value_map": choice_value_map,
        "unmatched_choice_values": unmatched_choice_values,
    }


@app.post("/api/design/{session_id}/{experiment_id}/apply")
async def apply_design_mapping(session_id: str, experiment_id: str, payload: ExternalDesignMappingConfig):
    _get_experiment_or_404(session_id, experiment_id)
    _require_kind(session_id, experiment_id, "conjoint_design")
    return _apply_and_record(session_id, experiment_id, payload, _confirm_label(session_id, experiment_id))


class _NoCacheStaticFiles(StaticFiles):
    """Sin esto, el navegador puede servir una versión en caché de app.js
    tras un cambio (ya ha pasado más de una vez: la ayuda "no funcionaba"
    y luego el mapeo de viñeta "seguía dando error" en pruebas de uso, y en ambos casos era una pestaña con el JS viejo en caché, no
    un bug real). Esta es una herramienta local de un solo usuario, así que
    no hay coste real en desactivar la caché por completo.
    """

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        return response


app.mount("/static", _NoCacheStaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store, no-cache, must-revalidate"})
