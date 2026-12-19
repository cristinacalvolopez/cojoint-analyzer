"""Casos que antes daban un resultado equivocado sin avisar, y las funciones
que ayudan a detectarlos: niveles, cruce, redundancia, revisión, historial y
proyectos guardados."""
import io
import json

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.amce import run_ols_amce
from app.crosstab import build_multi_response_summary
from app.design_join import build_long_df, join_report
from app.export import safe_column_names
from app.levels import apply_levels, canonical
from app.main import app
from app.review import suspicious_codes
from app.schema import ExternalDesignMappingConfig, VignetteAttributeMapping, VignetteMappingConfig
from app.vignette import run_vignette_ols


@pytest.fixture
def client():
    return TestClient(app)


def attr(**k):
    return VignetteAttributeMapping(**{"name": "a", "label": "A", "column": "a", **k})


# ---------- Niveles ----------
def test_canonical_iguala_1_y_1_0():
    assert canonical(1.0) == canonical("1.0") == canonical(1) == "1"


def test_niveles_respetan_orden_nombres_y_agrupacion():
    s = pd.Series(["bajo", "medio", "alto", "medio"])
    out = apply_levels(s, attr(level_order=["bajo", "medio", "alto"], level_labels={"medio": "Resto", "alto": "Resto"}))
    assert list(out.cat.categories) == ["bajo", "Resto"]
    assert out.tolist() == ["bajo", "Resto", "Resto", "Resto"]


def test_orden_de_la_categorica_original_no_se_pierde():
    s = pd.Series(pd.Categorical(["Mucho", "Poco", "Nada"], categories=["Nada", "Poco", "Mucho"], ordered=True))
    assert list(apply_levels(s, attr()).cat.categories) == ["Nada", "Poco", "Mucho"]


def test_nombre_reservado_no_pisa_columnas_internas():
    assert attr(name="task").name != "task"


# ---------- Cruce con el diseño ----------
def design_config(**key):
    return ExternalDesignMappingConfig(**{
        "respondent_id": "id", "design_task_column": "t", "design_profile_column": "p", "tasks": ["1"], "profiles": ["1", "2"],
        "join_keys": [{"design_column": "v", "respondent_column": "v", "value_map": {}, "default_design_value": None, **key}],
        "attributes": [{"name": "g", "label": "g", "design_column": "g"}],
        "choice_columns": {"1": "c"}, "choice_value_map": {"A": "1", "B": "2"},
    })


DESIGN = pd.DataFrame({"v": [1, 1, 2, 2], "t": 1, "p": [1, 2, 1, 2], "g": ["h", "m", "m", "h"]})


def test_cruce_une_1_0_con_1():
    resp = pd.DataFrame({"id": [1, 2], "v": [1.0, 2.0], "c": ["A", "B"]})
    assert build_long_df(resp, DESIGN, design_config())["g"].notna().all()


def test_clave_vacia_no_recibe_el_valor_por_defecto():
    resp = pd.DataFrame({"id": [1, 2, 3], "v": [1.0, np.nan, 9.0], "c": ["A", "B", "A"]})
    config = design_config(value_map={"1": "1"}, default_design_value="2")
    long_df = build_long_df(resp, DESIGN, config)
    lost = long_df.groupby("respondent_id")["g"].apply(lambda g: g.isna().all())
    assert lost.tolist() == [False, True, False]
    assert join_report(resp, DESIGN, config)["n_missing_key"] == 1


# ---------- Modelos ----------
def test_atributos_redundantes_dan_error_con_sus_nombres():
    rng = np.random.default_rng(0)
    g = rng.choice(["h", "m"], 400)
    df = pd.DataFrame({"respondent_id": np.repeat(range(100), 4), "choice_set": np.repeat(range(200), 2),
                       "chosen": np.tile([0, 1], 200), "color": g, "copia": np.where(g == "h", "x", "y")})
    with pytest.raises(ValueError, match="copia"):
        run_ols_amce(df, ["color", "copia"])


def test_vineta_agrupa_errores_solo_si_se_repiten_personas():
    rng = np.random.default_rng(0)
    df = pd.DataFrame({"id": np.repeat(range(100), 2), "a": rng.choice(["x", "y"], 200), "y": rng.normal(size=200)})
    config = VignetteMappingConfig(respondent_id="id", outcome_column="y", outcome_label="y", attributes=[attr()])
    repeated = run_vignette_ols(df, config)
    single = run_vignette_ols(df.assign(id=range(200)), config)
    assert (repeated["clustered"], repeated["n_respondents"]) == (True, 100)
    assert (single["clustered"], single["n_respondents"]) == (False, 200)
    assert repeated["coefficients"][0]["estimate"] == pytest.approx(single["coefficients"][0]["estimate"])


def test_respuesta_multiple_no_cuenta_los_ceros_como_marcados():
    df = pd.DataFrame({"a": [0, 1, 0, 1.0], "b": ["No", "Sí", "No", "No"]})
    rows = {r["column"]: r for r in build_multi_response_summary(df, [{"column": "a", "label": "a"}, {"column": "b", "label": "b"}])["overall"]}
    assert (rows["a"]["n"], rows["b"]["n"]) == (2, 1)
    assert rows["a"]["pct_of_cases"] == 50


