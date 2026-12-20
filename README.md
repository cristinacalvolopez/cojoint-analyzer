# Cojoint Analyzer

Aplicación web para analizar experimentos de elección entre perfiles
(conjoint) y de viñeta. Reconoce el diseño del fichero, lo enseña con un
ejemplo real, comprueba los datos y estima el AMCE de cada atributo, con
gráficos y tablas listos para publicar y una explicación con los valores
propios.

Un mismo fichero puede contener más de un experimento (p. ej. un conjoint de
elección y una o varias viñetas administradas a submuestras distintas de la
misma encuesta): la sesión no está limitada a un único mapeo, sino a una
colección de **experimentos**, cada uno con su propio tipo, su propio filtro de
submuestra opcional y su propio mapeo/resultado independientes. Cuando los
atributos de un conjoint de elección no están incrustados en el fichero de
respuestas sino en un fichero de diseño/plan de bloques aparte, un tercer
tipo de experimento (`conjoint_design`) permite subir ese fichero y cruzarlo.

Los datos se procesan en tu ordenador y no se envían a ningún servidor
externo. La sesión vive en memoria. Solo se usan ficheros temporales, que se
borran al momento, para leer y exportar `.sav` y `.dta`, porque la librería
que maneja esos formatos lo exige.

## Cómo se usa

Un solo menú lateral, con los pasos en orden:

1. **Datos**: al subir el fichero se analiza y se proponen los experimentos que
   contiene (puede haber varios), con su configuración, los motivos y los
   ficheros que faltan, si falta alguno. Cada propuesta se acepta, se corrige o
   se descarta; también se puede configurar todo a mano. Además:
   - **Variables**: buscar, crear una variable de dos categorías a partir de una
     escala y traer variables de otro archivo (por ejemplo, el peso).
   - **Explorar**: frecuencias, medias e histogramas de cualquier variable,
     cruces entre dos (con su contraste), respuesta múltiple, peso y filtro, y
     un resumen de todas las variables en Excel.
   - Si el fichero tiene una fila por perfil mostrado, lo convierte a una fila
     por persona.
2. **Diseño**: se elige el tipo de experimento con dos preguntas y la
   aplicación enseña lo que ha encontrado (tareas, perfiles, atributos y una
   tarea real tal como la vio una persona). Se confirma, o se corrige. Aquí
   se elige también la columna de peso, si la muestra está ponderada.
3. **Comprobar**: avisos con el número de casos y un botón para arreglarlos
   (identificadores repetidos, tareas sin respuesta, códigos tipo 99, niveles
   con pocos casos, versiones sin pareja en el diseño). Aquí se cambian
   también los nombres, el orden y la agrupación de los niveles, a mano,
   pegando las etiquetas o con un libro de códigos. Una edad o un precio se
   pueden tratar como número.
4. **Resultados**: *Descriptivos* (porcentajes y medias) y *Efectos* (AMCE).
   «Sobre tus datos» explica cada resultado con sus propios números.
   «Comparar entre grupos de personas» repite el modelo en cada grupo y
   contrasta si los efectos difieren.

«Descargar» reúne gráficos, tablas, datos preparados y proyecto. «Historial»
permite volver a cualquier punto anterior.

## Arquitectura

Un backend FastAPI sin estado persistente (sesión en memoria, que caduca tras
4 horas sin uso) sirve una página estática sin paso de compilación: HTML, CSS
y módulos de JavaScript nativos, sin framework.

```
┌─────────────────────┐      ┌──────────────────────────────────────────┐
│   static/index.html │      │                 app/main.py               │
│   static/js/*.js     │◄────┤  FastAPI: upload · experiments · mapping  │
│   static/styles.css  │ REST│  · design · reshape · amce/vignette       │
└─────────────────────┘      └───────────────┬────────────────────────────┘
                                              │
        ┌───────────────┬─────────────┬───────┼───────┬──────────────┬─────────────────┐
        ▼               ▼             ▼       ▼       ▼              ▼                 ▼
 app/readers.py  app/mapping.py app/reshape.py │ app/amce.py  app/vignette.py  app/design_join.py
 xlsx/csv/dta/sav detección      wide -> long   │ OLS clustered mapeo + OLS     cruce con fichero
 + etiquetas      automática     (conjoint)     │ + logit      de viñeta        de diseño externo
 Stata/SPSS       + choice_value_map            │  condicional (sin reshape)   (conjoint_design)
 (acentos         contra valores reales         │
 corregidos)                              app/export.py
                                    descarga xlsx/sav/dta/csv
                                    del fichero reestructurado
```

