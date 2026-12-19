"""Exportación del fichero reestructurado (o de los datos mapeados de una
viñeta) a los formatos habituales de análisis estadístico, no solo a la
vista previa en pantalla: quien analiza el conjunto suele necesitar el
fichero completo en Excel, SPSS o Stata para seguir trabajando con él fuera
de esta herramienta.
"""
import io
import os
import re
import tempfile
import unicodedata

import pandas as pd
import pyreadstat

SUPPORTED_EXPORT_FORMATS = ("csv", "xlsx", "sav", "dta")

_CONTENT_TYPES = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "sav": "application/octet-stream",
    "dta": "application/octet-stream",
}


def safe_column_names(columns: list[str]) -> list[str]:
    """SPSS y Stata no admiten espacios ni signos en los nombres de variable
    (Stata, además, 32 caracteres como máximo). El nombre original se conserva
    como etiqueta de la variable."""
    used: set[str] = set()
    out = []
    for col in columns:
        ascii_name = unicodedata.normalize("NFKD", str(col)).encode("ascii", "ignore").decode()
        name = re.sub(r"\W+", "_", ascii_name).strip("_") or "var"
        if not name[0].isalpha():
            name = f"v_{name}"
        name = name[:32]
        base, i = name, 2
        while name.lower() in used:
            suffix = f"_{i}"
            name, i = base[: 32 - len(suffix)] + suffix, i + 1
        used.add(name.lower())
        out.append(name)
    return out


def export_dataframe(df: pd.DataFrame, fmt: str) -> tuple[bytes, str]:
    """Devuelve (contenido en bytes, content-type) para el formato pedido.

    Los escritores de SPSS/Stata (`pyreadstat`) solo aceptan una ruta de
    fichero real, no un buffer en memoria, así que se escribe a un temporal
    y se lee de vuelta — el mismo patrón que ya usa `readers._read_spss`
    para la lectura.
    """
    if fmt not in SUPPORTED_EXPORT_FORMATS:
        raise ValueError(
            f'Formato de exportación no soportado: "{fmt}". Usa uno de: {", ".join(SUPPORTED_EXPORT_FORMATS)}.'
        )

    if fmt == "csv":
        buf = io.StringIO()
        df.to_csv(buf, index=False)
        return buf.getvalue().encode("utf-8-sig"), _CONTENT_TYPES[fmt]

    if fmt == "xlsx":
        buf = io.BytesIO()
        # Excel no admite más de 31 caracteres en el nombre de la hoja ni
        # ciertas columnas con más de ~16k caracteres; para este uso (datos
        # tabulares normales) el valor por defecto de pandas es suficiente.
        df.to_excel(buf, index=False, sheet_name="datos")
        return buf.getvalue(), _CONTENT_TYPES[fmt]

    labels = [str(c) for c in df.columns]
    df = df.copy()
    df.columns = safe_column_names(labels)
    for col in df.columns:
        if isinstance(df[col].dtype, pd.CategoricalDtype):
            df[col] = df[col].astype(object).where(df[col].notna(), None)

    fd, tmp_path = tempfile.mkstemp(suffix=f".{fmt}")
    try:
        os.close(fd)
        if fmt == "sav":
            pyreadstat.write_sav(df, tmp_path, column_labels=labels)
        else:
            pyreadstat.write_dta(df, tmp_path, column_labels=[label[:80] for label in labels])
        with open(tmp_path, "rb") as f:
            content = f.read()
    finally:
        os.unlink(tmp_path)
    return content, _CONTENT_TYPES[fmt]
