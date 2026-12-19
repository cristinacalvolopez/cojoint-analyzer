"""Peso muestral, atributos numéricos, libro de códigos, variables de otro
archivo, preguntas de texto y detección del cruce con el diseño.

Todos los datos son inventados."""
import io
import json

import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm
from fastapi.testclient import TestClient
from statsmodels.discrete.conditional_models import ConditionalLogit

from app import codebook, merge
from app.amce import run_clogit_amce, run_ols_amce
from app.crosstab import build_crosstab
from app.design_join import (
    find_respondent_column, missing_key_columns, suggest_choice_columns, suggest_join_key_columns, suggest_value_map,
    validate_external_design_config,
)
from app.levels import apply_levels, grouped, read_number
from app.main import app
from app.mapping import looks_like_missing_value
from app.schema import ExternalDesignMappingConfig, VignetteAttributeMapping, VignetteMappingConfig
from app.vignette import TextOutcome, outcome_numbers, run_vignette_ols
from app.weights import read_weights


@pytest.fixture
def client():
    return TestClient(app)


def choice_data(n_people=150, tasks=4, profiles=3, seed=0):
    rng = np.random.default_rng(seed)
    n_sets = n_people * tasks
    df = pd.DataFrame({
        "respondent_id": np.repeat(np.arange(n_people), tasks * profiles),
        "choice_set": np.repeat(np.arange(n_sets), profiles),
        "profile": np.tile(np.arange(profiles), n_sets),
        "marca": rng.choice(["alfa", "beta", "gamma"], n_sets * profiles),
        "precio": rng.integers(500, 90_000, n_sets * profiles).astype(float),
    })
    utility = 0.7 * (df["marca"] == "beta") - df["precio"] / 40_000 + rng.gumbel(size=len(df))
    df["chosen"] = (utility == utility.groupby(df["choice_set"]).transform("max")).astype(float)
    df["weight"] = np.repeat(rng.uniform(0.3, 3, n_people), tasks * profiles)
    return df


# ---------- Leer números ----------
@pytest.mark.parametrize("text, number", [
    ("30", 30), ("30.0", 30), ("30 años", 30), ("10 Muy buena", 10), ("1,5 km", 1.5), ("1.200 €", 1200), ("1.234.567", 1234567),
    ("1.234,5 €", 1234.5), ("-3", -3), ("1 - Nada", 1), ("18-24", None), ("18 a 24 años", None), ("18–24", None), ("Nunca", None), ("", None), ("inf", None),
])
def test_read_number(text, number):
    assert read_number(text) == number


def test_continuo_usa_el_numero_de_la_etiqueta():
    a = VignetteAttributeMapping(name="edad", column="edad", continuous=True, level_labels={"1": "30 años", "2": "45 años"})
    assert apply_levels(pd.Series([1, 2, np.nan]), a).tolist()[:2] == [30, 45]


def test_tramos_para_descriptivos():
    out = grouped(pd.Series(np.arange(100.0)))
    assert list(out.cat.categories) == ["0 a 19", "20 a 39", "40 a 59", "60 a 79", "80 a 99"]
    few = pd.Series([1.0, 2.0, 2.0])
    assert grouped(few) is few


# ---------- Estimación ----------
def test_logit_condicional_coincide_con_statsmodels():
    df = choice_data().drop(columns="weight")
    result = run_clogit_amce(df, ["marca", "precio"], continuous={"precio": 1000})
    X = pd.DataFrame({"beta": df["marca"] == "beta", "gamma": df["marca"] == "gamma", "precio": df["precio"] / 1000}).astype(float)
    ref = ConditionalLogit(df["chosen"], X, groups=df["choice_set"]).fit(method="newton", disp=0)
    assert [c["estimate"] for c in result["coefficients"]] == pytest.approx(list(ref.params), abs=1e-6)
    assert result["log_likelihood"] == pytest.approx(ref.llf, abs=1e-6)


def test_logit_condicional_avisa_si_no_hay_solucion():
    df = choice_data(40)
    df["marca"] = np.where(df["chosen"] == 1, "siempre", "nunca")
    with pytest.raises(ValueError, match="no tiene solución"):
        run_clogit_amce(df, ["marca"])


