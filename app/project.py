"""Guardar y abrir un proyecto completo en un solo fichero (.cojoint).

Es un ZIP con los ficheros originales tal como se subieron y un JSON con la
configuración. Al abrirlo se vuelven a aplicar los mismos pasos, así que no
contiene objetos ejecutables. Solo se crea cuando el usuario lo descarga.
"""
import io
import json
import zipfile

PROJECT_VERSION = 1
MAX_UNPACKED_BYTES = 200 * 1024 * 1024


def pack(config: dict, data: bytes, designs: dict[int, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("proyecto.json", json.dumps({**config, "project_version": PROJECT_VERSION}, ensure_ascii=False, indent=2))
        z.writestr("datos", data)
        for index, content in designs.items():
            z.writestr(f"diseno_{index}", content)
    return buf.getvalue()


def unpack(content: bytes) -> tuple[dict, bytes, dict[int, bytes]]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED_BYTES:
                raise ValueError("El proyecto es demasiado grande.")
            config = json.loads(z.read("proyecto.json"))
            names = set(z.namelist())
            designs = {i: z.read(f"diseno_{i}") for i in range(len(config.get("experiments", []))) if f"diseno_{i}" in names}
            return config, z.read("datos"), designs
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError, UnicodeDecodeError, AttributeError) as e:
        raise ValueError("Este archivo no es un proyecto de Cojoint Analyzer.") from e
