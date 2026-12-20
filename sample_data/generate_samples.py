"""Genera los datos de ejemplo, uno por tipo de experimento. Todo es inventado:
las personas no existen y los efectos se han fijado a mano, para que haya algo
que encontrar.

Uso, desde la raíz del repositorio:
    python sample_data/generate_samples.py
"""
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent

CAFE = {
    "marca": {"Montelar": 0.0, "Brisa": 0.15, "Cumbre": 0.45},
    "origen": {"Mezcla": 0.0, "Colombia": 0.35, "Etiopía": 0.30},
    "envase": {"Bolsa": 0.0, "Lata": 0.05, "Cápsulas": -0.40},
    "precio": {"3 €": 0.0, "5 €": -0.35, "7 €": -0.70, "9 €": -1.05},
}
TREN = {
    "Duración": {"2 horas": 0.0, "3 horas": -0.40, "4 horas": -0.85},
    "Precio": {"25 €": 0.0, "40 €": -0.45, "60 €": -1.00},
    "Asiento": {"Estándar": 0.0, "Amplio": 0.35},
    "Wifi": {"Sin wifi": 0.0, "Con wifi": 0.40},
}


def _people(rng: np.random.Generator, n: int) -> pd.DataFrame:
    return pd.DataFrame({
        "id": [f"P{i:03d}" for i in range(1, n + 1)],
        "edad": rng.integers(18, 80, n),
        "zona": rng.choice(["Norte", "Centro", "Sur"], n),
        "peso": np.round(np.clip(rng.lognormal(0, 0.3, n), 0.4, 2.5), 3),
    })


def _profile(rng: np.random.Generator, attributes: dict) -> dict:
    return {name: str(rng.choice(list(levels))) for name, levels in attributes.items()}


def _utility(rng: np.random.Generator, profile: dict, attributes: dict) -> float:
    return sum(attributes[name][level] for name, level in profile.items()) + rng.gumbel()


def choice(n: int = 400, n_tasks: int = 6, seed: int = 1) -> pd.DataFrame:
    """Elección entre dos cafés, con sus características en el mismo archivo."""
    rng = np.random.default_rng(seed)
    rows = []
    for _ in range(n):
        row = {}
        for t in range(1, n_tasks + 1):
            profiles = {p: _profile(rng, CAFE) for p in "AB"}
            for p, values in profiles.items():
                row.update({f"t{t}_{p}_{name}": level for name, level in values.items()})
            won = max("AB", key=lambda p: _utility(rng, profiles[p], CAFE))
            row[f"t{t}_eleccion"] = "NS/NC" if rng.random() < 0.02 else won
        rows.append(row)
    return pd.concat([_people(rng, n), pd.DataFrame(rows)], axis=1)


def vignette(n: int = 600, seed: int = 2) -> pd.DataFrame:
    """Viñeta: cada persona ve una versión de un anuncio de zapatillas."""
    rng = np.random.default_rng(seed)
    df = _people(rng, n)
    df["mensaje"] = rng.choice(["Comodidad", "Descuento", "Duración"], n)
    df["imagen"] = rng.choice(["Solo el producto", "Producto en uso"], n)
    df["envio"] = rng.choice(["De pago", "Gratis"], n)
    shift = (df["mensaje"].map({"Comodidad": 0.0, "Descuento": 0.9, "Duración": 0.4})
             + df["imagen"].map({"Solo el producto": 0.0, "Producto en uso": 0.6})
             + df["envio"].map({"De pago": 0.0, "Gratis": 1.1}))
    df["interes"] = np.clip(np.round(4.2 + shift + rng.normal(0, 1.9, n)), 0, 10).astype(int)
    df["claridad"] = np.clip(np.round(6.5 + 0.5 * (df["mensaje"] == "Descuento") + rng.normal(0, 1.6, n)), 0, 10).astype(int)
    df["compraria"] = np.where(-1.3 + 0.6 * shift + rng.logistic(size=n) > 0, "Sí", "No")
    return df


def choice_with_design(n: int = 450, n_versions: int = 15, n_tasks: int = 6, seed: int = 3) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Elección entre dos viajes en tren. Las respuestas solo dicen la versión
    y la opción elegida; lo que se veía en cada una está en el diseño."""
    rng = np.random.default_rng(seed)
    design = pd.DataFrame([
        {"Versión": v, "Tarea": t, "Perfil": p, **_profile(rng, TREN)}
        for v in range(1, n_versions + 1) for t in range(1, n_tasks + 1) for p in (1, 2)
    ])
    shown = {(r["Versión"], r["Tarea"], r["Perfil"]): {a: r[a] for a in TREN} for r in design.to_dict("records")}
    answers = _people(rng, n)
    versions = rng.permutation(np.arange(n) % n_versions + 1)
    answers["version"] = [f"Versión {v}" for v in versions]
    for t in range(1, n_tasks + 1):
        answers[f"viaje_{t}"] = [
            f"Opción {max((1, 2), key=lambda p: _utility(rng, shown[(v, t, p)], TREN))}" for v in versions
        ]
    return answers, design


def build() -> dict[str, pd.DataFrame]:
    answers, design = choice_with_design()
    return {
        "eleccion_cafe.csv": choice(),
        "vineta_anuncio.csv": vignette(),
        "eleccion_tren_respuestas.csv": answers,
        "eleccion_tren_diseno.csv": design,
    }


if __name__ == "__main__":
    for filename, df in build().items():
        df.to_csv(HERE / filename, index=False, encoding="utf-8-sig", lineterminator="\n")
        print(f"{filename}: {df.shape[0]} filas y {df.shape[1]} columnas")
