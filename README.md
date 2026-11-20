# B-Reader

Lector de PDF y cómics CBR/CBZ para Windows. Abre el ejecutable y arrastra un libro a la ventana, o pulsa **Abrir…**. La biblioteca muestra las tres últimas lecturas con su página guardada. Durante la lectura, el botón **Biblioteca** vuelve a esa vista. El menú **Recientes** recupera las últimas diez lecturas. Cada archivo conserva su página al volver a abrirlo desde la misma ubicación.

El tema **Astro Skull** combina una portada ilustrada de ciencia ficción, un emblema de casco y calavera, y controles verde pátina con iconos de lectura. Las tarjetas de lecturas recientes muestran la portada y la última página guardada. Desde **Buscar escenas en la biblioteca** puedes buscar por nombre entre los marcadores de todos los archivos guardados, aunque no figuren en Recientes. Un clic en el resultado abre el cómic en la página marcada con sus preferencias de lectura. **Ctrl+F** enfoca la búsqueda de la biblioteca o la del cómic, según la vista.

Al crear o editar un marcador, puedes añadir varias etiquetas separadas por comas (por ejemplo, *Batalla, Favoritos*). En la biblioteca, el selector **Todas las etiquetas** permite elegir una etiqueta de cualquier cómic. En el panel de marcadores solo aparecen las del archivo abierto. El filtro funciona por sí solo, incluso con escenas sin nombre, y se puede combinar con la búsqueda por nombre. Vuelve a **Todas las etiquetas** para quitar el filtro.

La interfaz está hecha con PySide6 (Qt Widgets). Astro Skull se aplica a la biblioteca, el lector, los menús y los diálogos. En Windows 11, la barra de título nativa usa la paleta del lector.

## Organizar y centralizar

**Mi colección** reúne los accesos internos a PDF, CBR y CBZ. Puedes importar archivos o el árbol de una carpeta desde **Importar / Exportar**, crear carpetas y subcarpetas virtuales y usar **Agrupar en…** con varios archivos seleccionados. Un doble clic abre el libro. Las vistas disponibles son lista, detalles e íconos grandes, medianos o pequeños. **Quitar acceso** conserva el original en Windows.

En la barra lateral, **Mi lista** reúne los títulos que quieres leer, **Favoritos** guarda tus elecciones y **Recientes** ordena las lecturas por su última apertura o avance. Selecciona uno o más títulos y abre **Gestionar** o haz clic derecho para añadirlos o quitarlos de cada lista. El mismo título puede estar en ambas listas y conservar su carpeta virtual.

Desde **Recientes** puedes retirar lecturas concretas o elegir **Gestionar → Vaciar recientes…**. El menú de la barra y las tarjetas de **Continuar leyendo** reflejan el cambio. Al reabrir el libro, vuelve a Recientes en la página guardada. **Quitar acceso de la biblioteca…** retira el acceso de su carpeta y de los tres listados. El archivo, sus marcadores y el progreso se conservan.

Selecciona una carpeta virtual (o la raíz para toda la colección) y pulsa **Importar / Exportar → Centralizar en…**. El selector nativo de Windows pide la carpeta de destino. La vista previa muestra las carpetas y cada movimiento antes de confirmar. Para *Serie 1*, el resultado será `Destino/Serie 1`, con sus subcarpetas. Los archivos con nombres repetidos reciben un sufijo numérico. Cada movimiento completado actualiza historial, preferencias y marcadores. Si detienes el proceso, los archivos ya trasladados permanecen en el destino y puedes volver a centralizar el resto.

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

El indicador verde pátina muestra el avance por el libro. F11 oculta la cabecera para dejar más espacio a la página. Una caché de hasta ocho vistas y 64 MiB por libro agiliza el regreso a páginas ya renderizadas.

El zoom se aplica sobre el ajuste elegido. En los cómics se ordenan las imágenes por nombre y número para que la página 2 aparezca antes que la 10. Admite JPEG, PNG, WebP, BMP, TIFF y GIF. El historial se guarda en `%LOCALAPPDATA%\B-Reader`.

## Generar el ejecutable

En Windows x64 con Python 3.13 y UnRAR de RARLAB, ejecuta desde esta carpeta con PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

El script crea un entorno local, instala las versiones de `requirements.txt` y genera **dist\B-Reader.exe**. Busca UnRAR en la instalación estándar de WinRAR. Para otra ubicación, agrega `-Unrar "D:\Herramientas\UnRAR.exe"` al comando. El ejecutable incluye Python, PDFium y UnRAR para poder copiarlo a otro equipo Windows x64.

Para ejecutar desde el código después de compilar:

```powershell
.\.venv\Scripts\python.exe reader.py
```

PDFium renderiza los PDF. Pillow procesa las imágenes. El soporte CBR usa rarfile y el descompresor UnRAR de RARLAB. [UnRAR para Windows](https://www.rarlab.com/rar_add.htm) · [Condiciones de RARLAB](https://www.rarlab.com/license.htm).