def test_ols_ponderado_y_continuo():
    df = choice_data()
    result = run_ols_amce(df, ["marca", "precio"], continuous={"precio": 10_000})
    X = sm.add_constant(pd.DataFrame({"beta": df["marca"] == "beta", "gamma": df["marca"] == "gamma", "precio": df["precio"] / 10_000}).astype(float))
    ref = sm.WLS(df["chosen"], X, weights=df["weight"]).fit(cov_type="cluster", cov_kwds={"groups": df["respondent_id"]})
    assert [c["estimate"] for c in result["coefficients"]] == pytest.approx(list(ref.params[1:]))
    assert [c["std_err"] for c in result["coefficients"]] == pytest.approx(list(ref.bse[1:]))
    assert result["coefficients"][2]["level"] == "por cada 10000 más"
    assert result["weight"]["n_effective"] < result["n_respondents"]


def test_pesos_iguales_no_cambian_nada_y_peso_cero_excluye():
    df = choice_data()
    for run in (run_ols_amce, run_clogit_amce):
        plain = run(df.drop(columns="weight"), ["marca"])
        same = run(df.assign(weight=7.0), ["marca"])
        assert [c["std_err"] for c in same["coefficients"]] == pytest.approx([c["std_err"] for c in plain["coefficients"]])
        half = run(df.assign(weight=(df["respondent_id"] < 75).astype(float)), ["marca"])
        only = run(df[df["respondent_id"] < 75].drop(columns="weight"), ["marca"])
        assert half["coefficients"][0]["estimate"] == pytest.approx(only["coefficients"][0]["estimate"])
        assert half["n_respondents"] == 75


@pytest.mark.parametrize("values, message", [
    ([1, -1, 2], "negativos"), (["a", "b", "1"], "no son números"), ([0, 0, None], "mayor que cero"),
])
def test_peso_no_valido(values, message):
    with pytest.raises(ValueError, match=message):
        read_weights(pd.DataFrame({"p": values}), "p")


def test_peso_con_coma_decimal():
    assert read_weights(pd.DataFrame({"p": ["0,95", "1,10", None]}), "p").tolist()[:2] == [0.95, 1.10]


def test_tabla_ponderada():
    df = pd.DataFrame({"y": [0, 10, 0, 10], "g": ["a", "a", "b", "b"], "w": [1, 3, 1, 1]})
    t = build_crosstab(df, "y", "y", "g", "g", "w")
    assert t["percentages"]["10"] == {"a": 75, "b": 50}
    assert t["counts"]["10"] == {"a": 1, "b": 1}
    assert t["numeric_summary"]["a"]["mean"] == 7.5
    plain = build_crosstab(df, "y", "y", "g", "g")["numeric_summary"]["__total__"]
    assert (plain["mean"], plain["median"], plain["sd"]) == (5, 5, pytest.approx(df["y"].std()))


# ---------- Preguntas con respuesta de texto ----------
def test_respuesta_de_dos_opciones_se_lee_como_si_no():
    numbers, coding = outcome_numbers(pd.Series(["Sí", "No", "NS/NC", None]))
    assert numbers.tolist()[:2] == [1, 0] and numbers.isna().tolist()[2:] == [True, True]
    assert coding["positive"] == "Sí"


def test_respuesta_ordenada_necesita_confirmacion():
    s = pd.Series(pd.Categorical(["Mucho", "Nada", "Poco"], ["Nada", "Poco", "Mucho"], ordered=True))
    with pytest.raises(TextOutcome) as e:
        outcome_numbers(s)
    assert e.value.levels == ["Nada", "Poco", "Mucho"]
    assert outcome_numbers(s, ordinal=True)[0].tolist() == [3, 1, 2]


@pytest.mark.parametrize("text, missing", [
    ("No lo sé / Prefiero no contestar", True), ("No sabe, no contesta", True), ("NS/NC", True), ("Prefiero no contestar", True),
    ("No", False), ("Sí / No", False), ("No estoy de acuerdo", False), ("/", False), ("Norte", False),
])
def test_reconoce_la_no_respuesta(text, missing):
    assert looks_like_missing_value(text) is missing


def test_la_no_respuesta_no_puntua():
    levels = ["Nada", "Poco", "Mucho", "No lo sé / Prefiero no contestar"]
    s = pd.Series(pd.Categorical(levels, levels, ordered=True))
    numbers, coding = outcome_numbers(s, ordinal=True)
    assert numbers.tolist()[:3] == [1, 2, 3] and np.isnan(numbers[3])
    assert coding["levels"] == levels[:3]


def test_respuesta_sin_orden_no_se_ofrece():
    with pytest.raises(TextOutcome) as e:
        outcome_numbers(pd.Series(["rojo", "verde", "azul"]))
    assert e.value.levels == []


