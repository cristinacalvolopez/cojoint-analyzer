"""Modelos de configuración de los "conjuntos" (experimentos) de un proyecto.

Un fichero de encuesta puede contener más de un experimento (p. ej. un
conjoint de elección y una o varias viñetas administradas a submuestras
distintas), así que la unidad de análisis no es "la sesión" sino el
"conjunto": cada uno tiene su propio tipo, su propio filtro de submuestra
opcional y su propio mapeo, y varios conjuntos conviven en la misma sesión.

- `ConjointMappingConfig`: experimento de elección. Una tarea (p. ej. "cj3")
  enfrenta a dos o más perfiles (p. ej. "A"/"B"); cada perfil se describe con
  los mismos atributos, cada uno en una columna distinta del fichero ancho.
  `AttributeMapping.columns` asocia, para ese atributo, cada combinación
  (tarea, perfil) con el nombre de columna de origen.
- `VignetteMappingConfig`: experimento de viñeta. A diferencia del conjoint,
  no hay perfiles enfrentados: cada entrevistado ve un único perfil/estímulo
  (a menudo aleatorizado entre versiones) y lo valora en una variable de
  resultado continua o de escala. Como cada fila del fichero ancho ya es una
  observación completa, no hace falta reestructurar a formato largo.
- `ExternalDesignMappingConfig`: conjoint de elección cuyo diseño (qué
  atributos vio cada perfil en cada tarea) no está incrustado en el fichero
  de respuestas, sino en un fichero de diseño/plan de bloques aparte,
  generado por la herramienta que aleatorizó el experimento. Hay que
  cruzarlo con las respuestas por una o varias claves (p. ej. la versión
  aleatoria asignada a cada entrevistado, y a veces también un bloque
  geográfico o demográfico) antes de poder calcular el AMCE.
"""
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# Columnas propias del fichero largo: un atributo con uno de estos nombres
# las sobrescribiría, así que se renombra (la etiqueta visible no cambia).
RESERVED_NAMES = {"respondent_id", "task", "profile", "choice_set", "chosen", "chosen_label", "weight"}


class LevelEdits(BaseModel):
    """Ediciones del usuario sobre los niveles de un atributo (ver `levels.py`)."""
    name: str = Field(min_length=1)
    label: str = ""
    level_order: list[str] = Field(default_factory=list)
    level_labels: dict[str, str] = Field(default_factory=dict)
    # Atributo numérico (edad, precio…): entra como una recta en vez de con un
    # efecto por nivel. `unit` es el salto que se informa («por cada 10»).
    continuous: bool = False
    unit: float = Field(default=1, gt=0)

    @model_validator(mode="after")
    def label_and_safe_name(self):
        self.label = self.label or self.name
        if self.name in RESERVED_NAMES:
            self.name = f"{self.name}_atributo"
        return self


class AttributeMapping(LevelEdits):
    # columns[task][profile] = nombre de columna en el fichero ancho
    columns: dict[str, dict[str, str]] = Field(default_factory=dict)


class ConjointMappingConfig(BaseModel):
    respondent_id: str | None = None  # columna identificadora; None = índice de fila
    weight_column: str | None = None  # peso muestral de cada persona
    tasks: list[str] = Field(min_length=1)
    profiles: list[str] = Field(min_length=2)
    attributes: list[AttributeMapping] = Field(min_length=1)
    choice_columns: dict[str, str] = Field(default_factory=dict)  # {task: columna de elección}
    # Traduce el valor crudo de la columna de elección al id de perfil elegido,
    # p. ej. {"1": "A", "2": "B"} o {"A": "A", "B": "B"}.
    choice_value_map: dict[str, str] = Field(default_factory=dict)

    def attribute_names(self) -> list[str]:
        return [a.name for a in self.attributes]


class VignetteAttributeMapping(LevelEdits):
    column: str = Field(min_length=1)  # una sola columna: no hay perfil A/B que enfrentar


