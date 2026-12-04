# B-Library

Lector de libros EPUB, FictionBook (FB2), TXT, PDF y cómics CBR, CBZ, CBT y CB7 para Windows. Los ebooks sin DRM se muestran en páginas estables para guardar el progreso y volver a un marcador incluso al cambiar el zoom. EPUB y FB2 admiten texto e ilustraciones rasterizadas. La maquetación se adapta al lector. Abre el ejecutable y arrastra un libro a la ventana, o pulsa **Abrir…**. La biblioteca abre en **Mi colección**. Desde el lector puedes volver con **Biblioteca**.

En el primer inicio, elige las extensiones que quieres vincular y confirma B-Library en **Aplicaciones predeterminadas** de Windows. También puedes pulsar **Omitir** y volver desde **Ajustes → Formatos asociados…**. Abrir un archivo vinculado desde el Explorador te lleva directamente al visor, en la última página leída. Abrir **B-Library.exe** te lleva a **Mi colección**.

Pulsa **BEATNIZ** en la cabecera para abrir el perfil del autor en GitHub. Al iniciar, B-Library verifica el crédito y su enlace mediante SHA-256. El ejecutable de Windows comprueba también su autoría en las propiedades del archivo. Si la comprobación falla, se muestra un aviso antes de abrir la biblioteca.

El tema **Astro Skull** combina una portada ilustrada de ciencia ficción, un emblema orbital y controles de alto contraste en tonos de tinta y ámbar. **Escenas y vistos** reúne los marcadores de todos tus libros y el historial de lectura. Haz clic en una escena para abrir su página. **Ctrl+F** enfoca el buscador de la pestaña actual o los marcadores del libro abierto.

En **Escenas y vistos** y en los marcadores del lector, la miniatura muestra un recorte de la página marcada. Se carga al entrar en pantalla y se guarda en la caché local.

Al crear o editar un marcador, puedes añadir varias etiquetas separadas por comas (por ejemplo, *Batalla, Favoritos*). En la biblioteca, el selector **Todas las etiquetas** permite elegir una etiqueta de cualquier cómic. En el panel de marcadores solo aparecen las del archivo abierto. El filtro funciona por sí solo, incluso con escenas sin nombre, y se puede combinar con la búsqueda por nombre. Vuelve a **Todas las etiquetas** para quitar el filtro.

La interfaz está hecha con PySide6 (Qt Widgets). Astro Skull se aplica a la biblioteca, el lector, los menús y los diálogos. En Windows 11, la barra de título nativa usa la paleta del lector.

En **Mi colección**, **Siguiente por leer** muestra un tomo pendiente de una carpeta marcada como serie después de que completes un tomo anterior. Respeta el orden de la serie y da prioridad a la serie con una finalización más reciente. Pulsa la portada o el título para abrirlo.

Las vistas de portadas muestran el formato y la última página leída. La selección lleva un contorno ámbar y una marca de verificación. **Continuar leyendo** en la cabecera abre el último libro en su página guardada. En una ventana baja, la cabecera se compacta para dejar espacio a las portadas.

## Tutorial guiado

La primera vez que abras el programa, el tutorial señalará los controles de la biblioteca. También muestra cómo seleccionar varios títulos, marcarlos y gestionarlos, incluso con la colección vacía. Puedes recorrer esos pasos sin modificar los archivos ni la selección. Usa **Siguiente** y **Anterior**, las flechas del teclado o pulsa el control resaltado para avanzar. **Omitir** y **Esc** cierran el recorrido. Desde **Ajustes → Ver tutorial guiado** puedes repetirlo. Si tienes un libro abierto, se mostrará el recorrido del lector y conservarás tu página.

## Organizar y centralizar

**Mi colección** reúne los accesos internos a los libros y cómics compatibles. Puedes importar archivos o el árbol de una carpeta desde **Importar / Exportar**, crear carpetas y subcarpetas virtuales y usar **Agrupar en…** con varios archivos seleccionados. Un doble clic abre el libro. Las vistas disponibles son lista, detalles e íconos grandes, medianos o pequeños. Haz clic derecho sobre una carátula, una fila o un título de **Vistos** para gestionar ese archivo o la selección completa. **Dejar de gestionar…** retira el acceso y conserva el original. **Borrar del dispositivo…** muestra los archivos seleccionados y solicita confirmación antes de enviarlos a la Papelera de reciclaje de Windows. Si falla el envío de un archivo, su acceso permanece en la colección.