def test_vineta_ponderada():
    rng = np.random.default_rng(1)
    df = pd.DataFrame({"a": rng.choice(["x", "y"], 300), "y": rng.normal(size=300), "w": rng.uniform(0.2, 4, 300)})
    config = VignetteMappingConfig(outcome_column="y", weight_column="w", attributes=[VignetteAttributeMapping(name="a", column="a")])
    ref = sm.WLS(df["y"], sm.add_constant((df["a"] == "y").astype(float)), weights=df["w"]).fit(cov_type="HC1")
    c = run_vignette_ols(df, config)["coefficients"][0]
    assert (c["estimate"], c["std_err"]) == (pytest.approx(ref.params["a"]), pytest.approx(ref.bse["a"]))


# ---------- Detección del cruce ----------
@pytest.fixture
def design():
    rng = np.random.default_rng(3)
    return pd.DataFrame([
        {"Bloque": b, "t": t, "p": p, "edad": int(rng.choice([30, 40, 50])), "color": rng.choice(["rojo", "azul", "verde"])}
        for b in range(1, 9) for t in (1, 2, 3) for p in (1, 2)])


def test_clave_con_otro_nombre(design):
    resp = pd.DataFrame({"BLOQUE_ASIGNADO": [f"Bloque {b}" for b in range(1, 9)] * 3})
    assert suggest_join_key_columns(design, resp, ["Bloque", "edad", "color"], "t", "p") == ["Bloque"]
    assert find_respondent_column(design, "Bloque", resp) == "BLOQUE_ASIGNADO"


def test_atributo_con_el_mismo_nombre_que_una_respuesta_no_es_clave(design):
    """La edad del perfil y la de la persona entrevistada pueden llamarse igual."""
    resp = pd.DataFrame({"Bloque": list(range(1, 9)) * 3, "edad": np.arange(24) + 18})
    assert suggest_join_key_columns(design, resp, ["Bloque", "edad", "color"], "t", "p") == ["Bloque"]


def test_clave_necesaria_sin_pareja_por_nombre(design):
    resp = pd.DataFrame({"x9": list(range(1, 9)) * 3, "otra": ["a"] * 24})
    assert missing_key_columns(design, [], "t", "p") == ["Bloque"]
    assert suggest_join_key_columns(design, resp, ["Bloque", "edad", "color"], "t", "p") == ["Bloque"]
    assert find_respondent_column(design, "Bloque", resp) is None
    assert find_respondent_column(design, "Bloque", resp, by_value=True) == "x9"


def test_valores_parecidos_se_emparejan_solo_si_no_hay_duda():
    resp = pd.DataFrame({"zona": ["Región Norteña", "Centro", "Isla Larga", "Isla Corta"]})
    value_map, default = suggest_value_map(resp, "zona", ["Zona norteño", "CENTRO", "Islas", "Resto"])
    assert value_map == {"Región Norteña": "Zona norteño", "Centro": "CENTRO"}
    assert default == "Resto"


def test_familia_de_eleccion_por_sus_respuestas():
    resp = pd.DataFrame({f"{f}{i}": v for i in (1, 2) for f, v in
                         {"P": ["Opción A", "Opción B", "NS/NC"], "nota_": [3, 7, 9], "marca_": ["Sí", "No", "No"]}.items()})
    assert suggest_choice_columns(resp, ["1", "2"], ["A", "B"]) == {"1": "P1", "2": "P2"}
    assert suggest_choice_columns(resp, ["1", "2"]) == {}


def test_aviso_si_el_valor_por_defecto_esconde_una_mala_pareja():
    design = pd.DataFrame([{"zona": z, "t": 1, "p": p, "c": c} for z in ("Costa", "Resto") for p, c in ((1, "x"), (2, "y"))])
    resp = pd.DataFrame({"zona": ["Litoral", "Interior"], "q": ["1", "2"]})
    config = ExternalDesignMappingConfig(
        tasks=["1"], profiles=["1", "2"], design_task_column="t", design_profile_column="p", choice_columns={"1": "q"},
        choice_value_map={"1": "1", "2": "2"}, attributes=[{"name": "c", "design_column": "c"}],
        join_keys=[{"design_column": "zona", "respondent_column": "zona", "value_map": {}, "default_design_value": "Resto"}])
    issue = next(i for i in validate_external_design_config(resp, design, config) if "«Costa»" in i["text"])
    assert issue["severity"] == "warning" and "Litoral" in issue["text"]


# ---------- Libro de códigos y variables de otro archivo ----------
def excel(rows) -> bytes:
    buf = io.BytesIO()
    pd.DataFrame(rows).to_excel(buf, index=False, header=False)
    return buf.getvalue()