Además, usados por todos los tipos de experimento:

- `app/levels.py`: nombre, orden y agrupación de los niveles. También iguala
  las formas de un mismo código (`1`, `1.0`, `"1"`) antes de comparar, y lee
  el número de los atributos continuos (`30 años` → 30; `18-24` no es un número).
- `app/advisor.py`: primer análisis del archivo. Propone experimentos a partir
  de la forma de los nombres, de quién tiene dato en cada columna y del reparto
  de los valores. No cambia nada por sí solo.
- `app/longform.py`: reconoce un archivo con una fila por perfil y lo pasa a una
  fila por persona.
- `app/explore.py`: descriptivos y cruces de cualquier variable. Medias con
  errores robustos; tablas con ji cuadrado, corregida (Rao-Scott) si hay pesos
  o varias filas por persona.
- `app/groups.py`: compara los efectos entre grupos de personas con un contraste
  de homogeneidad que no depende del nivel de referencia.
- `app/weights.py`: comprueba el peso muestral. Un texto o un número negativo
  detienen el cálculo.
- `app/codebook.py`: lee un libro de códigos (Excel o CSV) y propone a qué
  atributo corresponde cada lista.
- `app/merge.py`: trae variables de otro archivo, como el peso, emparejando a
  cada persona por su identificador.
- `app/review.py`: los avisos del paso «Comprobar».
- `app/explain.py`: los textos de «Sobre tus datos».
- `app/project.py`: guardar y abrir proyectos.
- `app/crosstab.py`: descriptivos y preguntas de respuesta múltiple.

### Varios experimentos por sesión

`app/store.py` guarda, por sesión, el dataframe original **y una colección
de experimentos** (no un único mapeo). Cada experimento tiene:

- Un **tipo**: `conjoint` (elección entre perfiles enfrentados, atributos
  incrustados en el propio fichero), `vignette` (perfil/estímulo único,
  valorado en una variable de resultado) o `conjoint_design` (elección cuyos
  atributos viven en un fichero de diseño aparte, cruzado por versión/bloque
  — ver más abajo).
- Un **filtro de submuestra** opcional (`SampleFilter`: columna + valores),
  para restringir el experimento a las filas de una columna tipo `MODULO`
  cuando el fichero reparte varios experimentos entre distintas submuestras
  de la misma encuesta.
- Su propio mapeo y, para conjoint, el fichero largo ya reestructurado.

La interfaz los muestra en el menú lateral, cada uno con sus pasos, y permite
renombrarlos, duplicarlos y eliminarlos.

Cada cambio guarda antes una copia ligera del estado, así que se puede
deshacer. El **proyecto** (`.cojoint`) es un ZIP con los ficheros originales y
la configuración en JSON: contiene los datos. La **configuración** (`.json`) no
incluye las respuestas, y se aplica tras volver a subir el mismo fichero.

### Flujo funcional — experimentos de tipo "elección" (conjoint)