def test_detecta_codigos_fuera_de_escala():
    assert suspicious_codes(pd.Series([0, 3, 5, 10, 99])) == ["99"]
    assert suspicious_codes(pd.Series([1, 2, 3, 4, 5])) == []


def test_nombres_exportables_unicos():
    names = safe_column_names(["Material exterior", "Material-exterior", "1º año", "x" * 50])
    assert len(set(names)) == 4 and all(n.isascii() and " " not in n and len(n) <= 32 for n in names)


# ---------- API ----------
def vignette_session(client):
    rng = np.random.default_rng(2)
    n = 120
    df = pd.DataFrame({"folio": range(n), "texto": rng.choice(["A", "B", "C"], n), "nota": rng.integers(0, 11, n).astype(float)})
    df.loc[:5, "nota"] = 99
    sid = client.post("/api/upload", files={"file": ("d.csv", df.to_csv(index=False).encode())}).json()["session_id"]
    eid = client.post(f"/api/experiments/{sid}", json={"name": "V", "kind": "vignette"}).json()["id"]
    mapping = {"respondent_id": "folio", "outcome_column": "nota", "outcome_label": "Nota", "attributes": [{"name": "texto", "label": "Texto", "column": "texto"}]}
    r = client.post(f"/api/vignette/{sid}/{eid}/apply", json=mapping)
    assert r.status_code == 200, r.text
    return sid, eid


def estimate(client, sid, eid):
    r = client.post(f"/api/vignette/{sid}/{eid}/estimate", json={"attributes": ["texto"], "baselines": {}})
    assert r.status_code == 200, r.text
    return r.json()


def test_sesion_caducada_da_404(client):
    r = client.get("/api/session/no-existe")
    assert r.status_code == 404 and "detail" in r.json()


def test_revision_propone_quitar_el_99_y_se_puede_deshacer(client):
    sid, eid = vignette_session(client)
    items = client.get(f"/api/experiments/{sid}/{eid}/review").json()["items"]
    action = next(i["action"] for i in items if i["action"] and i["action"]["type"] == "missing")
    assert action["values"] == ["99"]
    assert estimate(client, sid, eid)["n"] == 120
    client.post(f"/api/experiments/{sid}/{eid}/missing", json={"columns": action["columns"], "values": action["values"]})
    assert estimate(client, sid, eid)["n"] == 114
    client.post(f"/api/session/{sid}/undo")
    assert estimate(client, sid, eid)["n"] == 120


def test_deshacer_recupera_un_experimento_eliminado(client):
    sid, eid = vignette_session(client)
    client.delete(f"/api/experiments/{sid}/{eid}")
    p = client.post(f"/api/session/{sid}/undo").json()
    assert [e["id"] for e in p["experiments"]] == [eid]
    assert estimate(client, sid, eid)["n"] == 120


def test_niveles_editados_llegan_al_grafico_y_al_proyecto(client):
    sid, eid = vignette_session(client)
    client.post(f"/api/experiments/{sid}/{eid}/missing", json={"columns": ["nota"], "values": ["99"]})
    r = client.post(f"/api/experiments/{sid}/{eid}/levels", json={"name": "texto", "label": "Versión", "level_order": ["C", "A", "B"], "level_labels": {"C": "Control"}})
    assert r.status_code == 200, r.text
    before = estimate(client, sid, eid)
    assert [(row["attribute_label"], row["level"]) for row in before["plot_rows"]] == [("Versión", "Control"), ("Versión", "A"), ("Versión", "B")]

    project = client.get(f"/api/session/{sid}/project").content
    opened = client.post("/api/project/open", files={"file": ("d.cojoint", io.BytesIO(project))}).json()
    assert opened["session_id"] != sid and opened["report"]["restored"] == ["V"]
    assert estimate(client, opened["session_id"], opened["experiments"][0]["id"])["plot_rows"] == before["plot_rows"]


def test_configuracion_no_lleva_datos_y_se_puede_recuperar(client):
    sid, _ = vignette_session(client)
    config = client.get(f"/api/session/{sid}/config").json()
    assert "99" not in json.dumps(config["experiments"][0].get("mapping", {}))
    other, _ = vignette_session(client)
    r = client.post(f"/api/session/{other}/config", json={"experiments": config["experiments"], "recodes": config.get("recodes", [])})
    assert r.status_code == 200 and r.json()["report"]["restored"] == ["V"]


def test_proyecto_corrupto_da_un_error_claro(client):
    r = client.post("/api/project/open", files={"file": ("x.cojoint", b"nada")})
    assert r.status_code == 400 and r.json()["detail"]


def test_explicacion_usa_los_valores_propios(client):
    sid, eid = vignette_session(client)
    text = json.dumps(estimate(client, sid, eid)["explanation"], ensure_ascii=False)
    assert "120 valoraciones" in text and " %" not in text
