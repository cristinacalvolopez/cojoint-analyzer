"""Primer análisis del archivo: propuestas, archivos que faltan, formato largo."""
import json

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import longform
from app.advisor import analyze, find_grids
from app.main import SAMPLES_DIR, app

client = TestClient(app)


def upload(df, name="datos.csv"):
    r = client.post("/api/upload", files={"file": (name, df.to_csv(index=False).encode())})
    assert r.status_code == 200, r.text
    return r.json()["session_id"]


def advice(sid):
    r = client.get(f"/api/session/{sid}/advice")
    assert r.status_code == 200 and not r.json()["error"], r.text
    return r.json()


def several_experiments(n=900, seed=1):
    """Una encuesta con tres experimentos, uno por tercio de la muestra."""
    rng = np.random.default_rng(seed)
    part = np.resize([1, 2, 3], n)
    df = pd.DataFrame({"folio": np.arange(1000, 1000 + n), "sexo": rng.choice(["Mujer", "Hombre"], n), "edad": rng.integers(18, 80, n),
                       "modulo": [f"Módulo {p}" for p in part]})
    only = lambda p, values: pd.Series(values, dtype=object).where(part == p)
    for t in (1, 2, 3):
        for s in "AB":
            df[f"t{t}_{s}_color"] = only(1, rng.choice(["rojo", "azul", "verde"], n))
            df[f"t{t}_{s}_precio"] = only(1, rng.choice(["5 €", "9 €"], n))
        df[f"t{t}_eleccion"] = only(1, rng.choice(["A", "B"], n))
    df["version_folleto"] = only(2, rng.integers(1, 5, n))
    for t in (1, 2, 3, 4):
        df[f"folleto_{t}"] = only(2, rng.choice(["Folleto 1", "Folleto 2"], n))
    df["mensaje"] = only(3, rng.choice(["Mensaje A", "Mensaje B"], n))
    df["interes"] = only(3, rng.integers(0, 11, n))
    df["interes_NS"] = only(3, rng.choice([0, 1], n, p=[.9, .1]))
    df["compraria"] = only(3, rng.choice(["Sí", "No"], n))
    df["peso"] = rng.uniform(0.5, 1.5, n).round(3)
    return df


def test_varios_experimentos_en_un_archivo():
    df = several_experiments()
    sid = upload(df)
    a = advice(sid)
    assert a["id_column"] == "folio" and a["weight"] == "peso"
    assert [(p["kind"], p["name"], p["n_people"]) for p in a["proposals"]] == [
        ("conjoint", "Módulo 1", 300), ("conjoint_design", "Módulo 2", 300), ("vignette", "Módulo 3", 300)]
    for i, p in enumerate(a["proposals"], start=1):
        assert p["sample_filter"] == {"column": "modulo", "values": [f"Módulo {i}"]}
    assert "4 × 4 × 2 = 32 filas" in a["proposals"][1]["needs"]["rows"]
    assert a["proposals"][2]["mapping"]["outcome_column"] == "interes"
    assert "interes_NS" not in [o["name"] for o in a["proposals"][2]["outcomes"]]
    assert [f["id"] for f in a["files"] if f["required"]] == ["design"]
    assert not a["unresolved"]


def test_aceptar_crea_deshace_y_no_repite():
    sid = upload(several_experiments())
    a = advice(sid)
    r = client.post(f"/api/session/{sid}/accept", json={"ids": [p["id"] for p in a["proposals"]]}).json()
    assert [(c["confirmed"], c["problem"]) for c in r["created"]] == [(True, None), (False, None), (True, None)]
    assert all(p["used_by"] for p in advice(sid)["proposals"])
    eid = r["created"][0]["id"]
    res = client.post(f"/api/amce/{sid}/{eid}", json={})
    assert res.status_code == 200 and res.json()["n_respondents"] == 300 and res.json()["weight"]["label"] == "peso"
    assert "cov" not in res.json()
    # Repetir la misma propuesta no crea otro experimento.
    assert client.post(f"/api/session/{sid}/accept", json={"ids": ["p0"]}).status_code == 400
    assert client.post(f"/api/session/{sid}/undo").json()["experiments"] == []
    assert not any(p["used_by"] for p in advice(sid)["proposals"])