@pytest.mark.parametrize("rows", [
    [["Atributo", "Código", "Etiqueta"], ["Color", 1, "Rojo"], ["Color", 2, "Azul"], ["Forma", 1, "Redonda"], ["Forma", 2, "Plana"]],
    [["Atributo", "Código", "Etiqueta"], ["Color", 1, "Rojo"], [None, 2, "Azul"], ["Forma", 1, "Redonda"], [None, 2, "Plana"]],
    [["Guía"], [None], [1, "Color"], [None, None, 1, "Rojo"], [None, None, 2, "Azul"], [None], [2, "Forma"], [None, None, 1, "Redonda"], [None, None, 2, "Plana"]],
    [["Color", 1, "Rojo"], [None, 2, "Azul"], ["Forma", 1, "Redonda"], [None, 2, "Plana"]],
    [["Color"], [1, "Rojo"], [2, "Azul"], [None], ["Forma"], [1, "Redonda"], [2, "Plana"]],
])
def test_libro_de_codigos_en_varios_formatos(rows):
    blocks = codebook.parse("libro.xlsx", excel(rows))
    assert [(b["title"], b["labels"]) for b in blocks] == [("Color", {"1": "Rojo", "2": "Azul"}), ("Forma", {"1": "Redonda", "2": "Plana"})]


def test_libro_de_codigos_csv():
    blocks = codebook.parse("l.csv", "variable;valor;etiqueta\nColor;1;Rojo\nColor;2;Azul\n".encode())
    assert blocks[0]["labels"] == {"1": "Rojo", "2": "Azul"}


def test_libro_se_empareja_por_nombre_o_por_numero():
    blocks = [{"title": "Forma", "number": "1", "labels": {"1": "a", "2": "b"}}, {"title": "Color", "number": "2", "labels": {"1": "a"}}]
    values = ["1", "2"]
    by_number = codebook.match(blocks, [{"name": "x1", "label": "x1", "values": values}, {"name": "x2", "label": "x2", "values": values}])
    assert [b["attribute"] for b in by_number] == ["x1", "x2"]
    by_name = codebook.match(blocks, [{"name": "x1", "label": "COLOR", "values": ["1"]}, {"name": "x9", "label": "x9", "values": ["7"]}])
    assert [b["attribute"] for b in by_name] == [None, "x1"]


def test_otro_archivo_con_personas_repetidas():
    with pytest.raises(ValueError, match="se repite"):
        merge.values_by_key(pd.DataFrame({"id": [1, 1], "w": [0.5, 0.7]}), "id", "w")