En **Mi colección** y **Favoritos**, pulsa **Seleccionar** y haz clic en los títulos que quieras marcar. Un segundo clic desmarca ese título. **Seleccionar todo** abarca los resultados del filtro actual. En **Marcar como…** puedes añadir o quitar favoritos y establecer el estado de lectura del grupo. **Gestionar selección** permite agrupar esos títulos en una carpeta virtual, mover los archivos originales a una carpeta de Windows, dejar de gestionarlos conservando los originales o enviarlos a la Papelera. La confirmación de retirada o borrado incluye el número de archivos y sus rutas. **Sin empezar** devuelve los títulos seleccionados a la primera página. Pulsa **Listo** para salir. También puedes usar Ctrl+clic o Mayús+clic en la vista normal.

En **Mi colección**, **Todos los archivos** muestra también los libros guardados en subcarpetas. Selecciona una carpeta del árbol para filtrar. Los botones **Importar archivos…** e **Importar carpeta…** permiten incorporar accesos; el segundo recorre el árbol completo y conserva su estructura. Las importaciones repetidas respetan los accesos existentes.

La colección también muestra archivos **ZIP, RAR y 7Z**. Haz doble clic en uno o elige **Extraer contenido…** con clic derecho. Selecciona el destino en Windows. B-Library crea una carpeta nueva, conserva el paquete original y añade los archivos compatibles a la carpeta virtual del paquete. Los demás archivos quedan disponibles en el destino de Windows.

En la vista **Detalles**, cada fila muestra la ficha bibliográfica completa, el formato y la ubicación del archivo. Usa el desplazamiento horizontal para recorrer las columnas. Pulsa **Columnas…** para elegir los campos visibles y **Aplicar** para guardar la selección. **Mi colección** y **Favoritos** comparten esta preferencia. **Mostrar todo** permite recuperar todas las columnas.

Con clic derecho sobre un título, abre **Ficha bibliográfica…**. En **Obra** puedes editar el título, tipo de obra, autoría, ilustración, serie y tomo. **Publicación** reúne editorial, fecha (año, año-mes o fecha completa), edición, idioma, ISBN y notas. En **Lectura** puedes cambiar la página de reanudación y marcar la lectura como terminada. La biblioteca permite buscar por el título de la ficha o por el nombre original del archivo.

La estrella de cada título se llena de amarillo al añadirlo a **Favoritos** y vuelve al contorno al retirarlo. En las vistas de portadas está en la esquina superior derecha. En lista y detalles está junto al nombre.

En el árbol de **Carpetas**, pulsa la estrella para marcar o desmarcar una carpeta como favorita. Desde **Favoritos** puedes seleccionarla para ver sus archivos y los de sus subcarpetas. El icono de libro permite marcar o desmarcar una carpeta como leída.

Al completar un archivo o una carpeta, B-Library guarda la fecha y la hora. En **Detalles**, consulta la columna **Fecha de finalización** para los archivos. Al seleccionar una carpeta completada, su fecha aparece debajo de su nombre. Las horas se muestran en la hora local del equipo. Al desmarcar un elemento se borra su fecha. Las marcas anteriores a esta función aparecen como *Sin registrar*.

En **Ajustes → Marcas de carpetas** eliges por separado el alcance de **Favoritos** y **Leído**. Inicialmente, la estrella marca solo la carpeta y el libro marca toda su rama. Al desmarcar como leída una rama completa, sus archivos vuelven a **Sin empezar** y a la primera página. Los ajustes se guardan para las próximas acciones. Las marcas de cada carpeta se incluyen en la copia de seguridad de la biblioteca.

En **Escenas y vistos**, activa **Gestionar escenas** para editar el nombre y las etiquetas de un marcador o eliminar varios. En **Vistos**, selecciona una lectura para continuar, selecciona varias para quitarlas o usa **Vaciar historial…**. Se conserva la página guardada. Los marcadores y el progreso de un título retirado vuelven a estar disponibles si lo importas en la misma ubicación.

