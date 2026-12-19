"""«Sobre tus datos»: explica cada resultado con sus propios valores.

Devuelve secciones `{"title", "items"}` en texto plano; `**así**` marca la
negrita. La interfaz decide cómo pintarlas.
"""


def num(value: float, digits: int = 1) -> str:
    text = f"{abs(value):,.{digits}f}".replace(",", "\0").replace(".", ",").replace("\0", ".")
    return f"−{text}" if value < 0 and text.strip("0,.") else text


def count(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def p_text(p: float) -> str:
    return "p < 0,001" if p < 0.001 else f"p = {num(p, 3)}"


def _sentence(c: dict, scale: str) -> str:
    label, level, base = c["attribute_label"], c["level"], c["baseline"]
    up = c["estimate"] > 0
    if c.get("continuous"):
        return _slope_sentence(c, scale)
    if scale == "probability":
        size = f"{num(abs(c['estimate']) * 100)} puntos"
        ci = f"IC 95%: {num(c['ci_low'] * 100)} a {num(c['ci_high'] * 100)}"
        verb = "aumenta" if up else "reduce"
        return f"**{label}: {level}** {verb} en **{size}** la probabilidad de que elijan el perfil, frente a «{base}» ({ci})."
    if scale == "logodds":
        odds = c["odds_ratio"]
        return (f"**{label}: {level}** multiplica por **{num(odds, 2)}** la razón de probabilidades (odds) de que elijan el "
                f"perfil, frente a «{base}» (coeficiente {num(c['estimate'], 2)}, {p_text(c['p_value'])}).")
    if scale == "share":
        return (f"Con **{label}: {level}** el porcentaje que responde «{c['positive']}» {'sube' if up else 'baja'} "
                f"**{num(abs(c['estimate']) * 100)} puntos**, frente a «{base}» (IC 95%: {num(c['ci_low'] * 100)} a {num(c['ci_high'] * 100)}).")
    verb = "sube" if up else "baja"
    return (f"Con **{label}: {level}** el resultado {verb} **{num(abs(c['estimate']), 2)} puntos** de media, frente a «{base}» "
            f"(IC 95%: {num(c['ci_low'], 2)} a {num(c['ci_high'], 2)}).")


def _slope_sentence(c: dict, scale: str) -> str:
    """Atributo continuo: cuánto cambia el resultado con cada salto."""
    unit = c["unit"]
    step = "cada unidad más" if unit == 1 else f"cada {f'{unit:.10g}'.replace('.', ',')} más"
    up = c["estimate"] > 0
    head = f"**{c['attribute_label']}**: {step}"
    if scale == "logodds":
        return (f"{head} multiplica por **{num(c['odds_ratio'], 2)}** la razón de probabilidades (odds) de que elijan el perfil "
                f"(coeficiente {num(c['estimate'], 2)}, {p_text(c['p_value'])}).")
    if scale == "outcome":
        return (f"{head} {'sube' if up else 'baja'} el resultado **{num(abs(c['estimate']), 2)} puntos** de media "
                f"(IC 95%: {num(c['ci_low'], 2)} a {num(c['ci_high'], 2)}).")
    target = "la probabilidad de que elijan el perfil" if scale == "probability" else f"el porcentaje que responde «{c['positive']}»"
    return (f"{head} {'sube' if up else 'baja'} **{num(abs(c['estimate']) * 100)} puntos** {target} "
            f"(IC 95%: {num(c['ci_low'] * 100)} a {num(c['ci_high'] * 100)}).")


def explain_effects(result: dict) -> list[dict]:
    scale = result["scale"]
    coding = result.get("outcome_coding")
    coefs = result["coefficients"]
    if scale == "share":
        coefs = [{**c, "positive": coding["positive"]} for c in coefs]
    slopes = any(c.get("continuous") for c in coefs)
    vignette = scale in ("outcome", "share")
    attrs = list(dict.fromkeys(c["attribute_label"] for c in coefs))
    strong = sorted((c for c in coefs if c["significant_at_05"]), key=lambda c: -abs(c["estimate"]))
    weak = [c for c in coefs if not c["significant_at_05"]]

    if vignette:
        general = (f"En conjunto, responde «{coding['positive']}» el {num(result['outcome_mean'] * 100)}%." if scale == "share"
                   else f"La media general es {num(result['outcome_mean'], 2)}.")
        what = [f"Cómo cambia «{result['outcome_label']}» según lo que se mostró: {', '.join(attrs)}.",
                f"Entran {count(result['n'])} valoraciones de {count(result['n_respondents'])} personas. {general}"]
        if coding and coding["kind"] == "ordinal":
            what.append("Las respuestas son texto y se han puntuado por su orden: "
                        + ", ".join(f"{i} = {v}" for i, v in enumerate(coding["levels"], start=1)) + ".")
    else:
        what = [f"Qué características hacen que un perfil salga elegido: {', '.join(attrs)}.",
                f"Entran {count(result['n_choice_sets'])} elecciones de {count(result['n_respondents'])} personas."]

    if result.get("weight"):
        what.append(f"Los resultados están **ponderados** con «{result['weight']['label']}». Los pesos dan más valor a unas personas que a otras: "
                    f"la precisión equivale a la de {count(round(result['weight']['n_effective']))} personas sin ponderar.")

    if strong:
        main = [_sentence(c, scale) for c in strong[:5]]
        if len(strong) > 5:
            main.append(f"Hay {len(strong) - 5} efectos significativos más en la tabla.")
    else:
        main = ["Ningún nivel se distingue con claridad de su referencia. No demuestra que no haya efecto: puede ser pequeño o faltar muestra."]
    if strong and weak:
        names = ", ".join(f"{c['attribute_label']}: {c['level']}" for c in weak[:6]) + (f" y {len(weak) - 6} más" if len(weak) > 6 else "")
        main.append(f"Sin diferencia clara con su referencia: {names}.")

    unit = {"probability": "puntos de probabilidad", "logodds": "log-odds", "outcome": "puntos de la escala del resultado",
            "share": "puntos porcentuales"}[scale]
    side = ("A la derecha del cero, el resultado sube; a la izquierda, baja." if vignette
            else "A la derecha del cero, favorece; a la izquierda, perjudica.")
    read = [f"Cada punto es un nivel y su posición, el efecto en {unit}. {side}",
            "La línea es el intervalo de confianza del 95%. Si toca el cero, el efecto no es estadísticamente significativo (punto hueco).",
            "El nivel de referencia está siempre en cero: todos los demás se comparan con él. Si lo cambias, cambian los números, no las diferencias entre niveles."]
    if slopes:
        read.append("Los atributos numéricos tienen un solo punto: lo que cambia el resultado con cada salto. Se supone que cada salto pesa lo mismo, "
                    "sea cual sea el punto de partida. Para comprobarlo, mira «Descriptivos» o vuelve a tratarlo por niveles.")

    if scale == "probability":
        numbers = ["El **AMCE** (efecto marginal medio) es el cambio medio en la probabilidad de ser elegido, promediando sobre los demás atributos.",
                   "Los errores están agrupados por persona, porque cada una responde a varias tareas."]
    elif scale == "logodds":
        numbers = ["Este método **no da el AMCE**: sus coeficientes son log-odds, no puntos de probabilidad. Sirven para comparar el sentido y el orden de los efectos.",
                   "La columna OR es la razón de odds: 1 es sin efecto, 2 es el doble y 0,5 la mitad."]
        numbers.append("Los errores están agrupados por persona, porque cada una responde a varias tareas.")
        if result.get("choice_sets_dropped"):
            numbers.append(f"Se han descartado {result['choice_sets_dropped']} elecciones incompletas.")
    else:
        numbers = ["Es el **AMCE** de la viñeta: el cambio medio en el resultado al pasar del nivel de referencia a otro, promediando sobre los demás atributos.",
                   "Los errores están agrupados por persona, porque hay personas con varias valoraciones." if result["clustered"]
                   else "Los errores son robustos (HC1): hay una valoración por persona."]
    if coding and coding["kind"] == "ordinal":
        numbers.append("Puntuar respuestas de texto supone que la distancia entre una y la siguiente es siempre la misma. Es una aproximación habitual, no un hecho.")
    if "r_squared" in result:
        numbers.append(f"R² = {num(result['r_squared'], 3)}: parte de la variación que explican los atributos. En estos experimentos suele ser baja y no invalida los efectos.")

    care = ["La lectura causal exige que los niveles se asignaran **al azar**.",
            "Con muchos niveles, alguno puede salir significativo por casualidad (aproximadamente 1 de cada 20)."]
    return [{"title": "Lo más importante", "items": main}, {"title": "Qué se analiza", "items": what},
            {"title": "Cómo leer el gráfico", "items": read}, {"title": "Qué significan los números", "items": numbers},
            {"title": "Ten en cuenta", "items": care}]


_WEIGHTED = "Los porcentajes y las medias están ponderados. Los números de casos son personas reales, sin ponderar."


def explain_choice_tables(tables: list[dict], n_profiles: int) -> list[dict]:
    gaps = []
    for t in tables:
        pct = t["percentages"].get("Elegido")
        if not pct or len(pct) < 2:
            continue
        hi, lo = max(pct, key=pct.get), min(pct, key=pct.get)
        gaps.append((pct[hi] - pct[lo], f"**{t['group_label']}**: los perfiles con «{hi}» se eligen el {num(pct[hi])}% de las veces; con «{lo}», el {num(pct[lo])}%."))
    gaps.sort(key=lambda g: -g[0])
    chance = 100 / n_profiles
    return [
        {"title": "Lo más importante", "items": [g[1] for g in gaps[:5]] or ["No hay diferencias que mostrar."]},
        {"title": "Cómo leer el gráfico", "items": [
            "Cada barra es el porcentaje de veces que se eligió un perfil con ese nivel.",
            f"La línea marca el {num(chance)}%: lo que saldría si se eligiera al azar entre {n_profiles} perfiles."]},
        {"title": "Ten en cuenta", "items": [
            "Es una descripción, sin prueba estadística. Para saber si una diferencia es fiable, mira «Efectos».",
            "Solo cuentan las tareas respondidas.", *([_WEIGHTED] if tables and tables[0]["weighted"] else [])]}]


def explain_vignette_tables(tables: list[dict]) -> list[dict]:
    main = []
    for t in tables:
        s = t.get("numeric_summary")
        if not s or len(t["group_levels"]) < 2:
            continue
        hi = max(t["group_levels"], key=lambda g: s[g]["mean"])
        lo = min(t["group_levels"], key=lambda g: s[g]["mean"])
        main.append(f"**{t['outcome_label']}** por {t['group_label']}: la media va de {num(s[lo]['mean'], 2)} («{lo}») a {num(s[hi]['mean'], 2)} («{hi}»).")
    return [
        {"title": "Lo más importante", "items": main[:6] or ["Compara los porcentajes de una misma fila entre columnas."]},
        {"title": "Cómo leer las tablas", "items": [
            "Cada columna es un grupo: lo que se mostró. Sus porcentajes suman 100%.",
            "Para ver si algo cambia, compara una misma fila entre columnas.",
            "Entre paréntesis, el número de casos."]},
        {"title": "Ten en cuenta", "items": ["Es una descripción, sin prueba estadística. Para saber si una diferencia es fiable, mira «Efectos».",
                                                  *([_WEIGHTED] if tables and tables[0]["weighted"] else [])]}]