1. **Mapeo de variables** (`app/mapping.py`, `app/schema.py`): al subir el
   archivo, `suggest_mapping()` reconoce por regex el patrón
   `<tarea>_<perfil>_<atributo>` (p. ej. `cj1_A_color`, `cj3_B_ca_1`) y la
   columna de elección de cada tarea (`cj1_eleccion`, `cj1_elige`…), y
   propone una configuración inicial (`ConjointMappingConfig`). Además,
   `infer_choice_value_map()` deduce a qué perfil corresponde cada valor
   *realmente observado* en la columna de elección (coincidencia exacta →
   token suelto dentro del valor → posición por el número final), en vez de
   asumir que el valor crudo es literalmente "A"/"B": Stata/SPSS casi
   siempre lo convierten a su etiqueta completa ("Perfil A", "Opción
   1"...). El usuario revisa y corrige en una rejilla editable — tareas y
   perfiles se añaden/quitan como chips desde listas de candidatos
   detectados en el propio fichero, nunca escribiendo un nombre a mano.
2. **Reestructuración** (`app/reshape.py`): pivota el fichero ancho (ya
   recortado por el filtro de submuestra, si lo hay) a formato largo, una
   fila por perfil evaluado, con `respondent_id`, `task`, `profile`,
   `choice_set` (necesario para el clogit) y `chosen` (0/1). Se valida que
   cada conjunto de elección tenga exactamente un perfil marcado como
   elegido y se informa de incidencias (valores perdidos, elecciones
   ambiguas) — distinguiendo (`classify_unmapped_choice_values`) entre
   códigos de no respuesta reconocidos (NS/NC…, aviso informativo: es normal
   en cualquier encuesta) y valores realmente sin traducir a ningún perfil
   (aviso de verdad, probable error de mapeo). El fichero largo completo se
   puede descargar en `.xlsx`, `.sav`, `.dta` o `.csv` (`app/export.py`), no
   solo consultar en la vista previa limitada a 50 filas.
3. **Estimación del AMCE** (`app/amce.py`): sobre el fichero largo,
   - `ols`: `chosen ~ dummies de cada atributo` por mínimos cuadrados con
     errores estándar *cluster-robust* agrupados por entrevistado
     (`cov_type="cluster"`), el estimador estándar del AMCE (Hainmueller,
     Hopkins & Yamamoto, 2014).
   - `clogit`: logit condicional dentro de cada conjunto de elección,
     explotando directamente el diseño de elección forzada, con errores
     agrupados por entrevistado. Se estima por Newton (`fit_conditional_logit`)
     y se comprueba que ha convergido; si algún nivel se elige siempre o nunca,
     no hay solución y se dice. Sus coeficientes son log-odds, no AMCE: la
     interfaz los rotula así y añade la razón de odds (OR).

   Si dos atributos llevan la misma información, la estimación se detiene y
   los nombra, en vez de repartir el efecto entre ellos (`check_redundancy`).

   **Peso.** Con `weight_column`, los dos métodos y los descriptivos van
   ponderados. Los números de casos siguen siendo personas reales, y se informa
   de la muestra efectiva (Kish).

   **Atributos continuos.** Con `continuous`, un atributo numérico (edad,
   precio…) da un solo efecto por cada `unit` más, en vez de uno por nivel. Si
   los datos traen códigos, el número se lee de la etiqueta del nivel.

   El resultado se sirve ya listo para graficar (`plot_rows`, con la
   categoría de referencia incluida en `estimate = 0`) y la tabla de
   coeficientes completa con IC 95% y p-valor.

### Flujo funcional — experimentos de tipo "viñeta"

A diferencia del conjoint, en una viñeta cada entrevistado ve un único
perfil o estímulo (a menudo aleatorizado entre unas pocas versiones, p. ej.
"Texto A"/"Texto B") y lo valora en una variable de resultado continua o de
escala, no elige entre dos. No hay perfiles enfrentados, así que
`app/vignette.py` no reutiliza `reshape.py`: cada fila del fichero ancho ya
es una observación completa.

1. **Mapeo** (`suggest_outcome_columns`/`suggest_attribute_columns`):
   sugiere qué columnas parecen variable de resultado (numéricas, recorrido
   amplio, no un identificador de entrevistado) y cuáles atributo del
   estímulo (pocos niveles distintos). Son solo una ordenación por defecto
   — el selector siempre permite elegir cualquier columna del fichero,
   agrupada en "Sugeridas" / "Todas las demás", precisamente porque este
   heurístico puede fallar (p. ej. una escala 0–10 con techo, donde casi
   todos contestan el máximo y apenas se observan 3–4 valores distintos en
   una submuestra pequeña).
   `coerce_scale_numeric()` además recupera escalas donde SPSS/Stata solo
   etiquetan los extremos (código 10 → texto "10 Muy buena", código 0 →
   "0 Nada buena") dejando los códigos intermedios como número puro: una
   conversión numérica directa perdería justo esos extremos, que suelen ser
   las respuestas más frecuentes.
2. **Estimación** (`run_vignette_ols`): OLS del resultado sobre dummies de
   cada atributo, con errores robustos (`cov_type="HC1"`); mismo formato de
   coeficientes que el conjoint. Si los niveles se asignaron al azar, el
   coeficiente es también un AMCE, en puntos de la escala del resultado. Si el
   identificador se repite (varias viñetas por persona), los errores se
   agrupan por persona (`cov_type="cluster"`).

   Una pregunta con dos respuestas de texto se estima como porcentaje. Con más
   respuestas, solo si el fichero trae su orden y el usuario confirma que vale
   para puntuarlas (`ordinal_outcomes`); si no, queda en los descriptivos.
3. **Descriptivos** (`app/crosstab.py`):
   para cuando no hay una única variable dependiente y lo que interesa es
   comparar varias preguntas a la vez por el atributo que le tocó a cada
   entrevistado (p. ej. un experimento con varias variables de resultado
   distintas, todas frente al mismo texto/foto mostrado). `build_crosstab()`
   cruza cualquier variable elegida (no solo la mapeada como "resultado")
   contra cada atributo ya mapeado — recuentos, % de columna y, si la
   variable es numérica, media/mediana/desviación típica por grupo — sin
   tener que volver a mapear nada ni comprometerse a una única variable.
   `build_multi_response_summary()` cubre además "conjuntos de respuesta
   múltiple" (preguntas de marca-todas-las-que-apliquen, una columna binaria
   por opción): % de casos que marcó cada opción (vacío, 0 o «No» cuentan como no marcada), con la base = quienes
   respondieron algo en esa pregunta (no el total de la muestra), desglosable
   por un atributo. Por último, `POST /api/columns/{sesión}/recode` permite
   crear una columna dicotómica derivada de cualquier numérica (p. ej. una
   escala 0-10 recodificada a "buena"/"no buena"), disponible de inmediato en
   toda la sesión — útil para leer una escala como un simple % en vez de una
   tabla de 11 filas.