Selecciona una carpeta virtual (o la raíz para toda la colección) y pulsa **Importar / Exportar → Centralizar en…**. El selector nativo de Windows pide la carpeta de destino. La vista previa muestra las carpetas y cada movimiento antes de confirmar. Para *Serie 1*, el resultado será `Destino/Serie 1`, con sus subcarpetas. Los archivos con nombres repetidos reciben un sufijo numérico. Cada movimiento completado actualiza historial, preferencias y marcadores. Si detienes el proceso, los archivos ya trasladados permanecen en el destino y puedes volver a centralizar el resto.

## Buscar y leer por series

En **Mi colección** y **Favoritos**, escribe parte del título y combina el buscador con el formato y el estado. La búsqueda ignora tildes, mayúsculas y ceros iniciales: `Crossed 2` encuentra `Crossed 002`. En Mi colección puedes limitar los resultados a una carpeta o activar la estrella del filtro.

Al importar archivos o recargar una carpeta, B-Library completa la ficha con los datos de ComicInfo.xml (CBR, CBZ, CBT y CB7), del paquete EPUB o de la descripción FB2. Para títulos de una biblioteca anterior, vuelve a importar los archivos o recarga su carpeta. Se conservan los campos con contenido. Tras la primera lectura de metadatos, las ediciones manuales, incluidos los campos vaciados, se mantienen en importaciones posteriores.

Desde la **Ficha bibliográfica**, **Comparar con el archivo…** permite revisar diferencias y elegir campos. Los campos vacíos aparecen seleccionados. Pulsa **Incorporar selección** para revisar el resultado y **Guardar** para aplicarlo.

En **Mi colección → Colecciones inteligentes**, abre **⋯ → Nueva colección inteligente…** y asigna un nombre a tus filtros. Por ejemplo, para «Manga pendiente» elige **Manga** como tipo de obra y **Sin empezar** como estado. El tipo de obra se toma de la ficha bibliográfica. Puedes combinarlo con palabras del título, serie, autoría, editorial, formato y favoritos. La colección consulta todas las carpetas y refleja los cambios de la biblioteca. Elígela en el selector para abrirla o usa **⋯** para editarla o eliminarla. Las copias de seguridad de la biblioteca incluyen estas colecciones.

Haz clic derecho en una carpeta virtual y activa **Tratar como serie**. Los títulos de esa carpeta se ordenan por número de tomo. **Ordenar tomos…** permite arrastrar números especiales a su posición. Al llegar a la última página o al último pliego aparece **Leer el siguiente** si queda otro tomo en la serie.

Debajo de la estrella, pulsa el icono de libro para marcar el título como leído. Un libro con marca verde indica **Terminado**. Al pulsarlo de nuevo vuelve a **Sin empezar** y a la primera página.

Cada título muestra **Sin empezar**, **En lectura** o **Terminado**. La apertura y la última página actualizan el estado automáticamente. También puedes modificarlo para varios títulos desde el menú de clic derecho. Marcar como **Sin empezar** devuelve el punto de lectura a la primera página.

## Exportar un listado

En **Importar / Exportar → Exportar listado…** puedes guardar toda la colección como texto UTF-8. Los archivos que están en la raíz aparecen primero. Después aparecen las carpetas y sus subcarpetas con los archivos correspondientes sangrados. Elige **Solo nombres de archivo**, **Ficha bibliográfica completa** o **Elegir campos…** para incluir datos concretos, como editorial, tomo o página leída. Revisa la vista previa y pulsa **Exportar…** para elegir el destino del archivo `.txt`.

## Recuperar archivos y respaldar la biblioteca

Si moviste o renombraste un libro en Windows, abre su acceso o haz clic derecho y elige **Localizar archivo…**. Al seleccionar el original en su nueva ubicación, se actualizan los accesos, marcadores, historial y preferencias de lectura.