class VignetteMappingConfig(BaseModel):
    # `outcome_column` es opcional: algunos experimentos de viñeta no tienen
    # una única variable de resultado sino una batería de preguntas sobre el
    # mismo estímulo (p. ej. un anuncio con varias preguntas de opinión
    # detrás). Si no se mapea aquí, el paso "3 · Estimación" no tiene nada
    # que estimar y hay que usar "Estimar batería" en "Tablas comparativas".
    respondent_id: str | None = None
    weight_column: str | None = None
    outcome_column: str | None = None
    outcome_label: str = ""
    # Preguntas con respuesta de texto que el usuario ha confirmado que tienen
    # orden: se puntúan 1, 2, 3… según ese orden.
    ordinal_outcomes: list[str] = Field(default_factory=list)
    attributes: list[VignetteAttributeMapping] = Field(min_length=1)

    @field_validator("outcome_column")
    @classmethod
    def blank_to_none(cls, v: str | None) -> str | None:
        return v or None

    def attribute_names(self) -> list[str]:
        return [a.name for a in self.attributes]


class DesignJoinKey(BaseModel):
    """Une el fichero de respuestas con el de diseño por una variable de
    contexto (p. ej. la región, cuando el diseño reparte bloques
    distintos por región). `value_map` traduce cada valor observado en la
    columna del entrevistado al valor correspondiente en el fichero de
    diseño (p. ej. "Costa del Norte" -> "Zona Norte"); los valores no
    traducidos explícitamente caen en `default_design_value` si se indica
    (p. ej. "Resto de zonas"), o se usan tal cual si `value_map` está vacío.
    """
    design_column: str = Field(min_length=1)
    respondent_column: str = Field(min_length=1)
    value_map: dict[str, str] = Field(default_factory=dict)
    default_design_value: str | None = None


class ExternalDesignAttributeMapping(LevelEdits):
    design_column: str = Field(min_length=1)


class ExternalDesignMappingConfig(BaseModel):
    respondent_id: str | None = None
    weight_column: str | None = None
    tasks: list[str] = Field(min_length=1)
    profiles: list[str] = Field(min_length=2)
    design_task_column: str = Field(min_length=1)
    design_profile_column: str = Field(min_length=1)
    choice_columns: dict[str, str] = Field(default_factory=dict)  # {task: columna de elección del entrevistado}
    choice_value_map: dict[str, str] = Field(default_factory=dict)  # valor crudo -> id de perfil
    join_keys: list[DesignJoinKey] = Field(default_factory=list)
    attributes: list[ExternalDesignAttributeMapping] = Field(min_length=1)

    def attribute_names(self) -> list[str]:
        return [a.name for a in self.attributes]


class RecodeRequest(BaseModel):
    """Crea una nueva columna dicotómica derivada de una columna numérica
    existente (p. ej. "buena" = 1 si `nota` >= 8, si no 0), disponible
    después en cualquier selector de columnas de la sesión."""
    source_column: str = Field(min_length=1)
    new_column: str = Field(min_length=1)
    new_label: str = ""
    operator: Literal[">=", ">", "<=", "<", "=="] = ">="
    threshold: float
    true_label: str = "Sí"
    false_label: str = "No"


class TableExportRequest(BaseModel):
    """Exporta a un fichero descargable cualquier tabla que ya esté en
    pantalla (coeficientes del AMCE, resultados por batería...), sin tener
    que volver a calcular nada en el servidor: el propio cliente manda las
    filas ya construidas."""
    rows: list[dict] = Field(min_length=1)
    filename: str = Field(min_length=1, default="tabla")
    format: Literal["xlsx", "csv"] = "xlsx"


class CrosstabRequest(BaseModel):
    """Tabla cruzada de cada una de `outcome_columns` por cada atributo ya
    mapeado en el conjunto de viñeta (no hace falta re-mapear nada)."""
    outcome_columns: list[str] = Field(min_length=1)


class BatteryEstimateRequest(BaseModel):
    """Repite la regresión de una viñeta (resultado ~ atributos) para cada
    una de varias variables de resultado a la vez: pensado para experimentos
    donde no hay una única variable dependiente, sino una batería de
    preguntas (a menudo escalas Likert) sobre el mismo estímulo ya mapeado.
    Las columnas que no se puedan tratar como escala numérica se omiten
    (ver `skipped` en la respuesta) en vez de abortar toda la batería."""
    outcome_columns: list[str] = Field(min_length=1)
    attributes: list[str] | None = None  # None = todos los mapeados
    baselines: dict[str, str] = Field(default_factory=dict)