### Flujo funcional — experimentos de tipo "elección con diseño externo"

Algunos experimentos de elección exportan solo la respuesta (qué perfil ganó
cada pantalla, p. ej. "Opción 1" vs "Opción 2") y un código de
versión/bloque asignado a cada entrevistado, sin incrustar los atributos de
cada perfil como columnas del fichero de respondientes: el diseño real vive
en un fichero de bloques aparte (el que generó la aleatorización), indexado
por versión × tarea × perfil — y a veces también por una variable de
contexto adicional (p. ej. la región, si el diseño reparte
bloques por región). `app/design_join.py` cruza ambos ficheros y produce un
fichero largo con la misma forma que `reshape.wide_to_long()`, así que
`amce.py` lo procesa sin ningún cambio.

1. **Subir el fichero de diseño** (`POST /api/design/{sesión}/{experimento}/upload`):
   un segundo fichero (xlsx/csv/dta/sav), independiente del de respuestas,
   asociado a este experimento.
2. **Tarea y perfil** (`suggest_task_profile_columns`): heurística por
   nombre habitual ("Escenario"/"set"/"tarea" para la tarea; "Ficha"/
   "posición"/"perfil" para el perfil) y, si no hay coincidencia, por
   cardinalidad (el perfil suele tener 2-4 niveles; la tarea, más).
3. **Detectar mapeo** (`GET .../suggest`): con la tarea y el perfil ya
   confirmados, propone la columna de elección de cada tarea
   (`suggest_choice_columns`, agrupando columnas de respuesta por "familia"
   de nombre — el número final no basta por sí solo en un cuestionario real
   con decenas de columnas numeradas) y su traducción a perfil
   (`infer_choice_value_map`, reutilizado de `mapping.py`).
4. **Claves de cruce vs. atributos** (`suggest_join_key_columns`): de las
   columnas del diseño que no son tarea ni perfil, se proponen como clave de
   cruce (típicamente la versión) las que tienen equivalente en las respuestas,
   por nombre o por nombre parecido y valores («Versión» y `VERSION_VISTA`), y
   aquellas sin las que el diseño tendría filas contradictorias. Se comprueba
   que se repartan como una versión: la edad del perfil y la del entrevistado
   pueden llamarse igual. El resto son atributos. Si al confirmar falta una
   clave, no se sigue y se dice cuál.
   Para cada clave de cruce, `suggest_value_map` propone a qué valor del
   diseño corresponde cada valor observado en las respuestas (coincidencia
   exacta → número final coincidente, p. ej. "Versión 19" → "19") y, si
   sobra un valor de diseño con pinta de "cajón de sastre" ("Resto...",
   "Otra..."), lo ofrece como valor por defecto — revisable siempre en la
   interfaz, nunca aplicado a ciegas (`validate_external_design_config`
   avisa incluso de los valores que caen en el valor por defecto sin haber
   hecho ninguna coincidencia real, el caso silencioso más peligroso:
   p. ej. "Costa del Norte" cayendo en "Resto de zonas" en vez de en
   "Zona Norte"). Quien no tiene dato en la clave nunca recibe el valor
   por defecto: queda fuera y se avisa.
