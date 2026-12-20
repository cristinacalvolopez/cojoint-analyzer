"""Explorar variables y comparar efectos entre grupos."""
import io

import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm
from fastapi.testclient import TestClient
from scipy import stats

from app import explore
from app.main import SAMPLES_DIR, app
from tests.test_propuestas import upload

client = TestClient(app)


@pytest.fixture(scope="module")
def data():
    rng = np.random.default_rng(7)
    n = 500
    zona = rng.choice(["Norte", "Sur", "Este"], n)
    df = pd.DataFrame({"id": range(n), "zona": zona, "edad": rng.integers(18, 80, n), "peso": rng.uniform(.4, 1.8, n)})
    df["nota"] = np.clip(np.round(5 + (zona == "Sur") + rng.normal(0, 2, n)), 0, 10)
    df["compra"] = np.where(rng.random(n) < .4 + .2 * (zona == "Sur"), "Sí", "No")
    df["comentario"] = ["" if i % 3 else f"texto {i}" for i in range(n)]
    for i in (1, 2, 3):
        df[f"uso_{i}"] = rng.choice([0, 1], n)
    return df


def ask(sid, *columns, **kw):
    r = client.post(f"/api/explore/{sid}", json={"columns": list(columns), **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_una_variable_numerica(data):
    r = ask(upload(data), "edad")["numbers"]
    assert r["mean"] == pytest.approx(data.edad.mean()) and r["sd"] == pytest.approx(data.edad.std())
    assert r["median"] == data.edad.median()
    assert sum(b["n"] for b in r["histogram"]) == len(data) and sum(b["pct"] for b in r["histogram"]) == pytest.approx(100)


def test_una_variable_con_categorias_y_peso(data):
    sid = upload(data)
    rows = {x["value"]: x for x in ask(sid, "zona", weight_column="peso")["frequencies"]["rows"]}
    assert rows["Sur"]["n"] == (data.zona == "Sur").sum()
    assert rows["Sur"]["pct"] == pytest.approx(100 * data.peso[data.zona == "Sur"].sum() / data.peso.sum())


def test_el_texto_vacio_es_un_hueco(data):
    sid = upload(data)
    assert ask(sid, "comentario")["n"] == (data.comentario != "").sum()


def test_filtro(data):
    assert ask(upload(data), "edad", sample_filter={"column": "zona", "values": ["Sur"]})["n"] == (data.zona == "Sur").sum()


def test_medias_por_grupo_con_errores_robustos(data):
    r = ask(upload(data), "nota", by="zona", weight_column="peso")
    assert r["mode"] == "means"
    X = sm.add_constant(pd.get_dummies(data.zona).iloc[:, 1:].astype(float))
    fit = sm.WLS(data.nota, X, weights=data.peso).fit(cov_type="HC1", use_t=True)
    assert r["test"]["p_value"] == pytest.approx(float(fit.f_test(np.eye(3)[1:]).pvalue), rel=1e-6)
    sur = data[data.zona == "Sur"]
    assert next(g for g in r["groups"] if g["value"] == "Sur")["mean"] == pytest.approx(np.average(sur.nota, weights=sur.peso))


def test_un_grupo_con_un_caso_no_decide_la_prueba(data):
    df = data.copy()
    df.loc[0, ["zona", "nota"]] = ["Isla", 10]
    r = ask(upload(df), "nota", by="zona")
    assert r["test"]["few_cases"] and len(r["groups"]) == 4
    assert r["test"]["p_value"] == pytest.approx(ask(upload(df.iloc[1:]), "nota", by="zona")["test"]["p_value"])


def test_dos_categorias_es_la_ji_cuadrado_de_siempre(data):
    r = ask(upload(data), "compra", by="zona")
    chi2 = stats.chi2_contingency(pd.crosstab(data.compra, data.zona), correction=False)
    assert r["mode"] == "table" and r["test"]["p_value"] == pytest.approx(chi2.pvalue, rel=1e-6)


def test_la_correccion_de_rao_scott_coincide_sin_diseno_y_controla_el_error(data):
    """Con pesos casi iguales da (casi) la ji cuadrado; con filas repetidas por
    persona el contraste clásico rechazaría de más, y este no."""
    a, b = data.uso_1, data.zona  # sin relación entre ellas
    person = pd.Series(range(len(data)))
    plain = explore._independence(a, b, pd.Series(1.0, index=a.index), person)["p_value"]
    near = explore._independence(a, b, 1 + pd.Series(np.linspace(0, 1e-3, len(a))), person)["p_value"]
    assert near == pytest.approx(plain, abs=.005)

    rng = np.random.default_rng(0)
    reject, classic = 0, 0
    for _ in range(300):
        x, y = np.repeat(rng.integers(0, 3, 120), 4), np.repeat(rng.integers(0, 2, 120), 4)
        who = pd.Series(np.repeat(np.arange(120), 4))
        reject += explore._independence(pd.Series(x), pd.Series(y), pd.Series(1.0, index=who.index), who)["p_value"] < .05
        classic += stats.chi2_contingency(pd.crosstab(x, y), correction=False).pvalue < .05
    assert reject / 300 < .09 < .3 < classic / 300


def test_dos_numeros(data):
    r = ask(upload(data), "nota", by="edad")
    assert r["mode"] == "numbers" and r["r"] == pytest.approx(data.nota.corr(data.edad)) and len(r["groups"]) == 5


def test_se_da_la_vuelta_si_se_entiende_mejor(data):
    r = ask(upload(data), "compra", by="edad")
    assert r["swapped"] and r["column"] == "edad" and r["by"] == "compra"


def test_respuesta_multiple(data):
    r = ask(upload(data), "uso_1", "uso_2", "uso_3", by="zona")
    assert r["type"] == "multi" and {x["column"]: x["n"] for x in r["overall"]}["uso_2"] == data.uso_2.sum()
    assert set(r["by_group"]) == {"Norte", "Sur", "Este"}


def test_resumen_en_excel(data):
    sid = upload(data)
    book = pd.read_excel(io.BytesIO(client.get(f"/api/explore/{sid}/summary").content), sheet_name=None)
    assert list(book["Variables"]["Variable"]) == list(data.columns)
    assert book["Variables"].set_index("Variable").loc["edad", "Media"] == pytest.approx(data.edad.mean())
    assert set(book["Frecuencias"].loc[book["Frecuencias"].Variable == "zona", "Respuesta"]) == {"Norte", "Sur", "Este"}


def test_errores_claros(data):
    sid = upload(data)
    assert "No existe" in client.post(f"/api/explore/{sid}", json={"columns": ["nada"]}).json()["detail"]
    assert "demasiadas" in client.post(f"/api/explore/{sid}", json={"columns": ["zona"], "by": "comentario"}).json()["detail"]


# ---------- Comparar grupos ----------


def experiment(name):
    sid = client.post("/api/upload", files={"file": (name, (SAMPLES_DIR / name).read_bytes())}).json()["session_id"]
    return sid, client.post(f"/api/session/{sid}/accept", json={"ids": ["p0"]}).json()["created"][0]["id"]


def groups(sid, eid, **body):
    return client.post(f"/api/groups/{sid}/{eid}", json=body)


def test_grupos_en_una_vineta_frente_al_modelo_con_interacciones():
    sid, eid = experiment("vineta_anuncio.csv")
    df = pd.read_csv(SAMPLES_DIR / "vineta_anuncio.csv")
    column = next(c for c in df if c not in ("id", "peso", "mensaje", "imagen", "envio", "interes") and df[c].nunique() == 2)
    r = groups(sid, eid, column=column).json()
    assert len(r["results"]) == 2 and not r["skipped"]
    # Cada grupo: el mismo resultado que el modelo hecho a mano sobre sus filas.
    use = df.dropna(subset=["interes", "mensaje", "imagen", "envio", "peso"])
    levels = r["results"][0]["baselines"]
    X = pd.concat([pd.get_dummies(use[a]).drop(columns=levels[a]).add_prefix(f"{a}|") for a in levels], axis=1).astype(float)
    for res in r["results"]:
        here = use[column].astype(str) == res["group"]
        fit = sm.WLS(use.interes[here], sm.add_constant(X[here]), weights=use.peso[here]).fit(cov_type="HC1")
        for c in res["coefficients"]:
            assert c["estimate"] == pytest.approx(fit.params[f"{c['attribute']}|{c['level']}"], abs=1e-9)
            assert c["std_err"] == pytest.approx(fit.bse[f"{c['attribute']}|{c['level']}"], rel=1e-9)
    # Contraste: equivale a las interacciones del modelo conjunto (HC0 frente a HC1 por grupo: casi igual).
    g = (use[column].astype(str) == r["results"][1]["group"]).astype(float)
    Z = pd.concat([X, g.rename("g"), X.mul(g, axis=0).add_suffix(":g")], axis=1)
    fit = sm.WLS(use.interes, sm.add_constant(Z), weights=use.peso).fit(cov_type="HC1")
    for t in r["test"]:
        inter = [i for i, n in enumerate(fit.params.index) if n.startswith(f"{t['attribute']}|") and n.endswith(":g")]
        p = float(fit.wald_test(np.eye(len(fit.params))[inter], scalar=True, use_f=False).pvalue)
        assert t["p_value"] == pytest.approx(p, abs=.01)


@pytest.mark.parametrize("method", ["ols", "clogit"])
def test_grupos_en_una_eleccion_con_edad_en_tramos(method):
    sid, eid = experiment("eleccion_cafe.csv")
    r = groups(sid, eid, column="edad", method=method).json()
    assert len(r["results"]) == 3 and " a " in r["results"][0]["group"]
    assert sum(x["n_respondents"] for x in r["results"]) == 400
    assert {t["attribute"] for t in r["test"]} == {"marca", "origen", "envase", "precio"}
    assert all(0 <= t["p_value"] <= 1 for t in r["test"])


def test_el_contraste_no_depende_de_la_referencia():
    sid, eid = experiment("eleccion_cafe.csv")
    a = groups(sid, eid, column="edad").json()
    last = {x["attribute"]: x["level"] for x in a["results"][0]["coefficients"]}
    b = groups(sid, eid, column="edad", baselines=last).json()
    for x, y in zip(a["test"], b["test"]):
        assert x["p_value"] == pytest.approx(y["p_value"], rel=1e-6)


def test_grupos_que_no_sirven():
    sid, eid = experiment("vineta_anuncio.csv")
    assert groups(sid, eid, column="mensaje").status_code == 400
    assert "respuestas distintas" in groups(sid, eid, column="id").json().get("detail", "respuestas distintas")
