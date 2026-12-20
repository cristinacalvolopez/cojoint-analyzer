"""Los datos de ejemplo: se abren, se reconocen solos y dan los efectos con que se inventaron."""
import runpy
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.samples import SAMPLES

FOLDER = Path(__file__).resolve().parent.parent / "sample_data"


@pytest.fixture
def client():
    return TestClient(app)


def _open(client, kind):
    r = client.post(f"/api/sample/{kind}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert [e["kind"] for e in body["experiments"]] == [kind]
    assert body["history"] == []
    return body["session_id"], body["experiments"][0]["id"]


def _effects(result):
    return {(c["attribute"], c["level"]): c for c in result["coefficients"]}


def test_los_archivos_son_los_que_crea_el_generador(tmp_path):
    for filename, df in runpy.run_path(str(FOLDER / "generate_samples.py"))["build"]().items():
        df.to_csv(tmp_path / filename, index=False, encoding="utf-8-sig", lineterminator="\n")
        assert (tmp_path / filename).read_bytes() == (FOLDER / filename).read_bytes()


@pytest.mark.parametrize("kind", ["conjoint", "conjoint_design"])
@pytest.mark.parametrize("method", ["ols", "clogit"])
def test_ejemplo_de_eleccion(client, kind, method):
    sid, eid = _open(client, kind)
    r = client.post(f"/api/amce/{sid}/{eid}", json={"method": method})
    assert r.status_code == 200, r.text
    effects = _effects(r.json())
    expected = {"conjoint": {("marca", "Cumbre"): 1, ("envase", "Cápsulas"): -1},
                "conjoint_design": {("Duración", "4 horas"): -1, ("Precio", "60 €"): -1}}[kind]
    for key, sign in expected.items():
        assert effects[key]["estimate"] * sign > 0 and effects[key]["p_value"] < 0.01


def test_ejemplo_de_vineta(client):
    sid, eid = _open(client, "vignette")
    r = client.post(f"/api/vignette/{sid}/{eid}/estimate", json={})
    assert r.status_code == 200, r.text
    gratis = _effects(r.json())[("envio", "Gratis")]
    assert gratis["estimate"] > 0.5 and gratis["p_value"] < 0.01


def _upload(client, filename, url="/api/upload"):
    r = client.post(url, files={"file": (filename, (FOLDER / filename).read_bytes(), "text/csv")})
    assert r.status_code == 200, r.text
    return r.json()


def _create(client, sid, kind):
    return client.post(f"/api/experiments/{sid}", json={"name": "x", "kind": kind}).json()["id"]


def test_subido_a_mano_se_reconoce_igual_la_eleccion(client):
    sid = _upload(client, SAMPLES["conjoint"]["file"])["session_id"]
    s = client.get(f"/api/mapping/{sid}/{_create(client, sid, 'conjoint')}/suggest").json()
    expected = SAMPLES["conjoint"]["mapping"]
    assert s["tasks"] == expected["tasks"] and s["profiles"] == expected["profiles"]
    assert [a["name"] for a in s["attributes"]] == [a["name"] for a in expected["attributes"]]
    assert s["choice_columns"] == expected["choice_columns"]


def test_subido_a_mano_se_reconoce_igual_el_diseno(client):
    sample, expected = SAMPLES["conjoint_design"], SAMPLES["conjoint_design"]["mapping"]
    sid = _upload(client, sample["file"])["session_id"]
    eid = _create(client, sid, "conjoint_design")
    d = _upload(client, sample["design"], f"/api/design/{sid}/{eid}/upload")
    assert (d["design_task_column"], d["design_profile_column"]) == ("Tarea", "Perfil")
    s = client.get(f"/api/design/{sid}/{eid}/suggest", params={"task_column": "Tarea", "profile_column": "Perfil"}).json()
    assert s["choice_columns"] == expected["choice_columns"]
    assert s["choice_value_map"] == expected["choice_value_map"]
    (key,) = s["join_key_candidates"]
    assert (key["design_column"], key["respondent_column"], key["value_map"]) == tuple(
        expected["join_keys"][0][k] for k in ("design_column", "respondent_column", "value_map"))


def test_ejemplo_desconocido(client):
    assert client.post("/api/sample/otro").status_code == 404


def test_identificadores_unicos():
    for sample in SAMPLES.values():
        assert pd.read_csv(FOLDER / sample["file"])["id"].is_unique