En **Importar / Exportar → Guardar copia de seguridad…** se crea un archivo `.blibrary` con las fichas bibliográficas, carpetas, series, orden de lectura, favoritos, historial, modos y escenas con sus etiquetas. Los PDF, CBR y CBZ se trasladan por separado. **Restaurar copia de seguridad…** pide confirmación para reemplazar el catálogo actual. Si faltan archivos, puedes elegir una carpeta en este equipo; se revisan sus subcarpetas y se proponen coincidencias por nombre único. Las rutas ambiguas se pueden resolver después con **Localizar archivo…**.

## HT · Herramientas para Tradumaquetas

Entra en **HT**, en el extremo derecho de las pestañas, o usa **Abrir en HT…** en el menú de un título de la colección. El taller abre PDF, CBR y CBZ.

1. Usa **Cubrir área** para tapar el texto original o **Pincel** para limpiar cerca del borde de un globo. **Tomar color** recoge el tono de la página. Puedes ampliar el lienzo con **+** y deshacer una intervención con **Ctrl+Z**.
2. Con **Rotular**, arrastra un recuadro, escribe la traducción y elige fuente, tinta y tamaño máximo. El texto se centra y ajusta al espacio. Para editarlo o quitarlo, vuelve a pulsar sobre él con **Rotular**.
   En **Escribir traducción**, la vista previa muestra el texto sobre el globo mientras escribes. Arrastra un borde o una esquina para ajustar el área. **Reducir tamaño para encajar** muestra el tamaño efectivo cuando la traducción rebasa el tamaño elegido. Desactiva la opción para mantener la letra fija y ver si se recorta. **Aplicar** guarda el texto y el área como una sola edición que puedes deshacer.

3. **Guardar proyecto…** crea un archivo `.bht` con las ediciones por página. Conserva también el documento original. Puedes volver a abrir el proyecto desde HT y localizar el original si lo has movido.
4. **Exportar cómic…** genera un CBR o CBZ completo. Las páginas editadas se exportan como PNG. Las imágenes sin ediciones conservan sus datos originales. Las páginas PDF se rasterizan a 144 ppp, con el límite de trabajo de 12 megapíxeles y 16 000 píxeles por lado.

En **Rotular → Estilo del proyecto**, elige **Diálogo**, **Narrador** o **Grito** para vincular el globo. Desde **Estilos del proyecto** puedes cambiar la fuente, el tamaño, la tinta, la alineación, el interlineado y el contorno. **Aplicar al proyecto** actualiza todos los globos vinculados de todas las páginas en una sola operación que puedes deshacer. Cada globo conserva su texto, área y opción de ajuste. Si eliges **Individual**, el globo conserva su apariencia y puedes editarlo por separado. Guarda el archivo `.bht` para conservar los estilos y sus vínculos.

En **HT → Guion**, cada página muestra sus traducciones numeradas. Haz clic en una línea para centrar y ampliar el globo en el lienzo. Marca su casilla al terminar de revisarlo. Cambiar el texto lo devuelve a pendiente. El orden automático recorre la página por filas y respeta el sentido de lectura que elijas; un proyecto nuevo toma el modo manga del archivo si ya lo configuraste en el lector. Para una composición irregular, selecciona el globo y usa **↑** o **↓**. **Automático** restaura el orden por posición en esa página. El proyecto `.bht` guarda el orden y la revisión. Los números solo se muestran en el taller.

La paleta inicial incluye Comic Neue, Bangers y Kalam junto con siete familias de Windows. **Añadir fuente…** permite incorporar otras familias instaladas y recuerda la selección. Al abrir un proyecto en otro equipo, instala sus fuentes adicionales para reproducir la misma rotulación. Las tres fuentes incluidas se distribuyen bajo la SIL Open Font License, disponible junto a cada archivo en `assets/fonts`.

## PE · PDF Editor

La pestaña **PE**, junto a **HT**, abre el lector dedicado a PDF. También puedes usar **Abrir en PE…** en el menú de un PDF de la biblioteca. Navega con las miniaturas, el número de página (**Ctrl+G**) o el **Índice** cuando el documento lo incluya. El zoom permite ajustar la página completa, el ancho o un porcentaje.

