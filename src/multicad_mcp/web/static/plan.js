// Drawing viewer. It only needs i18n.js, so that a downloaded plan can include both.

/**
 * Show a drawing that can be moved, zoomed and queried.
 * @param {HTMLElement} host - Element to fill.
 * @param {object} plan - What /api/cad/plan returns.
 * @param {object} [previous] - State of the viewer that this one replaces.
 * @returns {{state: Function, close: Function}}
 */
function createPlan(host, plan, previous) {
    const LARGE = 300000; // Characters. Above this, moving only shifts the last image
    const REST_MS = 150;
    const CLICK_PX = 4;
    const WHOLE = [0, 0, 1]; // The place of what counts from the corner of the plan
    const NEAR = 2; // Pixels of each unit. Above this, numbers from that corner are not exact enough
    const TINY_PX = 3; // A filled area below this, such as a letter, is only a spot
    const FILE = 'file:'; // Instead of a layer: what comes from a linked file

    const make = (tag, className, text) => {
        const element = document.createElement(tag);
        if (className) element.className = className;
        if (text !== undefined) element.textContent = text;
        return element;
    };
    const button = (text, title, action) => {
        const element = make('button', 'plan-button', text);
        element.type = 'button';
        element.title = title;
        element.setAttribute('aria-label', title);
        element.addEventListener('click', action);
        return element;
    };
    const number = value => value.toLocaleString(LOCALE, { maximumFractionDigits: 3 });

    const stage = make('div', 'plan-stage');
    const canvas = make('canvas');
    const tools = make('div', 'plan-tools');
    const side = make('aside', 'plan-side');
    const info = make('div', 'plan-info');
    const list = make('div', 'plan-layers');
    info.setAttribute('aria-live', 'polite');
    stage.style.background = plan.background;
    stage.append(canvas, tools);
    if (plan.missing.length) {
        const names = make('ul');
        names.append(...plan.missing.map(name => make('li', '', name)));
        const notice = make('div', 'plan-missing');
        notice.setAttribute('role', 'status');
        notice.append(make('strong', '', t('Faltan archivos enlazados, que aquí no se dibujan:')), names);
        side.append(notice);
    }
    side.append(info, list);
    host.replaceChildren(stage, side);
    host.classList.add('plan');

    const shapes = plan.shapes.map(shape => ({
        ...shape,
        paths: shape.paths.map((text, i) => ({ text, box: shape.boxes[i], place: shape.places[i] }))
    }));
    const isLarge = plan.shapes.reduce(
        (total, shape) => shape.paths.reduce((sum, path) => sum + path.length, total), 0
    ) > LARGE;
    let loaded = 0;
    const pictures = new Map(Object.entries(plan.images).map(([key, data]) => {
        const picture = new Image();
        picture.onload = () => {
            cancelAnimationFrame(loaded);
            loaded = requestAnimationFrame(() => paint(true)); // Once for all of them
        };
        picture.src = data;
        return [key, picture];
    }));
    const outlines = plan.outlines.map(outline => ({ ...outline, shape: new Path2D(outline.path) }));
    const hidden = new Set(previous ? previous.hidden : []);
    const open = new Map(previous ? previous.open : []); // Branch of the tree of layers -> if it is open
    let boxes = []; // Of that tree, with the layers of each one
    const context = canvas.getContext('2d');
    const image = document.createElement('canvas'); // Last complete drawing
    let imageView = null;
    let view = null; // {x, y, scale}: position of the corner of the plan, in pixels
    let restTimer = 0;
    let frame = 0;
    let selected = null;

    if (previous && previous.name === plan.name && previous.layout === plan.layout
        && String(previous.size) === String(plan.size)) {
        view = previous.view;
    }

    // ----- Drawing -----

    function render() {
        const target = image.getContext('2d');
        image.width = canvas.width;
        image.height = canvas.height;
        moveTo(target, WHOLE);
        // From far all the pieces have the same place: a browser draws them together, much faster
        const isNear = view.scale > NEAR;
        target.lineCap = target.lineJoin = 'round';
        const pixel = (window.devicePixelRatio || 1) / view.scale;
        const left = -view.x / view.scale, top = -view.y / view.scale;
        const right = left + canvas.width / view.scale, bottom = top + canvas.height / view.scale;
        const tiny = TINY_PX / view.scale;
        for (const shape of shapes) {
            if (hidden.has(shape.layer)) continue;
            if (shape.image) {
                drawPicture(target, shape);
                continue;
            }
            target.fillStyle = target.strokeStyle = shape.color;
            const margin = Math.max(1, shape.weight * 3) * pixel;
            for (const piece of shape.paths) {
                const [x1, y1, x2, y2] = piece.box;
                if (x2 + margin < left || x1 - margin > right || y2 + margin < top || y1 - margin > bottom) continue;
                if (!shape.weight && x2 - x1 < tiny && y2 - y1 < tiny) {
                    target.globalAlpha = 0.5;
                    target.fillRect(x1, y1, x2 - x1, y2 - y1);
                    target.globalAlpha = 1;
                    continue;
                }
                if (isNear) moveTo(target, piece.place);
                target.lineWidth = isNear ? margin * piece.place[2] : margin;
                if (shape.weight) target.stroke(shapeOf(piece, isNear));
                else target.fill(shapeOf(piece, isNear), 'evenodd');
                if (isNear) moveTo(target, WHOLE);
            }
        }
        if (selected && !hidden.has(selected.layer)) {
            target.fillStyle = 'rgba(56, 189, 248, 0.25)';
            target.strokeStyle = '#38bdf8';
            target.lineWidth = 3 * pixel;
            target.fill(selected.shape);
            target.stroke(selected.shape);
        }
        imageView = { ...view };
    }

    /** The numbers of a path count from its place, so that what is small keeps its form. */
    function moveTo(target, [left, top, steps]) {
        const scale = view.scale / steps;
        target.setTransform(scale, 0, 0, scale, view.x + left * view.scale, view.y + top * view.scale);
    }

    /**
     * Most of a large drawing may never be seen: its paths are read when they are.
     * @param {boolean} isNear - Count from the place of the piece, and not from the corner.
     */
    function shapeOf(piece, isNear) {
        const kept = isNear ? 'near' : 'far';
        if (!piece[kept]) {
            piece[kept] = new Path2D(piece.text);
            const [left, top, steps] = piece.place;
            if (!isNear && (left || top || steps !== 1)) {
                const path = new Path2D();
                path.addPath(piece[kept], new DOMMatrix([1 / steps, 0, 0, 1 / steps, left, top]));
                piece[kept] = path;
            }
        }
        return piece[kept];
    }

    function drawPicture(target, shape) {
        const picture = pictures.get(shape.image);
        if (!picture.naturalWidth) return; // Not ready yet
        for (const piece of shape.paths) {
            target.save();
            target.clip(shapeOf(piece, false), 'evenodd');
            target.transform(...shape.matrix);
            target.globalAlpha = shape.opacity;
            target.drawImage(picture, 0, 0, ...shape.size);
            target.restore();
        }
    }

    function paint(complete) {
        frame = 0;
        if (!view || !canvas.width || !canvas.height) return;
        if (complete || !imageView || !isLarge) render();
        else {
            clearTimeout(restTimer);
            restTimer = setTimeout(() => paint(true), REST_MS);
        }
        const ratio = view.scale / imageView.scale;
        context.setTransform(1, 0, 0, 1, 0, 0);
        context.clearRect(0, 0, canvas.width, canvas.height);
        context.setTransform(
            ratio, 0, 0, ratio, view.x - imageView.x * ratio, view.y - imageView.y * ratio
        );
        context.drawImage(image, 0, 0);
    }

    function move() {
        if (!frame) frame = requestAnimationFrame(() => paint(false));
    }

    function fit() {
        const [width, height] = plan.size.map(length => Math.max(length, 1));
        const scale = 0.92 * Math.min(canvas.width / width, canvas.height / height);
        view = {
            scale,
            x: (canvas.width - width * scale) / 2,
            y: (canvas.height - height * scale) / 2
        };
        paint(true);
    }

    function zoom(factor, x = canvas.width / 2, y = canvas.height / 2) {
        if (!view) return;
        const scale = Math.min(Math.max(view.scale * factor, 1e-5), 100);
        const ratio = scale / view.scale;
        view = { scale, x: x - (x - view.x) * ratio, y: y - (y - view.y) * ratio };
        move();
    }

    // ----- Mouse and touch -----

    const position = event => {
        const box = canvas.getBoundingClientRect();
        const pixels = canvas.width / box.width;
        return [(event.clientX - box.left) * pixels, (event.clientY - box.top) * pixels];
    };
    let drag = null;

    canvas.addEventListener('wheel', event => {
        event.preventDefault();
        zoom(Math.exp(-event.deltaY * (event.deltaMode ? 0.05 : 0.0015)), ...position(event));
    }, { passive: false });
    canvas.addEventListener('pointerdown', event => {
        if (!view) return;
        canvas.setPointerCapture(event.pointerId);
        const [x, y] = position(event);
        drag = { x, y, view: { ...view }, moved: false };
    });
    canvas.addEventListener('pointermove', event => {
        if (!drag) return;
        const [x, y] = position(event);
        if (!drag.moved && Math.hypot(x - drag.x, y - drag.y) < CLICK_PX) return;
        drag.moved = true;
        view = { ...view, x: drag.view.x + x - drag.x, y: drag.view.y + y - drag.y };
        move();
    });
    canvas.addEventListener('pointerup', event => {
        if (drag && !drag.moved) select(...position(event));
        drag = null;
    });
    canvas.addEventListener('pointercancel', () => { drag = null; });

    // ----- Information -----

    function select(x, y) {
        const planX = (x - view.x) / view.scale;
        const planY = (y - view.y) / view.scale;
        context.setTransform(1, 0, 0, 1, 0, 0);
        selected = outlines.find(outline => // The smallest ones are first
            !hidden.has(outline.layer) && context.isPointInPath(outline.shape, planX, planY)
        ) || null;
        showInfo();
        paint(true);
    }

    function showInfo() {
        if (!selected) {
            let hint = t('Haz clic dentro de un recinto cerrado para ver su superficie.');
            if (plan.layout) hint = t('Para ver la superficie de un recinto, ve a la pestaña Modelo.');
            else if (!plan.shapes.length && plan.missing.length) hint = t('El dibujo no tiene nada más.');
            else if (!plan.shapes.length) hint = t('El dibujo está vacío.');
            info.replaceChildren(make('p', 'plan-hint', hint));
            return;
        }
        const units = plan.units || t('ud.');
        const rows = [
            [t('Superficie'), `${number(selected.area)} ${units}²`],
            [t('Perímetro'), `${number(selected.perimeter)} ${units}`],
            [t('Capa'), selected.layer],
            ['Handle', selected.handle]
        ];
        if (plan.metres && plan.metres !== 1) {
            rows.splice(1, 0, ['', `${number(selected.area * plan.metres ** 2)} m²`]);
        }
        const table = make('dl');
        rows.forEach(([name, value]) => table.append(make('dt', '', name), make('dd', '', value)));
        info.replaceChildren(make('strong', '', selected.name || t('Recinto')), table);
    }

    function showLayers() {
        const all = make('div', 'plan-all');
        const set = visible => {
            hidden.clear();
            if (!visible) plan.layers.forEach(layer => hidden.add(layer));
            showLayers();
            paint(true);
        };
        all.append(
            button(t('Todas'), t('Mostrar todas las capas'), () => set(true)),
            button(t('Ninguna'), t('Ocultar todas las capas'), () => set(false))
        );
        const place = (path, name) => ({ path, name, layers: [], files: [], notDrawn: [], inside: new Map() });
        const tree = place('', plan.name);
        const find = text => { // Such as topo|sub|WALLS: the references, and its name
            const names = text.split('|');
            const name = names.pop();
            return [name, names.reduce((parent, reference) => {
                const path = `${parent.path}${reference}|`;
                if (!parent.inside.has(reference)) {
                    parent.inside.set(reference, place(path, reference));
                }
                return parent.inside.get(reference);
            }, tree)];
        };
        plan.layers.forEach(layer => {
            const [name, owner] = find(layer);
            if (name.startsWith(FILE)) owner.files.push({ layer, name: name.slice(FILE.length) });
            else owner.layers.push({ layer, name });
        });
        plan.not_drawn.forEach(text => {
            const [name, owner] = find(text);
            owner.notDrawn.push(name);
        });
        boxes = [];
        list.replaceChildren(all, ...(hasFiles(tree) ? [showReference(tree)] : tree.layers.map(showLayer)));
        showChecks();
    }

    function checkbox(layers) {
        const box = make('input');
        box.type = 'checkbox';
        box.addEventListener('change', () => {
            layers.forEach(layer => box.checked ? hidden.delete(layer) : hidden.add(layer));
            showChecks();
            paint(true);
        });
        boxes.push({ box, layers });
        return box;
    }

    function showChecks() {
        boxes.forEach(({ box, layers }) => {
            const off = layers.filter(layer => hidden.has(layer)).length;
            box.checked = off < layers.length;
            box.indeterminate = off > 0 && off < layers.length;
        });
    }

    function showLayer({ layer, name }) {
        const label = make('label');
        label.append(checkbox([layer]), make('span', '', name));
        label.title = name;
        return label;
    }

    const hasFiles = ({ files, notDrawn, inside }) => files.length + notDrawn.length + inside.size > 0;

    function showFile(file) {
        const row = showLayer(file);
        row.className = 'plan-file';
        return row;
    }

    function showNotDrawn(name) {
        const row = make('div', 'plan-file plan-not-drawn');
        row.title = name;
        row.append(make('span', '', name), make('small', '', t('no se dibuja')));
        return row;
    }

    /** Show the drawing or a reference, with its layers and the files linked in it. */
    function showReference(owner) {
        const { path, name, layers, files, notDrawn, inside } = owner;
        const rows = layers.map(showLayer);
        const all = plan.layers.filter(layer => layer.startsWith(path));
        if (!hasFiles(owner)) return showBranch(path, name, all, rows, false);
        const branches = [
            ...[...inside.values()].map(showReference), ...files.map(showFile), ...notDrawn.map(showNotDrawn)
        ];
        if (rows.length) {
            const own = showBranch(`${path}|`, t('Capas'), layers.map(({ layer }) => layer), rows, false);
            own.classList.add('plan-own');
            branches.unshift(own);
        }
        return showBranch(path, name, all, branches, true); // All the references are seen
    }

    function showBranch(key, name, layers, rows, isOpen) {
        const branch = make('details');
        const title = make('summary');
        const box = checkbox(layers);
        box.setAttribute('aria-label', t('Mostrar las capas de {name}', { name }));
        title.title = name;
        title.append(box, make('span', '', name), make('small', '', layers.filter(layer => !layer.includes(FILE)).length));
        branch.open = open.has(key) ? open.get(key) : isOpen;
        branch.addEventListener('toggle', () => open.set(key, branch.open));
        branch.append(title, ...rows);
        return branch;
    }

    tools.append(
        button('+', t('Acercar'), () => zoom(1.4)),
        button('−', t('Alejar'), () => zoom(1 / 1.4)),
        button(t('Encuadrar'), t('Ver todo el dibujo'), fit)
    );
    showInfo();
    showLayers();

    const observer = new ResizeObserver(() => {
        const pixels = window.devicePixelRatio || 1;
        const width = Math.round(stage.clientWidth * pixels);
        const height = Math.round(stage.clientHeight * pixels);
        if (!width || !height || (width === canvas.width && height === canvas.height)) return;
        canvas.width = width;
        canvas.height = height;
        if (view) paint(true);
        else fit();
    });
    observer.observe(stage);

    return {
        state: () => ({ name: plan.name, layout: plan.layout, size: plan.size, view, hidden: [...hidden], open: [...open] }),
        close: () => {
            observer.disconnect();
            clearTimeout(restTimer);
            cancelAnimationFrame(frame);
            cancelAnimationFrame(loaded);
        }
    };
}
