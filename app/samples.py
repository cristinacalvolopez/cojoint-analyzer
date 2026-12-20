"""Datos de ejemplo inventados, uno por tipo de experimento, con su diseño ya
configurado. Los archivos los crea `sample_data/generate_samples.py`."""


def _attr(name: str, label: str, **source) -> dict:
    return {"name": name, "label": label, **source}


_CAFE_TASKS = [f"t{t}" for t in range(1, 7)]
_TREN_TASKS = [str(t) for t in range(1, 7)]

SAMPLES: dict[str, dict] = {
    "conjoint": {
        "file": "eleccion_cafe.csv",
        "name": "Elegir un café",
        "mapping": {
            "respondent_id": "id",
            "tasks": _CAFE_TASKS,
            "profiles": ["A", "B"],
            "attributes": [
                _attr(n, n.capitalize(), columns={t: {p: f"{t}_{p}_{n}" for p in "AB"} for t in _CAFE_TASKS})
                for n in ("marca", "origen", "envase", "precio")
            ],
            "choice_columns": {t: f"{t}_eleccion" for t in _CAFE_TASKS},
            "choice_value_map": {"A": "A", "B": "B"},
        },
    },
    "vignette": {
        "file": "vineta_anuncio.csv",
        "name": "Anuncio de zapatillas",
        "mapping": {
            "respondent_id": "id",
            "outcome_column": "interes",
            "outcome_label": "Interés (0 a 10)",
            "attributes": [_attr("mensaje", "Mensaje", column="mensaje"), _attr("imagen", "Imagen", column="imagen"),
                           _attr("envio", "Envío", column="envio")],
        },
    },
    "conjoint_design": {
        "file": "eleccion_tren_respuestas.csv",
        "design": "eleccion_tren_diseno.csv",
        "name": "Elegir un viaje en tren",
        "mapping": {
            "respondent_id": "id",
            "tasks": _TREN_TASKS,
            "profiles": ["1", "2"],
            "design_task_column": "Tarea",
            "design_profile_column": "Perfil",
            "choice_columns": {t: f"viaje_{t}" for t in _TREN_TASKS},
            "choice_value_map": {"Opción 1": "1", "Opción 2": "2"},
            "join_keys": [{"design_column": "Versión", "respondent_column": "version",
                           "value_map": {f"Versión {v}": str(v) for v in range(1, 16)}}],
            "attributes": [_attr(c, c, design_column=c) for c in ("Duración", "Precio", "Asiento", "Wifi")],
        },
    },
}
