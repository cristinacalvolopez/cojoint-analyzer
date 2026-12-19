"""Motor de transformación wide -> long para el experimento conjoint.

Cada fila del fichero ancho (un entrevistado) se despliega en
``n_tareas * n_perfiles`` filas del fichero largo: una fila por perfil
evaluado, con sus atributos, la tarea y el perfil a los que pertenece, el
identificador del conjunto de elección (necesario para el clogit) y la
variable binaria `chosen` que indica si ese perfil fue el elegido en esa
tarea.
"""
import numpy as np
import pandas as pd

from .levels import apply_levels, category_levels, source_order
from .schema import ConjointMappingConfig
from .weights import read_weights


def respondent_keys(df: pd.DataFrame, id_column: str | None) -> tuple[pd.Series, pd.Series]:
    """Devuelve (persona, fila). `persona` agrupa los errores estándar;
    `fila` es única y sirve para que dos filas con el mismo identificador no
    se mezclen en un mismo conjunto de elección."""
    row = pd.Series(df.index.astype(str), index=df.index)
    if id_column is None:
        return row, row
    ids = df[id_column]
    person = ids.astype(object).where(ids.notna(), "sin_id_" + row).astype(str)
    return person, person.where(~person.duplicated(keep=False), person + "#" + row)


def wide_to_long(df: pd.DataFrame, config: ConjointMappingConfig) -> pd.DataFrame:
    respondent, row_key = respondent_keys(df, config.respondent_id)
    weights = read_weights(df, config.weight_column) if config.weight_column else None

    blocks: list[pd.DataFrame] = []
    for task in config.tasks:
        choice_col = config.choice_columns.get(task)
        raw_choice = df[choice_col].astype(str) if choice_col in (df.columns if choice_col else []) else None
        chosen_profile = raw_choice.map(config.choice_value_map) if raw_choice is not None else None

        for profile in config.profiles:
            block = pd.DataFrame(index=df.index)
            block["respondent_id"] = respondent
            block["task"] = task
            block["profile"] = profile
            block["choice_set"] = row_key + "__" + str(task)

            for attr in config.attributes:
                col = attr.columns.get(task, {}).get(profile)
                block[attr.name] = df[col] if col in df.columns else np.nan

            if chosen_profile is not None:
                block["chosen"] = (chosen_profile == profile).astype("Int64")
                block.loc[chosen_profile.isna(), "chosen"] = pd.NA
            else:
                block["chosen"] = pd.NA
            if weights is not None:
                block["weight"] = weights

            blocks.append(block)

    long_df = pd.concat(blocks, ignore_index=True)
    for attr in config.attributes:
        sources = [df[c] for by_profile in attr.columns.values() for c in by_profile.values() if c in df.columns]
        long_df[attr.name] = apply_levels(long_df[attr.name], attr, source_order(sources))
    long_df = long_df.sort_values(["respondent_id", "task", "profile"]).reset_index(drop=True)
    return long_df


def reshape_summary(long_df: pd.DataFrame, config: ConjointMappingConfig) -> dict:
    n_respondents = long_df["respondent_id"].nunique()
    n_choice_sets = long_df["choice_set"].nunique()
    n_rows = len(long_df)
    missing_choice = int(long_df["chosen"].isna().sum())

    # Cada conjunto de elección (entrevistado x tarea) debe tener exactamente
    # un perfil marcado como elegido; si no, algo falló en el mapeo de la
    # columna de elección (valor sin traducir, no-respuesta, etc.).
    choice_counts = long_df.groupby("choice_set")["chosen"].sum(min_count=1)
    sets_without_choice = int((choice_counts.fillna(0) == 0).sum())
    sets_with_multiple = int((choice_counts.fillna(0) > 1).sum())

    attribute_coverage = {
        attr: {
            "n_missing": int(long_df[attr].isna().sum()),
            "n_levels": len(category_levels(long_df[attr])),
            "levels": category_levels(long_df[attr]),
        }
        for attr in config.attribute_names()
    }

    return {
        "n_respondents": n_respondents,
        "n_tasks": len(config.tasks),
        "n_profiles": len(config.profiles),
        "n_choice_sets": n_choice_sets,
        "n_rows": n_rows,
        "missing_choice_rows": missing_choice,
        "choice_sets_without_selection": sets_without_choice,
        "choice_sets_with_multiple_selections": sets_with_multiple,
        "attribute_coverage": attribute_coverage,
    }
