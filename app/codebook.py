"""Libro de códigos: un Excel o CSV que dice qué significa cada código.

No hay un formato único, así que se reconocen los dos habituales:

- Tabla: una fila por código, con columnas como «atributo», «código» y
  «etiqueta» (el atributo puede escribirse solo en su primera fila).
- Bloques: el nombre del atributo y, debajo, sus códigos con su etiqueta. El
  nombre puede ir en una fila propia o en la misma que el primer código.

Aquí solo se lee y se propone; la interfaz enseña la propuesta antes de
aplicarla.
"""
import io
import re
import unicodedata

import pandas as pd

from .levels import canonical
from .readers import read_csv_table

_CODE_NAMES = {"codigo", "cod", "code", "valor", "value", "nivel", "level"}
_LABEL_NAMES = {"etiqueta", "label", "texto", "text", "significado", "descripcion", "description", "nombre del nivel", "etiqueta del nivel"}
_ATTR_NAMES = {"atributo", "attribute", "variable", "factor", "pregunta", "dimension"}


def plain(text) -> str:
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().casefold()
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _sheets(filename: str, content: bytes) -> dict[str, pd.DataFrame]:
    name = filename.lower()
    if name.endswith((".xlsx", ".xls")):
        return pd.read_excel(io.BytesIO(content), sheet_name=None, header=None, dtype=object)
    if name.endswith(".csv"):
        return {"": read_csv_table(content)}
    raise ValueError("El libro de códigos debe ser un Excel (.xlsx, .xls) o un CSV.")


def _rows(sheet: pd.DataFrame) -> list[dict[int, str]]:
    """Filas con alguna celda escrita: {columna: texto}."""
    out = []
    for row in sheet.to_numpy(dtype=object):
        cells = {i: canonical(v) for i, v in enumerate(row) if not pd.isna(v) and str(v).strip()}
        if cells:
            out.append(cells)
    return out


def _as_table(rows: list[dict[int, str]]) -> list[dict] | None:
    for start, row in enumerate(rows[:10]):
        names = {plain(v): i for i, v in row.items()}
        code = next((i for n, i in names.items() if n in _CODE_NAMES), None)
        label = next((i for n, i in names.items() if n in _LABEL_NAMES), None)
        if code is None or label is None:
            continue
        attr = next((i for n, i in names.items() if n in _ATTR_NAMES), None)
        blocks: dict[str, dict] = {}
        title = ""
        for r in rows[start + 1:]:
            title = r.get(attr, title) if attr is not None else ""
            if code in r and label in r:
                blocks.setdefault(title, {"title": title, "number": None, "labels": {}})["labels"][r[code]] = r[label]
        return list(blocks.values())
    return None


def _as_blocks(rows: list[dict[int, str]]) -> list[dict]:
    blocks: list[dict] = []

    def open_block(cells: list[str]) -> None:
        number = cells[0] if len(cells) > 1 and cells[0].isdigit() else None
        blocks.append({"title": cells[1] if number else cells[0], "number": number, "labels": {}})

    for i, row in enumerate(rows):
        cols = sorted(row)
        after = sorted(rows[i + 1]) if i + 1 < len(rows) else []
        if len(cols) == 1 or (after and after[0] > cols[0] and len(after) >= 2 and after[0] not in cols):
            open_block([row[c] for c in cols])  # fila de título: lo siguiente va más a la derecha
        elif after and after[0] > cols[0] and len(cols) >= 3 and after[0] in cols:
            cut = cols.index(after[0])  # título y primer código en la misma fila
            open_block([row[c] for c in cols[:cut]])
            blocks[-1]["labels"][row[cols[cut]]] = row[cols[cut + 1]] if cut + 1 < len(cols) else ""
        elif blocks:
            blocks[-1]["labels"][row[cols[0]]] = row[cols[1]]
    return blocks


def parse(filename: str, content: bytes) -> list[dict]:
    """Devuelve `[{"title", "number", "labels": {código: etiqueta}}]`."""
    out: list[dict] = []
    for name, sheet in _sheets(filename, content).items():
        rows = _rows(sheet)
        blocks = _as_table(rows)
        if blocks is None:
            blocks = _as_blocks(rows)
        for b in blocks:
            b["labels"] = {k: v for k, v in b["labels"].items() if v}
            b["title"] = b["title"] or str(name)
            if b["labels"]:
                out.append(b)
    if not out:
        raise ValueError("No se ha encontrado ninguna pareja de código y etiqueta. Prueba con tres columnas: atributo, código y etiqueta.")
    return out


def match(blocks: list[dict], attributes: list[dict]) -> list[dict]:
    """Propone a qué atributo corresponde cada bloque. `attributes`:
    `[{"name", "label", "values": [códigos en los datos]}]`. Además del
    nombre (o el número de orden), los códigos tienen que estar en los datos."""
    options = []
    for i, b in enumerate(blocks):
        for a in attributes:
            coverage = sum(v in b["labels"] for v in a["values"]) / len(a["values"]) if a["values"] else 0
            if coverage < 0.5:
                continue
            title, names = plain(b["title"]), {plain(a["name"]), plain(a["label"])}
            last = re.search(r"(\d+)$", a["name"])
            if title in names:
                score = 3
            elif any(n and title and (f" {n} " in f" {title} " or f" {title} " in f" {n} ") for n in names):
                score = 2
            elif b["number"] and last and int(last.group(1)) == int(b["number"]):
                score = 1
            else:
                continue
            options.append((score + coverage, i, a["name"]))
    # Una lista por atributo, empezando por las coincidencias más fiables.
    chosen: dict[int, str] = {}
    for _, i, name in sorted(options, key=lambda o: -o[0]):
        if i not in chosen and name not in chosen.values():
            chosen[i] = name
    return [{**b, "attribute": chosen.get(i)} for i, b in enumerate(blocks)]
