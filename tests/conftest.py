"""Genera un fichero ancho sintético con la forma habitual de un conjoint
(tareas cj1..cjN, perfiles A/B, atributos material/color, columna de elección)
para probar el motor de reestructuración y la estimación del AMCE sin
depender de datos reales.
"""
import numpy as np
import pandas as pd
import pytest

from app.schema import AttributeMapping, ConjointMappingConfig

MATERIALES = ["madera", "algodon", "vidrio"]
COLORES = ["azul", "rojo"]


def make_wide_df(n_respondents: int = 120, n_tasks: int = 4, seed: int = 42, material_effect: float = 0.0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for rid in range(n_respondents):
        row = {"id_encuesta": f"R{rid:03d}"}
        for t in range(1, n_tasks + 1):
            material_a, material_b = rng.choice(MATERIALES, size=2, replace=True)
            color_a, color_b = rng.choice(COLORES, size=2, replace=True)
            row[f"cj{t}_A_material"] = material_a
            row[f"cj{t}_B_material"] = material_b
            row[f"cj{t}_A_color"] = color_a
            row[f"cj{t}_B_color"] = color_b

            # Utilidad simulada: 'madera' añade material_effect a la probabilidad de ser elegido.
            util_a = material_effect * (material_a == "madera") + rng.normal(0, 1)
            util_b = material_effect * (material_b == "madera") + rng.normal(0, 1)
            row[f"cj{t}_eleccion"] = "A" if util_a > util_b else "B"
        rows.append(row)
    return pd.DataFrame(rows)


def make_mapping_config(n_tasks: int = 4) -> ConjointMappingConfig:
    tasks = [f"cj{t}" for t in range(1, n_tasks + 1)]
    return ConjointMappingConfig(
        respondent_id="id_encuesta",
        tasks=tasks,
        profiles=["A", "B"],
        attributes=[
            AttributeMapping(
                name="material",
                label="Material",
                columns={t: {"A": f"{t}_A_material", "B": f"{t}_B_material"} for t in tasks},
            ),
            AttributeMapping(
                name="color",
                label="Color",
                columns={t: {"A": f"{t}_A_color", "B": f"{t}_B_color"} for t in tasks},
            ),
        ],
        choice_columns={t: f"{t}_eleccion" for t in tasks},
        choice_value_map={"A": "A", "B": "B"},
    )


@pytest.fixture
def wide_df():
    return make_wide_df()


@pytest.fixture
def mapping_config():
    return make_mapping_config()
