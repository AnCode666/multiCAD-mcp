# Manual de usuario

Cómo usar multiCAD-mcp en el día a día, sin programar. [User guide in English](07-USER-GUIDE.md).

## Qué puedes hacer

- **Pedirle a tu asistente de IA que trabaje en tu CAD**: dibujar, editar, medir, ordenar capas, rellenar cajetines o exportar a Excel, con tus propias palabras.
- **Ver cualquier plano en el navegador**: abrir archivos DWG y DXF sin un CAD, con sus referencias externas e imágenes, apagar capas y medir estancias.

Funciona con AutoCAD, ZWCAD, GstarCAD y BricsCAD, en Windows. También puedes trabajar con archivos sin tener ninguno.

## Antes de empezar

1. Instala el servidor y añádelo a tu asistente, como explica el [README](https://github.com/AnCode666/multiCAD-mcp/blob/main/README.es-ES.md#instalación).
2. Reinicia el asistente.
3. Abre tu dibujo en el CAD, o ten a mano el archivo DWG o DXF.

Para comprobar que funciona, pregunta: *«¿Qué programas de CAD tengo y qué hay abierto?»*

## Pedir cosas al asistente

Escribe lo que quieres, con medidas y posiciones. Algunos ejemplos:

| Para... | Di... |
|---------|-------|
| Elegir el programa | «Usa BricsCAD» o «Hazlo sin CAD» |
| Abrir un archivo | «Abre C:\planos\casa.dwg» |
| Conocer un dibujo | «Resume este dibujo: unidades, tamaño y capas» |
| Dibujar | «Dibuja una habitación de 5 x 4 m en 0,0 en la capa MUROS» |
| Medir | «Dame la superficie de cada estancia de la capa ESTANCIAS, y el total» |
| Rotular | «Escribe el nombre y la superficie dentro de cada estancia» |
| Acotar | «Acota el exterior del edificio» |
| Cambiar textos | «Cambia "Hall" por "Recibidor" en todas las láminas» |
| Buscar errores | «Busca líneas duplicadas y objetos en la capa 0» |
| Limpiar | «Borra las capas que no se usan» |
| Hacer una lámina | «Haz una lámina A3 a 1:50 con cajetín y guárdala en PDF» |
| Exportar | «Exporta todos los objetos a Excel» |

Consejos:

- **Di las unidades.** Un dibujo hecho en metros puede estar marcado como milímetros. Comprueba la primera medida.
- **Di qué objetos**: por capa, por tipo, por color o «los que tengo seleccionados».
- **Pídele que te pregunte.** «Déjame marcar dónde va la puerta» espera tu clic en el CAD.
- **Deshacer**: «Deshaz el último cambio». Necesita un CAD.

El asistente trabaja en el dibujo que está activo en el CAD. Si cambias a otro a mano, él también cambia.

### Cuándo te pide permiso

Te pregunta antes de:

- Reemplazar otro archivo, o cerrar un dibujo sin guardar los cambios. Algunos asistentes no pueden mostrar esta pregunta, y entonces sigue sin preguntar.
- Ejecutar código AutoLISP. Siempre te enseña el código. Acéptalo solo si lo entiendes o te fías, porque también puede cambiar archivos.

### Dónde se guardan los archivos

En `Documents\multiCAD Exports` (tu carpeta Documentos), salvo que indiques otra carpeta permitida en la [configuración](https://github.com/AnCode666/multiCAD-mcp/blob/main/README.es-ES.md#configuración).

## El panel web

Pide *«Abre el panel web»*, o entra en `http://localhost:8888` con el asistente abierto. Sale en español si tu navegador lo está, y si no, en inglés.

![El panel con el plano de una casa y la superficie de una habitación](images/dashboard-es.png)

### Elegir qué ver

En el menú de la izquierda, debajo de «Plano»:

- **«Abrir archivo…»** abre cualquier archivo DWG o DXF de tu equipo. Solo se lee: no cambian ni el archivo ni los dibujos del CAD.
- **«Abiertos en el CAD»** es para los dibujos que tienes abiertos en un CAD. Elige el programa y después el dibujo. Pasa a ser el activo en el CAD, y ese programa es también el que usa el asistente.

La primera vez que abras un DWG, puede que la página te pida descargar CADCraft (97 MB), el programa que los lee.

### Ver el plano

- **Acercar y alejar** con la rueda, y **mover** arrastrando. «Encuadrar» lo muestra todo.
- **Modelo y presentaciones**: las pestañas de abajo.
- **Capas**: la lista de la derecha las apaga y enciende, solo en la página. Si el plano tiene referencias externas, imágenes, PDF o tablas de Excel enlazadas, sale su estructura: cada archivo dentro del que lo contiene. Al apagar una referencia se apaga todo lo que tiene dentro. Lo que la página no dibuja lleva la marca «no se dibuja».
- **Medir**: en el modelo, haz clic dentro de un contorno cerrado para ver su superficie y su perímetro.
- **Archivos enlazados**: también se ven las imágenes y las referencias externas. Se buscan en la ruta que guarda el plano, absoluta o relativa, y después en la carpeta del plano. Los PDF no se dibujan. Si falta algo, un aviso a la derecha dice qué. Con muchas referencias grandes, la primera vez puede tardar un minuto o más; las siguientes, unos segundos.
- **Compartir**: «Descargar HTML» guarda una página que cualquiera puede abrir sin un CAD.

### Las otras secciones

| Sección | Qué contiene |
|---------|--------------|
| «Resumen» | Cuántos objetos, capas y bloques hay |
| «Entidades» | Los objetos por tipo, con su capa, color y medidas |
| «Capas» | Las capas, su color y si están visibles |
| «Bloques» | Los bloques y cuántas veces se usa cada uno |
| «Consola» | Lo que hace el servidor, y sus errores |

«Exportar» escribe un Excel del dibujo que estás viendo.

### Cuándo se actualiza

- Si el asistente cambia el dibujo del CAD, sola, en unos segundos.
- Si lo cambias tú a mano, pulsa «Refrescar».
- Si cambia un archivo, ábrelo otra vez con «Abrir archivo…».

## Trabajar sin CAD

Di *«Hazlo sin CAD»*. El asistente dibuja y edita directamente archivos DXF y DWG.

- Pídele que guarde: lo que no se guarda se pierde al cerrar el asistente.
- Un DWG que abres nunca se reemplaza: se guarda con otro nombre.
- No hay deshacer, ni capturas de pantalla, ni AutoLISP.

## Problemas habituales

| Qué pasa | Qué hacer |
|----------|-----------|
| Dice que no hay ningún CAD abierto | Abre el CAD, o pide el trabajo sin él |
| El CAD no responde | Puede que te esté esperando. Cierra las ventanas que tenga abiertas, como un aviso de versión de prueba, y pulsa Esc |
| La página no muestra un cambio | Pulsa «Refrescar» |
| «Falta parte del dibujo» | El archivo no se ha podido leer entero, y puede estar dañado. Prueba a abrirlo en el CAD |
| Una ventana de una presentación sale vacía | No mira desde arriba. Esas no se muestran |
| «Faltan archivos enlazados» | Pon los archivos en la ruta que guarda el plano, o junto al plano, y ábrelo otra vez |
| Un plano grande tarda en abrirse | La primera vez se leen todas sus referencias. Las siguientes tarda segundos |
| El dibujo se ve diminuto | Hay algo muy lejos del resto. Acércate con la rueda |
| Una superficie sale muchísimo mayor o menor | Las unidades del dibujo están mal. Dile al asistente las reales |
| AutoCAD pregunta si guardas un DXF que no has tocado | Al leerlo para la página puede quedar marcado como modificado. Puedes decir que no |

Si avisas de un problema, añade las líneas de la «Consola».
