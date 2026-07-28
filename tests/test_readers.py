import pandas as pd

from app.readers import _fix_mojibake, _fix_mojibake_column, _fix_mojibake_dataframe


def test_fix_mojibake_repairs_double_encoded_utf8():
    """Regresión: los .dta con formato < 118 no declaran codificación y pandas
    asume latin-1 (`StataReader._set_encoding`), pero muchos ficheros
    contienen texto en UTF-8. "paÃ±o" es "paño" cuyos bytes UTF-8
    (0xC3 0xB1) se decodificaron como si fueran dos caracteres latin-1.
    """
    assert _fix_mojibake("paÃ±o") == "paño"
    assert _fix_mojibake("Envase reciclado de plÃ¡stico") == (
        "Envase reciclado de plástico"
    )
    assert _fix_mojibake("Cierre hermÃ©tico y fÃ¡cil") == "Cierre hermético y fácil"


def test_fix_mojibake_leaves_correctly_decoded_text_untouched():
    """Si el texto ya está bien (o no es "arreglable" reinterpretándolo como
    UTF-8), no debe tocarse: solo se corrige cuando el reintento de
    decodificación produce UTF-8 válido, la señal de que hubo doble
    decodificación.
    """
    assert _fix_mojibake("paño") == "paño"
    assert _fix_mojibake("Azul") == "Azul"
    assert _fix_mojibake("") == ""


def test_fix_mojibake_column_categorical():
    series = pd.Series(pd.Categorical(["paÃ±o", "Sin tapa", "paÃ±o"]))
    fixed = _fix_mojibake_column(series)
    assert list(fixed) == ["paño", "Sin tapa", "paño"]
    assert isinstance(fixed.dtype, pd.CategoricalDtype)


def test_fix_mojibake_column_object_dtype():
    series = pd.Series(["plÃ¡stico", None, "lÃ¡mina"], dtype=object)
    fixed = _fix_mojibake_column(series)
    assert fixed.tolist() == ["plástico", None, "lámina"]


def test_fix_mojibake_dataframe_only_touches_string_columns():
    df = pd.DataFrame({
        "texto": pd.Categorical(["paÃ±o", "Sin tapa"]),
        "edad": [40, 41],
    })
    fixed = _fix_mojibake_dataframe(df)
    assert list(fixed["texto"]) == ["paño", "Sin tapa"]
    assert fixed["edad"].tolist() == [40, 41]