# ---------- API completa ----------
def csv(df) -> bytes:
    return df.to_csv(index=False).encode()


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def test_flujo_completo_con_peso_de_otro_archivo(client, design):
    rng = np.random.default_rng(4)
    n = 160
    blocks = rng.integers(1, 9, n)
    resp = pd.DataFrame({"persona": [f"p{i}" for i in range(n)], "VERSION_BLOQUE": [f"Bloque {b}" for b in blocks],
                         **{f"E{t}": rng.choice(["Opción 1", "Opción 2"], n) for t in (1, 2, 3)}})
    sid = ok(client.post("/api/upload", files={"file": ("r.csv", csv(resp))}))["session_id"]
    weights = pd.DataFrame({"cod": resp["persona"][::-1], "pond": rng.uniform(0.5, 2, n)})
    seen = ok(client.post(f"/api/columns/{sid}/other-file", files={"file": ("w.csv", csv(weights))}))
    assert (seen["key_here"], seen["key_there"]) == ("persona", "cod")
    added = ok(client.post(f"/api/columns/{sid}/add", files={"file": ("w.csv", csv(weights))},
                           data={"key_here": "persona", "key_there": "cod", "columns": json.dumps(["pond"])}))
    assert (added["added"], added["n_matched"]) == (["pond"], n)

    eid = ok(client.post(f"/api/experiments/{sid}", json={"name": "E", "kind": "conjoint_design"}))["id"]
    up = ok(client.post(f"/api/design/{sid}/{eid}/upload", files={"file": ("d.csv", csv(design.rename(columns={"t": "Tarea", "p": "Perfil"})))}))
    s = ok(client.get(f"/api/design/{sid}/{eid}/suggest", params={"task_column": up["design_task_column"], "profile_column": up["design_profile_column"]}))
    config = {
        "respondent_id": "persona", "weight_column": "pond", "tasks": s["tasks"], "profiles": s["profiles"],
        "design_task_column": up["design_task_column"], "design_profile_column": up["design_profile_column"],
        "choice_columns": s["choice_columns"], "choice_value_map": s["choice_value_map"],
        "join_keys": [{k: j[k] for k in ("design_column", "respondent_column", "value_map", "default_design_value")} for j in s["join_key_candidates"]],
        "attributes": [{"name": c, "design_column": c} for c in ("edad", "color")],
    }
    # Sin la clave, el diseño se contradice: no se deja seguir y se dice cuál falta.
    r = client.post(f"/api/design/{sid}/{eid}/apply", json={**config, "join_keys": []})
    assert r.status_code == 400 and "«Bloque»" in r.json()["detail"]
    ok(client.post(f"/api/design/{sid}/{eid}/apply", json=config))

    level = {"name": "edad", "label": "Edad", "continuous": True, "unit": 10}
    ok(client.post(f"/api/experiments/{sid}/{eid}/levels", json=level))
    for method in ("ols", "clogit"):
        result = ok(client.post(f"/api/amce/{sid}/{eid}", json={"method": method}))
        slope = result["coefficients"][0]
        assert (slope["continuous"], slope["level"], slope["baseline"]) == (True, "por cada 10 más", None)
        assert result["weight"]["label"] == "pond"
        assert not any(row["is_baseline"] for row in result["plot_rows"] if row["attribute"] == "edad")
    assert ok(client.get(f"/api/amce/{sid}/{eid}/crosstab"))["tables"][0]["weighted"] is True

    # Un atributo de texto no se puede tratar como número, y el intento no deja rastro.
    before = len(ok(client.get(f"/api/session/{sid}"))["history"])
    r = client.post(f"/api/experiments/{sid}/{eid}/levels", json={"name": "color", "continuous": True})
    assert r.status_code == 400 and "tratar como número" in r.json()["detail"]
    assert len(ok(client.get(f"/api/session/{sid}"))["history"]) == before

    # El proyecto recupera el peso; la configuración suelta no lleva datos.
    assert "added_columns" not in ok(client.get(f"/api/session/{sid}/config"))
    project = client.get(f"/api/session/{sid}/project").content
    again = ok(client.post("/api/project/open", files={"file": ("x.cojoint", project)}))
    assert again["report"]["failed"] == []
    repeated = ok(client.post(f"/api/amce/{again['session_id']}/{again['experiments'][0]['id']}", json={"method": "clogit"}))
    assert repeated["coefficients"][0]["estimate"] == pytest.approx(result["coefficients"][0]["estimate"])


def test_vineta_de_texto_y_libro_de_codigos(client):
    rng = np.random.default_rng(6)
    df = pd.DataFrame({"cond": rng.integers(1, 3, 120), "compra": rng.choice(["Sí", "No"], 120), "nota": rng.integers(0, 11, 120)})
    sid = ok(client.post("/api/upload", files={"file": ("r.csv", csv(df))}))["session_id"]
    eid = ok(client.post(f"/api/experiments/{sid}", json={"name": "V", "kind": "vignette"}))["id"]
    bad = {"weight_column": "compra", "attributes": [{"name": "cond", "column": "cond"}]}
    assert client.post(f"/api/vignette/{sid}/{eid}/apply", json=bad).status_code == 400
    ok(client.post(f"/api/vignette/{sid}/{eid}/apply", json={"attributes": [{"name": "cond", "column": "cond"}]}))
    book = excel([["Cond"], [1, "Control"], [2, "Anuncio"]])
    read = ok(client.post(f"/api/experiments/{sid}/{eid}/codebook/read", files={"file": ("l.xlsx", book)}))
    assert read["blocks"][0]["attribute"] == "cond"
    ok(client.post(f"/api/experiments/{sid}/{eid}/codebook/apply", json={"labels": {"cond": read["blocks"][0]["labels"]}, "names": {"cond": "Condición"}}))
    out = ok(client.post(f"/api/vignette/{sid}/{eid}/battery", json={"outcome_columns": ["compra", "nota"]}))
    share, scale = out["results"]
    assert (share["scale"], share["outcome_coding"]["positive"], scale["scale"]) == ("share", "Sí", "outcome")
    c = share["coefficients"][0]
    yes = df["compra"] == "Sí"
    assert c["estimate"] == pytest.approx(yes[df["cond"] == 2].mean() - yes[df["cond"] == 1].mean())
    assert (c["attribute_label"], c["level"], c["baseline"]) == ("Condición", "Anuncio", "Control")
