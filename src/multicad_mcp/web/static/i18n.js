// The texts of the page are written in Spanish. In any other language, they are shown in English.

const LANGUAGE = (navigator.languages || [navigator.language]).find(name => /^(es|en)\b/i.test(name))?.slice(0, 2).toLowerCase() || 'en';
const LOCALE = LANGUAGE === 'es' ? 'es-ES' : undefined; // Numbers, as the browser writes them

const ENGLISH = {
    // Menu and top bar
    'Plano': 'Drawing',
    'Resumen': 'Summary',
    'Entidades': 'Entities',
    'Capas': 'Layers',
    'Bloques': 'Blocks',
    'Consola': 'Console',
    'Abrir archivo…': 'Open file…',
    'Abriendo…': 'Opening…',
    'Abiertos en el CAD': 'Open in the CAD',
    'Buscando CAD…': 'Looking for a CAD…',
    'Elige un CAD': 'Choose a CAD',
    'Sin CAD': 'No CAD',
    'CAD conectado': 'CAD connected',
    'Exportar': 'Export',
    'Refrescar': 'Refresh',
    'conectado': 'connected',
    'abierto': 'open',
    'abierto, ocupado': 'open, busy',
    'cerrado': 'closed',
    'no instalado': 'not installed',
    'Archivo': 'File',
    // Files and CAD
    'Solo se pueden abrir archivos DWG y DXF': 'Only DWG and DXF files can be opened',
    '{name} abierto': '{name} opened',
    'No se pudo leer {name}. Puede estar dañado: el motivo está en la Consola.': '{name} could not be read. It may be damaged: the reason is in the Console.',
    'Para abrir archivos DWG hace falta CADCraft, o actualizarlo. ¿Descargarlo ahora (97 MB)?': 'Opening DWG files needs CADCraft, or a newer version of it. Download it now (97 MB)?',
    'Instalar CADCraft para verlos': 'Install CADCraft to see them',
    'No se pudo descargar CADCraft: {error}': 'CADCraft could not be downloaded: {error}',
    'Descargando CADCraft…': 'Downloading CADCraft…',
    '{cad} está cerrado. ¿Quieres abrirlo? Puede tardar un minuto.': '{cad} is closed. Do you want to open it? It can take a minute.',
    'Abriendo {cad}…': 'Opening {cad}…',
    'Cambiando a {cad}…': 'Changing to {cad}…',
    'Conectado a {cad}': 'Connected to {cad}',
    'No se pudo usar {cad}: {error}': '{cad} could not be used: {error}',
    'No se pudo mostrar {name}: {error}': '{name} could not be shown: {error}',
    'Falta parte del dibujo: no se ha podido leer todo el archivo, que puede estar dañado.': 'Part of the drawing is missing: the file could not be read completely, and may be damaged.',
    // Messages
    'Para ver los cambios del archivo, ábrelo otra vez': 'To see the changes of the file, open it again',
    'Datos actualizados': 'Data updated',
    'Error de refresco': 'The data could not be updated',
    'Error de conexión': 'The server does not answer',
    'El dibujo puede haber cambiado. Pulsa Refrescar para verlo': 'The drawing may have changed. Press Refresh to see it',
    'Exportación completada con éxito': 'Exported',
    'Error al exportar: {error}': 'It could not be exported: {error}',
    'Error de conexión al exportar': 'It could not be exported: the server does not answer',
    // Drawing
    'Sin dibujo': 'No drawing',
    'Cargando dibujo…': 'Loading the drawing…',
    'Abre un archivo DWG o DXF, o elige un dibujo del CAD, en el menú de la izquierda': 'Open a DWG or DXF file, or choose a drawing of the CAD, in the menu on the left',
    'No se pudo mostrar el dibujo: {error}': 'The drawing could not be shown: {error}',
    '⤓ Descargar HTML': '⤓ Download HTML',
    'No se pudo descargar el plano': 'The drawing could not be downloaded',
    'Modelo': 'Model',
    'Modelo y presentaciones': 'Model and layouts',
    'Acercar': 'Zoom in',
    'Alejar': 'Zoom out',
    'Encuadrar': 'Fit',
    'Ver todo el dibujo': 'See the whole drawing',
    'Todas': 'All',
    'Ninguna': 'None',
    'Mostrar todas las capas': 'Show all the layers',
    'Ocultar todas las capas': 'Hide all the layers',
    'no se dibuja': 'not drawn',
    'Mostrar las capas de {name}': 'Show the layers of {name}',
    'Haz clic dentro de un recinto cerrado para ver su superficie.': 'Click inside a closed outline to see its area.',
    'Para ver la superficie de un recinto, ve a la pestaña Modelo.': 'To see the area of an outline, go to the Model tab.',
    'El dibujo está vacío.': 'The drawing is empty.',
    'El dibujo no tiene nada más.': 'The drawing has nothing else.',
    'Faltan archivos enlazados, que aquí no se dibujan:': 'Linked files are missing, as they are not drawn here:',
    'Recinto': 'Outline',
    'Superficie': 'Area',
    'Perímetro': 'Perimeter',
    'ud.': 'units',
    // Summary and lists
    'Aplicación CAD': 'CAD program',
    'Dibujo activo': 'Drawing',
    'Entidades por tipo': 'Entities by type',
    'Sin entidades': 'No entities',
    'Sin capas': 'No layers',
    'Sin bloques': 'No blocks',
    'Sin entidades disponibles': 'No entities',
    'Sin capas disponibles': 'No layers',
    'Sin bloques disponibles': 'No blocks',
    'No hay datos de capas disponibles': 'No layers',
    'No hay bloques disponibles': 'No blocks',
    'No hay entidades de este tipo en la página actual.': 'There are no entities of this type in this page.',
    'Cargando datos...': 'Loading...',
    'Buscar entidad...': 'Find an entity...',
    'Filtrar capas...': 'Filter layers...',
    'Buscar bloques...': 'Find blocks...',
    'Todas las capas': 'All the layers',
    '↕ Expandir': '↕ Expand',
    '↕ Colapsar': '↕ Collapse',
    '{count} entidades totales': '{count} entities in total',
    '{count} capas': '{count} layers',
    '{count} bloques': '{count} blocks',
    'Pág. {page} de {total}': 'Page {page} of {total}',
    'Capa': 'Layer',
    'Estado': 'State',
    'Visible': 'Visible',
    'Oculta': 'Hidden',
    'Instancias': 'Insertions',
    'ent.': 'ent.',
    'ins.': 'ins.',
    'Longitud / Radio': 'Length / Radius',
    'Área': 'Area',
    '[SISTEMA] Dashboard iniciado.': '[SYSTEM] Dashboard started.',
    // Types of entities
    'Desconocido': 'Unknown',
    'Polilínea': 'Polyline',
    'Círculo': 'Circle',
    'Arco': 'Arc',
    'Línea': 'Line',
    'Texto': 'Text',
    'Bloque': 'Block',
    'Cota': 'Dimension',
    'Punto': 'Point',
    'Sombreado': 'Hatch',
    'Sólido 3D': '3D solid'
};

/** Return a text in the language of the page, with the values of its {names}. */
function t(text, values = {}) {
    const message = LANGUAGE === 'es' ? text : ENGLISH[text] ?? text;
    return message.replace(/\{(\w+)\}/g, (name, key) => values[key] ?? name);
}

/** Translate what the HTML of the page already has. */
function translatePage() {
    document.documentElement.lang = LANGUAGE;
    if (LANGUAGE === 'es') return;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
        const node = walker.currentNode;
        const text = node.data.trim();
        if (text && node.parentElement.tagName !== 'SCRIPT') node.data = node.data.replace(text, () => t(text));
    }
    for (const name of ['placeholder', 'aria-label']) {
        document.querySelectorAll(`[${name}]`).forEach(element => {
            element.setAttribute(name, t(element.getAttribute(name)));
        });
    }
}
