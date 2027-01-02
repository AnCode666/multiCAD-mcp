// What the page shows: a file that the user opens, or a drawing that is open in a CAD.

const NO_DRAWING = { connected: false, cad_type: 'None', current_drawing: 'None' };
const CAD_NAMES = { autocad: 'AutoCAD', zwcad: 'ZWCAD', gcad: 'GstarCAD', bricscad: 'BricsCAD', dxf: 'Sin CAD' };
const CAD_STATES = {
    'open': 'abierto', 'open, but busy': 'abierto, ocupado', 'installed': 'cerrado', 'not installed': 'no instalado'
};
const cadName = cad => t(CAD_NAMES[cad] || cad);

let cadStatus = { ...NO_DRAWING, drawings: [], file: null }; // What the server says
let cadOptions = [];
let source = 'cad'; // Or 'file'

/** Address of the data of the drawing that the page shows. */
function drawingUrl(what, params = {}) {
    return `/api/cad/${what}?${new URLSearchParams({ source, ...params })}`;
}

function setupDrawings() {
    const input = document.getElementById('file-input');
    document.getElementById('open-file').addEventListener('click', () => {
        if (cadStatus.can_choose) openDrawing('', chooseFile);
        else input.click(); // The page is in another computer: only that file arrives
    });
    input.addEventListener('change', () => {
        const [file] = input.files;
        if (file) openFile(file).finally(() => { input.value = ''; }); // To open it again
    });
    document.getElementById('cad-selector').addEventListener('change', handleCadSwitch);
}

/** Keep what the server says, and decide which drawing is shown. */
function showStatus(status) {
    cadStatus = status;
    const wanted = sessionStorage.getItem('source') || (status.connected ? 'cad' : 'file');
    source = wanted === 'file' && status.file ? 'file' : 'cad';
    shown = source === 'cad' ? status : {
        ...status.file, connected: true, cad_type: t('Archivo'), current_drawing: status.file.name
    };
}

/** Show the file, or the active drawing of the CAD. */
async function showSource(wanted) {
    sessionStorage.setItem('source', wanted);
    await refreshData();
    switchPanel('plan');
}

// ----- Files -----

function openFile(file) {
    if (!/\.(dwg|dxf)$/i.test(file.name)) {
        showToast(t('Solo se pueden abrir archivos DWG y DXF'), 'error');
        return Promise.resolve();
    }
    return openDrawing(file.name, () => sendFile(file));
}

/**
 * Show the file that the server opens.
 * @param {string} name - If it is known.
 * @param {Function} open - Asks the server, and returns its answer. Gets whether it is the second time.
 */
async function openDrawing(name, open) {
    const button = document.getElementById('open-file');
    button.disabled = true;
    button.textContent = t('Abriendo…');
    try {
        let result = await open(false);
        if (result.needs_converter && await installConverter()) result = await open(true);
        else if (result.needs_converter) return;
        if (result.cancelled) return;
        name = result.name || name;
        if (!result.success) throw new Error(result.error);
        await showSource('file');
        showToast(t('{name} abierto', { name }), 'success');
    } catch (err) {
        console.error('Open file error:', err);
        showToast(t('No se pudo leer {name}. Puede estar dañado: el motivo está en la Consola.', { name }), 'error');
    } finally {
        button.disabled = false;
        button.textContent = t('Abrir archivo…');
    }
}

/** Ask in a window of Windows. So the server knows the folder, and finds the references. */
async function chooseFile(again) {
    const params = new URLSearchParams({ title: t('Abrir archivo…'), again });
    const res = await fetch(`/api/file/choose?${params}`, { method: 'POST' });
    return res.json();
}

async function sendFile(file) {
    const res = await fetch(`/api/file?${new URLSearchParams({ name: file.name })}`, { method: 'POST', body: file });
    return res.json();
}

/** Ask before downloading what reads DWG files. Returns whether it is ready. */
async function installConverter() {
    const question = t('Para abrir archivos DWG hace falta CADCraft, o actualizarlo. ¿Descargarlo ahora (97 MB)?');
    if (!confirm(question)) return false;
    document.getElementById('open-file').textContent = t('Descargando CADCraft…');
    const result = await (await fetch('/api/file/converter', { method: 'POST' })).json();
    if (!result.success) throw new Error(result.error);
    return true;
}