- Usa **Ctrl+F** para buscar en todo el documento y las flechas para recorrer las coincidencias. La búsqueda y la copia requieren una capa de texto.
- Con **Seleccionar**, arrastra sobre un pasaje y pulsa **Copiar**. Con **Resaltar**, arrastra sobre el área que quieras marcar. Para comentar, elige **Nota** y pulsa sobre la página. **Anotaciones…** muestra las notas y los resaltados de esa página y permite quitarlos.
- En **Documento** puedes girar, mover o eliminar la página actual e imprimir el documento o un intervalo.
- **Insertar páginas de otro PDF…** combina documentos y permite indicar las páginas y la posición de inserción. **Insertar página en blanco** usa el tamaño de la página actual. **Exportar páginas…** crea otro PDF con una selección como `1,3-5` y conserva su texto seleccionable.
- **Guardar copia…** guarda los cambios como PDF con sus anotaciones y texto original. Los cambios quedan en memoria hasta guardar. Puedes volver a abrir la copia en PE u otro lector.

## Conversor de imágenes

En **Conversor**, junto a **PE**, añade imágenes sueltas o carpetas. También puedes arrastrar varias carpetas y archivos desde el Explorador. **Incluir subcarpetas** controla el alcance de cada nueva incorporación. Cada grupo se añade al final en orden natural (2 antes de 10). Revisa la columna **Página**, usa **Subir** o **Bajar** para reordenar una imagen y **Quitar** para retirar la selección.

