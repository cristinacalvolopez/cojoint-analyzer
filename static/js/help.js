// Ayuda: un apartado por paso, con los mismos nombres que se ven en pantalla.
import { art } from "./art.js";
import { openDialog } from "./util.js";

const SECTIONS = [
  ["¿Qué tipo de experimento tengo?", `${art.choice}
    <p><strong>Elección (conjoint):</strong> la persona ve dos o más perfiles a la vez y elige uno. Suele repetirse en varias tareas.</p>
    ${art.vignette}
    <p><strong>Viñeta:</strong> la persona ve un solo texto, foto o perfil y lo valora, normalmente en una escala.</p>
    <p>Un archivo puede tener varios experimentos. Crea uno por cada uno con «Nuevo experimento»; si cada uno se hizo a una parte de la muestra, indícalo en «Submuestra».</p>`],
  ["1 · Datos", `<p>Al subir un archivo, la aplicación lo analiza y te dice qué experimentos parece contener, cómo configurarlos y si falta algún archivo. Un mismo archivo puede tener <strong>varios experimentos</strong>.</p>
    <p>En <strong>Propuesta</strong> decides tú: «Usar esta propuesta» la configura, «Corregir» te deja cambiarla antes y «No es un experimento» la aparta. Si falta alguno, añádelo a mano.</p>
    <p>La propuesta se basa en los nombres de las columnas, en quién respondió a cada una y en cómo se reparten los grupos. Puede equivocarse: compruébala con tu cuestionario.</p>
    <p>En <strong>Variables</strong> buscas una variable, creas otra de dos categorías o traes variables de otro archivo, como el peso.</p>
    <p>En <strong>Explorar</strong> miras cualquier variable sola o cruzada con otra, con peso y para una parte de la muestra, sin abrir otro programa. También descargas un resumen de todas en Excel.</p>
    <p>Si el archivo tiene una fila por cada perfil mostrado, puede convertirlo a una fila por persona. El archivo original nunca se modifica.</p>`],
  ["2 · Diseño", `<p>La aplicación busca las tareas, los perfiles y los atributos, y te enseña una tarea real tal como la vio una persona. Si se parece a tu cuestionario, confirma y sigue. Si no, abre «Corregir».</p>
    <p>En los experimentos de elección reconoce columnas que llevan en el nombre la tarea, el perfil y el atributo, como <code>cj1_A_color</code> o <code>color_1_A</code>.</p>
    ${art.twoFiles}
    <p>Si las características de los perfiles están en otro archivo, hace falta una <strong>clave de cruce</strong>: la columna que dice qué versión vio cada persona.</p>
    <p>Si la muestra está <strong>ponderada</strong>, elige la columna en «Peso». Los efectos y los descriptivos saldrán ponderados; los números de casos siguen siendo personas reales.</p>`],
  ["3 · Comprobar", `<p>Busca problemas antes de calcular nada: identificadores repetidos, tareas sin respuesta, códigos como 99 o niveles con pocos casos. Cada aviso dice a cuántos casos afecta y trae un botón para arreglarlo.</p>
    <p>Aquí también cambias los nombres y el orden de los niveles. Si das el mismo nombre a dos niveles, se agrupan.</p>
    <p>Si los niveles son códigos, carga un <strong>libro de códigos</strong> (tres columnas: atributo, código y etiqueta) o usa «Pegar etiquetas».</p>
    <p>Una edad o un precio se puede <strong>tratar como número</strong>: sale un solo efecto, por ejemplo por cada 10 años más, en lugar de uno por cada edad. Si los niveles son códigos, pon antes el número en su nombre.</p>`],
  ["4 · Resultados", `${art.effects}
    <p><strong>Descriptivos</strong> enseña porcentajes y medias, sin modelo. <strong>Efectos</strong> calcula el AMCE: cuánto cambia el resultado al pasar del nivel de referencia a otro.</p>
    <p>En el gráfico, cada punto es un efecto y la línea, su intervalo de confianza del 95%. Un punto relleno es un efecto significativo; uno hueco, no.</p>
    <p>Las preguntas con dos respuestas de texto se calculan como porcentaje. Las que tienen más, solo si confirmas que sus respuestas van en orden.</p>
    <p>Con <strong>«Comparar entre grupos de personas»</strong> ves los efectos por separado, por ejemplo en mujeres y hombres, y una prueba de si son distintos. No calcula interacciones entre dos atributos.</p>
    <p>En «Sobre tus datos» tienes la explicación con tus propios números.</p>`],
  ["Guardar, deshacer y privacidad", `<p>«Historial» permite volver a cualquier punto anterior.</p>
    <p>Los datos están en la memoria de tu ordenador y se borran tras 4 horas sin usar la aplicación, o al cerrarla. Para seguir otro día, descarga el <strong>proyecto completo</strong> y ábrelo desde el inicio.</p>
    <p>El proyecto contiene tus datos: guárdalo en un lugar seguro. Si solo quieres la configuración, descarga esa opción, que no los incluye.</p>`],
];

export function openHelp(step = 0) {
  openDialog({
    title: "Ayuda", wide: true,
    body: `<div class="help">${SECTIONS.map(([title, body], i) => `<details class="fold"${i === step ? " open" : ""}><summary>${title}</summary><div class="fold__body">${body}</div></details>`).join("")}</div>`,
  });
}