/** Add to the notice of the plan what reads the references that are DWG files. */
function offerConverter(notice) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn-sm';
    button.textContent = t('Instalar CADCraft para verlos');
    button.addEventListener('click', async () => {
        button.disabled = true;
        try {
            if (!await installConverter()) return;
            if (source === 'file') await openDrawing(shown.current_drawing, () => chooseFile(true));
            else await refreshNow();
        } catch (err) {
            showToast(t('No se pudo descargar CADCraft: {error}', { error: err.message }), 'error');
        } finally {
            button.disabled = false;
            document.getElementById('open-file').textContent = t('Abrir archivo…');
        }
    });
    notice.append(button);
}

// ----- CAD -----

async function loadCadOptions() {
    try {
        cadOptions = (await (await fetch('/api/cad/options')).json()).options;
    } catch (err) {
        console.error('CAD options error:', err);
    }
    populateCadSelector();
}

function populateCadSelector() {
    const selector = document.getElementById('cad-selector');
    if (!cadOptions.length) return;
    const current = cadStatus.connected ? cadStatus.cad_type : '';
    const none = new Option(t('Elige un CAD'), '');
    none.disabled = true;
    selector.replaceChildren(...(current ? [] : [none]), ...cadOptions.map(({ cad, state }) => {
        const label = cad === current ? 'conectado' : CAD_STATES[state] || '';
        const option = new Option(cadName(cad) + (label ? ` · ${t(label)}` : ''), cad);
        option.disabled = state === 'not installed';
        return option;
    }));
    selector.value = current;
    selector.disabled = false;
}

/** Change the CAD of the page and of the assistant. */
async function handleCadSwitch(e) {
    const selector = e.target;
    const cad = selector.value;
    selector.blur(); // Or autoRefresh would wait for it
    const isClosed = cadOptions.find(option => option.cad === cad)?.state === 'installed';
    if (isClosed && !confirm(t('{cad} está cerrado. ¿Quieres abrirlo? Puede tardar un minuto.', { cad: cadName(cad) }))) {
        populateCadSelector();
        return;
    }
    selector.disabled = true;
    showToast(t(isClosed ? 'Abriendo {cad}…' : 'Cambiando a {cad}…', { cad: cadName(cad) }), 'info');
    try {
        const result = await postJson('/api/cad/choose', { cad });
        if (!result.success) throw new Error(result.error);
        await showSource('cad');
        showToast(t('Conectado a {cad}', { cad: cadName(cad) }), 'success');
    } catch (err) {
        showToast(t('No se pudo usar {cad}: {error}', { cad: cadName(cad), error: err.message }), 'error');
    } finally {
        await loadCadOptions();
    }
}

/** Show a drawing of the CAD, which makes it the active one. */
async function chooseDrawing(name) {
    const list = document.getElementById('drawing-list');
    list.inert = true;
    try {
        if (name !== cadStatus.current_drawing) {
            const result = await postJson('/api/cad/switch_drawing', { drawing_name: name });
            if (!result.success) throw new Error(result.error);
        } else if (source === 'file') {
            await refreshNow(false); // The tools may have changed it meanwhile
        }
        await showSource('cad');
    } catch (err) {
        showToast(t('No se pudo mostrar {name}: {error}', { name, error: err.message }), 'error');
    } finally {
        list.inert = false;
    }
}

async function postJson(url, data) {
    const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data)
    });
    return res.json();
}

// ----- Menu -----

function renderDrawings() {
    const entry = (name, isShown, action) => {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'drawing-entry';
        button.textContent = button.title = name;
        if (isShown) button.setAttribute('aria-current', 'true');
        button.addEventListener('click', action);
        return button;
    };
    const { file, connected, drawings, current_drawing: current } = cadStatus;
    document.getElementById('file-entry').replaceChildren(
        ...(file ? [entry(file.name, source === 'file', () => showSource('file'))] : [])
    );
    document.getElementById('drawing-list').replaceChildren(
        ...(connected ? drawings : []).map(name =>
            entry(name, source === 'cad' && name === current, () => chooseDrawing(name)))
    );
    if (!document.getElementById('cad-selector').disabled) populateCadSelector();
    document.getElementById('status-dot').classList.toggle('online', connected);
    const warning = document.getElementById('plan-warning');
    warning.hidden = source !== 'file' || !file.warning;
    warning.title = warning.hidden ? '' : file.warning;
    setText('status-text', t(connected ? 'CAD conectado' : 'Sin CAD'));
}