Selecciona **CBZ**, **CBR** o **PDF** y pulsa **Crear archivo…**. Cada imagen aporta una página. Se admiten PNG, JPG/JPEG, JFIF, WebP, BMP, GIF, TIFF y AVIF. En imágenes animadas o de varias páginas, el lector muestra el primer fotograma. El PDF usa ese mismo fotograma, aplica la orientación y compone la transparencia sobre blanco. Los cómics conservan las imágenes compatibles originales y convierten AVIF en PNG. El CBR usa [RAR 5 en modo almacenamiento](https://www.rarlab.com/technote.htm) y puede crearse sin instalar WinRAR.

## Controles

| Acción | Control |
| --- | --- |
| Buscar escenas por nombre en el cómic abierto | Ctrl+F |
| Mostrar u ocultar marcadores | Marcadores o B |
| Mostrar u ocultar miniaturas | Miniaturas o T |
| Activar o desactivar lectura de derecha a izquierda | Manga o M |
| Alternar página individual y doble | Doble página o D |
| Abrir un libro | Ctrl+O |
| Página anterior o siguiente | ← / → o Re Pág / Av Pág |
| Primera o última página | Inicio / Fin |
| Ir a una página | Clic en el contador o Ctrl+G |
| Ampliar o reducir | + / − o Ctrl+rueda |
| Leer viñetas a todo lo ancho | Ajustar al ancho |
| Entrar o salir de pantalla completa | F11 (Esc para salir) |

En doble página, la portada se muestra sola y luego se agrupan las páginas 2–3, 4–5 y así sucesivamente, de izquierda a derecha. Usa las flechas para pasar al siguiente par o selecciona una miniatura para saltar directamente. Si sobra una página al final, aparece centrada.

Con **Manga** activo, ← avanza y → retrocede. En doble página, la página 2 queda a la derecha de la 3. Av Pág siempre avanza y Re Pág siempre retrocede. El lector recuerda por archivo el sentido de lectura, la vista individual o doble y la última página. Los archivos sin preferencias guardadas se abren en página individual, de izquierda a derecha.

En **Marcadores**, pulsa **Marcar pág.** para guardarla o **Quitar pág.** para retirarla. Al guardar, puedes escribir un nombre de escena o dejarlo vacío. La lista muestra el nombre junto a la página. Un clic sobre el marcador te lleva a ella. Para renombrarlo, selecciónalo y pulsa **Editar marcador…** o **F2** con la lista enfocada. Si borras el nombre y guardas, el marcador vuelve a mostrarse por número de página. Escribe parte del nombre en **Buscar por nombre** para filtrar mientras escribes. La búsqueda admite mayúsculas y nombres sin tildes. Haz clic en un resultado para volver a la escena o pulsa **×** para ver todos los marcadores. En doble página puedes marcar cada lado por separado; las etiquetas izquierda y derecha siguen el orden visual del modo manga. Los marcadores se conservan al cerrar y se recuperan al abrir el mismo archivo desde su ubicación.

El indicador ámbar muestra el avance por el libro. F11 oculta la cabecera para dejar más espacio a la página. Una caché de hasta ocho vistas y 64 MiB por libro agiliza el regreso a páginas ya renderizadas.

El zoom se aplica sobre el ajuste elegido. En los cómics se ordenan las imágenes por nombre y número para que la página 2 aparezca antes que la 10. Admite JPEG, PNG, WebP, BMP, TIFF y GIF. Al abrir B-Library por primera vez, se copia automáticamente la biblioteca local de B-Reader y se recuperan sus preferencias de vista. El historial se guarda en `%LOCALAPPDATA%\B-Library`.

## Generar el ejecutable

### Carpeta portable (Windows x64)

Ejecuta `powershell -ExecutionPolicy Bypass -File .\build.ps1 -ShareZips`. El único ejecutable es **dist\B-Library Portable\B-Library.exe**. En **Ajustes → Apariencia**, elige Astro Skull, Prisma, Puebla FC o FLCL y pulsa **Guardar**. El cambio se aplica en la ventana abierta y se recuerda en el perfil portable.

Para compartir la aplicación, extrae **dist\B-Library Portable.zip** completo en el otro equipo. Contiene todos los temas y dependencias.

La primera vez que abres la carpeta portable, B-Library copia la biblioteca y los ajustes existentes del equipo, si los encuentra. A partir de entonces guarda ahí el avance, favoritos, marcadores y preferencias. Para llevar tus libros contigo, cierra la lectura y usa **Importar / Exportar → Centralizar en…** para moverlos a una subcarpeta **Libros** dentro de la carpeta portable, o copia allí los archivos nuevos antes de importarlos. Los libros externos conservan sus rutas originales. Cierra B-Library antes de mover la carpeta o expulsar la unidad.

Para ejecutar desde el código después de compilar:

```powershell
.\.venv\Scripts\python.exe reader.py
```

PDFium renderiza los PDF. Pillow procesa las imágenes. El soporte CBR usa rarfile y el descompresor UnRAR de RARLAB. [UnRAR para Windows](https://www.rarlab.com/rar_add.htm) · [Condiciones de RARLAB](https://www.rarlab.com/license.htm).

En **PE → Páginas**, selecciona miniaturas con Ctrl o Mayús y arrastra para cambiar su posición. El menú contextual permite girar, mover, exportar y quitar la selección. **Documento → Deshacer/Rehacer** (Ctrl+Z y Ctrl+Y) conserva las últimas doce ediciones del PDF abierto, incluidas las anotaciones. Usa **Guardar copia…** para conservar el resultado.

En **PE → Documento → Recortar o dividir páginas…**, ajusta los márgenes y la posición del corte en la vista previa. Elige la selección, todo el PDF, páginas pares o impares o un rango. **Mitad derecha primero (manga)** invierte el orden dentro de cada pareja. El recorte ajusta el área visible del PDF y conserva el contenido fuera de los márgenes. Toda la operación se puede deshacer con Ctrl+Z.

En **PE → Documento → Reconocer texto (OCR)…**, elige el idioma del escaneo y procesa todas las páginas, la selección o un rango como **1,3-5**. PE usa los idiomas de reconocimiento óptico instalados en Windows y trabaja sin conexión. Las páginas con texto seleccionable se omiten. Puedes cancelar toda la operación, deshacerla con Ctrl+Z o usar **Guardar copia…** para conservar la capa de texto buscable.

En **PE**, elige **Caja de texto** en el selector de herramientas. Haz clic para escribir o dibuja el área con el ratón. Arrastra el interior para mover la caja o la esquina inferior derecha para redimensionarla. Un clic sobre una caja de B-Library permite editarla, incluso al reabrir la copia. El texto se ajusta al ancho y alto disponibles.

Para rellenar un **AcroForm**, selecciona **Formulario** y pulsa un campo, o abre **Documento → Rellenar formulario de esta página…**. Recorre los controles con Tab, completa los valores y pulsa **Aplicar**. Se admiten texto, casillas, botones de opción y listas. **Ctrl+Z** deshace la edición y **Guardar copia…** conserva los valores en el PDF.