5. **Aplicar** (`build_long_df`): cruza (`pd.merge`) el fichero de
   respuestas con el de diseño por las claves de cruce confirmadas, y arma
   el mismo fichero largo que produciría un conjoint normal — a partir de
   aquí, reestructuración, estimación, dot plot y descarga son exactamente
   los mismos que para un experimento de tipo elección.

### Manejo de metadatos y etiquetas (Stata/SPSS)

`app/readers.py`:

- Conserva la etiqueta descriptiva de variable (`variable_labels()` en
  Stata, `column_labels` en SPSS) por separado del nombre técnico de
  columna, para mostrarla en la interfaz.
- Aplica las etiquetas de valor (1/2 -> "Azul"/"Rojo") y conserva el
  **orden original** de las categorías (`formats_as_ordered_category=True`
  en SPSS; reconstrucción manual del orden en Stata), en vez de dejar que
  pandas reordene alfabéticamente.
- Cuando dos códigos distintos de Stata comparten el mismo texto de
  etiqueta, los distingue añadiendo el código entre paréntesis en vez de
  fallar al construir la categórica.
- Repara acentos corruptos (`_fix_mojibake`): los `.dta` con formato < 118
  (Stata < 15) no declaran su propia codificación y pandas asume latin-1,
  pero en la práctica muchos de estos ficheros contienen texto en UTF-8
  (p. ej. si se generaron o reexportaron con herramientas no-Stata). El
  síntoma es "paÃ±o" en vez de "paño"; se corrige solo cuando reinterpretar
  el texto como UTF-8 tiene éxito, la señal inequívoca de que hubo doble
  decodificación — si no, se deja el texto tal cual.
- CSV/xlsx no tienen este concepto: la etiqueta coincide con el nombre de
  columna.

## Esquema de directorios

```
cojoint-analyzer/
├── app/
│   ├── main.py         # rutas FastAPI (sesión, experimentos, mapping/reshape/amce, vignette)
│   ├── readers.py      # lectura de xlsx / csv / dta / sav (datos, etiquetas, fix de acentos)
│   ├── schema.py        # modelos pydantic (ConjointMappingConfig, VignetteMappingConfig, SampleFilter...)
│   ├── mapping.py       # detección automática (conjoint) + validación del mapeo
│   ├── reshape.py       # motor de transformación wide -> long (conjoint)
│   ├── amce.py           # estimación AMCE (OLS clustered / clogit) + utilidades compartidas
│   ├── vignette.py       # detección, validación y estimación OLS para experimentos de viñeta
│   ├── design_join.py     # cruce fichero de diseño externo × respuestas (conjoint_design)
│   ├── advisor.py         # primer análisis: propuestas y archivos que faltan
│   ├── longform.py        # de una fila por perfil a una fila por persona
│   ├── explore.py         # explorar cualquier variable
│   ├── groups.py          # comparar efectos entre grupos
│   ├── crosstab.py        # tablas comparativas y conjuntos de respuesta múltiple (viñeta)
│   ├── export.py          # descarga del fichero reestructurado/mapeado en xlsx/sav/dta/csv
│   ├── levels.py          # nombre, orden y agrupación de niveles
│   ├── review.py          # avisos del paso «Comprobar»
│   ├── explain.py         # textos de «Sobre tus datos»
│   ├── samples.py         # ejemplos inventados que se abren desde la portada
│   ├── project.py         # guardar y abrir proyectos .cojoint
│   └── store.py           # sesiones en memoria, experimentos e historial
├── static/
│   ├── index.html
│   ├── styles.css        # colores, tipografía y componentes
│   └── js/
│       ├── app.js         # estado, menú, acciones generales y descargas
│       ├── design.js      # paso «Diseño»
│       ├── results.js     # pasos «Comprobar» y «Resultados»
│       ├── charts.js      # gráficos SVG y su exportación
│       ├── art.js         # dibujos de los tipos de experimento
│       ├── help.js        # ayuda
│       └── util.js        # utilidades comunes
├── tests/
│   ├── conftest.py        # generador de datos wide sintéticos con efecto conocido
│   ├── test_reshape.py
│   ├── test_amce.py
│   ├── test_mapping.py
│   ├── test_readers.py    # fix de acentos corruptos (mojibake)
│   ├── test_vignette.py
│   ├── test_export.py
│   ├── test_design_join.py
│   ├── test_design_join_api.py
│   ├── test_crosstab.py
│   ├── test_crosstab_api.py
│   ├── test_ejemplos.py   # los datos de ejemplo
│   ├── test_fiabilidad.py # niveles, cruce, revisión, historial y proyectos
│   └── test_api.py        # integración: varios experimentos por sesión, filtro, viñeta, descargas
├── sample_data/
│   ├── generate_samples.py # crea los datos de ejemplo, todos inventados
│   ├── eleccion_cafe.csv   # elección, con los atributos en el mismo archivo
│   ├── vineta_anuncio.csv  # viñeta
│   ├── eleccion_tren_respuestas.csv # elección con diseño externo: respuestas
│   └── eleccion_tren_diseno.csv     # … y su diseño
├── launcher.py             # arranque para la app de macOS (servidor + abrir navegador)
├── CojointAnalyzer.spec    # receta de PyInstaller para generar el .app
├── requirements.txt
├── requirements-dev.txt   # + pytest/httpx, para correr la suite de tests
└── .gitignore
```