class MultiResponseItem(BaseModel):
    column: str = Field(min_length=1)
    label: str = ""
    selected_value: str | None = None


class MultiResponseRequest(BaseModel):
    items: list[MultiResponseItem] = Field(min_length=1)
    group_attribute: str | None = None  # nombre del atributo ya mapeado para desglosar, si se quiere


class AmceRequest(BaseModel):
    method: str = Field(default="ols", pattern="^(ols|clogit)$")
    attributes: list[str] | None = None  # None = todos los mapeados
    baselines: dict[str, str] = Field(default_factory=dict)  # categoría de referencia por atributo


class VignetteEstimateRequest(BaseModel):
    attributes: list[str] | None = None  # None = todos los mapeados
    baselines: dict[str, str] = Field(default_factory=dict)


class SampleFilter(BaseModel):
    """Restringe un conjunto a las filas donde `column` vale uno de `values`
    (p. ej. `MODULO` = 1, para aislar un experimento de los demás que
    comparten el mismo fichero)."""
    column: str = Field(min_length=1)
    values: list[str] = Field(min_length=1)


class ExperimentCreate(BaseModel):
    name: str = Field(min_length=1)
    kind: Literal["conjoint", "vignette", "conjoint_design"] = "conjoint"
    sample_filter: SampleFilter | None = None


class ExperimentUpdate(BaseModel):
    name: str | None = None
    sample_filter: SampleFilter | None = None
    clear_sample_filter: bool = False


class LevelsUpdate(BaseModel):
    """Cambios del editor de niveles para un atributo ya configurado."""
    name: str = Field(min_length=1)
    label: str = ""
    level_order: list[str] = Field(default_factory=list)
    level_labels: dict[str, str] = Field(default_factory=dict)
    continuous: bool = False
    unit: float = Field(default=1, gt=0)


class CodebookApply(BaseModel):
    """Etiquetas leídas de un libro de códigos: {atributo: {código: etiqueta}}."""
    labels: dict[str, dict[str, str]] = Field(min_length=1)
    names: dict[str, str] = Field(default_factory=dict)  # {atributo: nombre visible}


class OrdinalOutcome(BaseModel):
    """El usuario confirma que las respuestas de texto de `column` tienen orden."""
    column: str = Field(min_length=1)
    ordinal: bool = True


class AddedColumn(BaseModel):
    """Variable traída de otro archivo (p. ej. un peso), con el valor de cada
    persona. Solo se guarda dentro del proyecto: son datos."""
    key_column: str
    new_column: str = Field(min_length=1)
    label: str = ""
    values: dict[str, float | str | None]


class MissingCodes(BaseModel):
    """Valores que en este experimento cuentan como «sin respuesta»."""
    columns: list[str] = Field(min_length=1)
    values: list[str] = Field(default_factory=list)  # vacío = volver a contarlos como válidos


class SessionConfig(BaseModel):
    experiments: list[dict]
    recodes: list[RecodeRequest] = Field(default_factory=list)
    added_columns: list[AddedColumn] = Field(default_factory=list)
    reshape: dict | None = None  # cómo se pasó a una fila por persona (ver `longform.py`)


class AcceptProposals(BaseModel):
    """Propuestas del primer análisis que se aceptan."""
    ids: list[str] = Field(min_length=1)
    confirm: bool = True  # False: se crean sin confirmar, para corregirlas antes


class ExploreRequest(BaseModel):
    """Una variable, o varias si son las opciones de una respuesta múltiple."""
    columns: list[str] = Field(min_length=1)
    by: str | None = None
    weight_column: str | None = None
    person_column: str | None = None
    sample_filter: SampleFilter | None = None


class GroupsRequest(BaseModel):
    column: str = Field(min_length=1)
    method: str = Field(default="ols", pattern="^(ols|clogit)$")
    attributes: list[str] | None = None
    baselines: dict[str, str] = Field(default_factory=dict)


class ExperimentDuplicate(BaseModel):
    name: str = Field(min_length=1)