def test_aceptar_sin_confirmar_para_corregir():
    sid = upload(several_experiments())
    r = client.post(f"/api/session/{sid}/accept", json={"ids": ["p0"], "confirm": False}).json()
    state = client.get(f"/api/experiments/{sid}/{r['created'][0]['id']}/state").json()
    assert state["mapping"] is None and state["experiment"]["sample_filter"]["column"] == "modulo"


def test_parte_de_la_muestra_sin_experimento_reconocido():
    df = several_experiments().drop(columns=["mensaje"])
    a = analyze(df, {})
    assert [(u["shown"], u["n"]) for u in a["unresolved"]] == [("Módulo 3", 300)]


@pytest.mark.parametrize("pattern", ["t{t}_{p}_{a}", "{a}_{t}_{p}", "perfil{n}_tarea{t}_{a}", "{a}.{p}.{t}", "cj-{t}-{a}-{p}"])
def test_reconoce_distintas_formas_de_nombrar(pattern):
    columns = [pattern.format(t=t, p=p, n=n, a=a) for t in range(1, 6) for n, p in ((1, "A"), (2, "B")) for a in ("marca", "origen", "precio")]
    grids = find_grids(["id", "edad", "p1_1", "p1_2", *columns])
    assert len(grids) == 1
    g = grids[0]
    assert len(g["tasks"]) == 5 and len(g["profiles"]) == 2
    assert sorted(a["name"] for a in g["attributes"]) == ["marca", "origen", "precio"]


def test_dos_experimentos_de_eleccion_con_la_misma_forma():
    columns = [f"{e}{t}_{p}_{a}" for e, attrs in (("cafe", ("marca", "origen")), ("tren", ("precio", "wifi"))) for t in (1, 2, 3) for p in "AB" for a in attrs]
    assert sorted(sorted(a["name"] for a in g["attributes"]) for g in find_grids(columns)) == [["marca", "origen"], ["precio", "wifi"]]


def test_no_inventa_experimentos_en_una_encuesta_normal():
    rng = np.random.default_rng(3)
    n = 600
    df = pd.DataFrame({"id": range(n), "sexo": rng.choice(["Mujer", "Hombre"], n), "zona": rng.choice(["Norte", "Sur", "Este"], n), "edad": rng.integers(18, 90, n)})
    for q, values in (("p1", [1, 2, 3, 4, 5]), ("p2", [0, 1]), ("p3", ["Sí", "No"])):
        for i in range(1, 7):
            df[f"{q}_{i}"] = rng.choice(values, n)
    a = analyze(df, {})
    assert a["proposals"] == []
    assert [len(m["columns"]) for m in a["multi"]] == [6, 6]


def test_quita_la_columna_que_repite_otras():
    rng = np.random.default_rng(4)
    n = 400
    df = pd.DataFrame({"id": range(n), "texto": rng.choice(["Texto A", "Texto B"], n), "foto": rng.choice(["Foto A", "Foto B"], n)})
    df["texto_foto"] = df["texto"] + " + " + df["foto"]
    df["nota"] = rng.integers(0, 11, n)
    (p,) = analyze(df, {})["proposals"]
    assert [a["name"] for a in p["mapping"]["attributes"]] == ["texto", "foto"]
    assert "texto_foto" in p["notes"][0]


def test_avisa_si_se_sube_el_diseno_en_vez_de_las_respuestas():
    sid = client.post("/api/upload", files={"file": ("d.csv", (SAMPLES_DIR / "eleccion_tren_diseno.csv").read_bytes())}).json()["session_id"]
    assert advice(sid)["is_design"]


def test_eleccion_incompleta_se_propone_y_lo_dice():
    df = pd.read_csv(SAMPLES_DIR / "eleccion_cafe.csv")
    df = df.drop(columns=[c for c in df if c.endswith("_eleccion")])
    sid = upload(df)
    (p,) = advice(sid)["proposals"]
    assert not p["sure"] and "tendrás que indicarla" in p["why"][1]
    created = client.post(f"/api/session/{sid}/accept", json={"ids": ["p0"]}).json()["created"]
    assert not created[0]["confirmed"]


# ---------- Formato largo ----------