## Cómo empezar

Requiere Python 3.10+.

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

uvicorn app.main:app --reload
```

Abre [http://localhost:8000](http://localhost:8000) y sube tu archivo.

### Datos de ejemplo

Hay un ejemplo por tipo de experimento. Los datos son inventados y los crea
`sample_data/generate_samples.py`. Desde la portada se abren ya configurados;
también puedes subir los archivos a mano para practicar el proceso completo.

| Tipo | Tema | Archivos en `sample_data/` |
|---|---|---|
| Elección | Escoger entre dos cafés | `eleccion_cafe.csv` |
| Viñeta | Valorar un anuncio de zapatillas | `vineta_anuncio.csv` |
| Elección con diseño externo | Escoger entre dos viajes en tren | `eleccion_tren_respuestas.csv` y `eleccion_tren_diseno.csv` |

### Tests

```bash
pip install -r requirements-dev.txt
pytest
```

Los tests generan datos sintéticos con un efecto conocido en un atributo
(`material_effect`) y comprueban que tanto el OLS clustered como el logit
condicional lo recuperan con el signo y la significatividad esperados —
no solo que el código no lance excepciones. `test_api.py` cubre además el
modelo de varios experimentos por sesión (filtro de submuestra, viñeta,
duplicar/eliminar) con el `TestClient` de FastAPI.

## Notas de despliegue

- Sin base de datos: cada sesión vive en la memoria del proceso y se borra tras
  4 horas sin uso (`app/store.py`), porque los datos pueden ser sensibles.
- Límite de subida: 50 MB por archivo (`MAX_UPLOAD_BYTES` en `app/main.py`).
- Ejecútala con **un solo proceso**, sin `--workers`: las sesiones están en la
  memoria de ese proceso y los demás no las verían.

### App de macOS (doble clic, sin terminal)

`launcher.py` arranca el servidor local y abre el navegador por defecto;
`CojointAnalyzer.spec` empaqueta eso con PyInstaller como una app de
verdad (`.app`), pensada para compartir con alguien que no tenga Python
instalado. Los datos nunca salen del ordenador: sigue siendo el mismo
servidor local en memoria, solo que sin necesidad de abrir una terminal.

```bash
source .venv/bin/activate
pip install pyinstaller
pyinstaller --noconfirm CojointAnalyzer.spec
```

Genera `dist/Cojoint Analyzer.app`. Solo funciona en Mac con el mismo
tipo de chip que el ordenador donde se compila (Apple Silicon o Intel,
no hay compilación cruzada); para repartirla a alguien, comprime el
`.app` en un `.zip` antes de mandarlo (si no, macOS puede corromper los
permisos del ejecutable al copiarlo). Al no estar firmada con una cuenta
de Apple Developer, macOS avisará la primera vez que se abra: hay que
hacer clic derecho → "Abrir" (en vez de doble clic) para confirmar que
se quiere ejecutar de todas formas.