def long_cafe(shuffle=True, profile=True):
    wide = pd.read_csv(SAMPLES_DIR / "eleccion_cafe.csv")
    rows = []
    for _, r in wide.iterrows():
        for t in range(1, 7):
            for p in "AB":
                row = {"id": r["id"], "edad": r["edad"], "peso": r["peso"], "tarea": t, "perfil": p,
                       **{a: r[f"t{t}_{p}_{a}"] for a in ("marca", "origen", "envase", "precio")}}
                row["elegido"] = None if pd.isna(r[f"t{t}_eleccion"]) else int(r[f"t{t}_eleccion"] == p)
                rows.append(row)
    df = pd.DataFrame(rows)
    if not profile:
        df = df.drop(columns="perfil")
    return wide, df.sample(frac=1, random_state=1) if shuffle else df


def effects(sid, eid):
    return client.post(f"/api/amce/{sid}/{eid}", json={}).json()["coefficients"]


@pytest.mark.parametrize("profile", [True, False])
def test_formato_largo_da_lo_mismo_que_el_ancho(profile):
    wide, df = long_cafe(shuffle=profile, profile=profile)
    sid_w, sid_l = upload(wide), upload(df)
    a = advice(sid_l)
    assert a["long"]["n_people"] == 400 and a["long"]["n_tasks"] == 6 and a["long"]["attributes"] == ["marca", "origen", "envase", "precio"]
    assert a["proposals"] == []
    back = client.post(f"/api/session/{sid_l}/to-wide").json()
    assert back["n_rows"] == 400
    out = []
    for sid in (sid_w, sid_l):
        (p,) = advice(sid)["proposals"]
        created = client.post(f"/api/session/{sid}/accept", json={"ids": [p["id"]]}).json()["created"][0]
        assert created["confirmed"], created
        out.append({(c["attribute"], c["level"]): (c["estimate"], c["std_err"]) for c in effects(sid, created["id"])})
    assert out[0].keys() == out[1].keys()
    for k in out[0]:
        assert out[0][k] == pytest.approx(out[1][k], abs=1e-10)


def test_proyecto_recuerda_el_cambio_de_formato():
    _, df = long_cafe()
    sid = upload(df)
    client.post(f"/api/columns/{sid}/recode", json={"source_column": "edad", "new_column": "joven", "operator": "<", "threshold": 35})
    client.post(f"/api/session/{sid}/to-wide")
    client.post(f"/api/columns/{sid}/recode", json={"source_column": "edad", "new_column": "mayor", "operator": ">", "threshold": 60})
    eid = client.post(f"/api/session/{sid}/accept", json={"ids": ["p0"]}).json()["created"][0]["id"]
    before = effects(sid, eid)
    content = client.get(f"/api/session/{sid}/project").content
    opened = client.post("/api/project/open", files={"file": ("x.cojoint", content)}).json()
    assert opened["report"] == {"restored": ["Elección"], "pending_design": [], "failed": []}
    assert {"joven", "mayor"} <= {c["name"] for c in opened["columns"]}
    assert effects(opened["session_id"], opened["experiments"][0]["id"]) == before
    # También con la configuración suelta sobre el mismo archivo.
    config = client.get(f"/api/session/{sid}/config").json()
    other = upload(df)
    report = client.post(f"/api/session/{other}/config", json=json.loads(json.dumps(config))).json()["report"]
    assert report["restored"] == ["Elección"] and not report["failed"]


def test_deshacer_el_cambio_de_formato():
    _, df = long_cafe()
    sid = upload(df)
    client.post(f"/api/session/{sid}/to-wide")
    assert client.post(f"/api/session/{sid}/undo").json()["n_rows"] == len(df)
    assert advice(sid)["long"]


def test_una_encuesta_normal_no_es_formato_largo():
    assert longform.detect_long(pd.read_csv(SAMPLES_DIR / "vineta_anuncio.csv"), {}) is None
    assert longform.detect_long(several_experiments(), {}) is None


def test_formato_largo_deja_fuera_lo_que_repite_otras_columnas():
    _, df = long_cafe()
    df["marca_y_envase"] = df["marca"] + " / " + df["envase"]
    df["grupo_marca"] = df["marca"].map({v: i // 2 for i, v in enumerate(sorted(df["marca"].unique()))})
    spec = longform.detect_long(df, {})
    assert spec["attributes"] == ["marca", "origen", "envase", "precio"]
    assert spec["left_out"] == ["marca_y_envase", "grupo_marca"]
