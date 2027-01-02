"""Loads the external references of a copy of a drawing, to show them in the page.

The drawing gives their paths, their places and the state of their layers. What they have
is read from their own files, which are never written.
"""

import logging
import re
from pathlib import Path, PureWindowsPath
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

import ezdxf
from ezdxf.addons.drawing.gfxproxy import DXFGraphicProxy
from ezdxf.document import Drawing
from ezdxf.entities import DXFTagStorage
from ezdxf.entities.acad_proxy_entity import ACADProxyEntity
from ezdxf.layouts import BlockLayout
from ezdxf.protocols import SupportsVirtualEntities, virtual_entities
from ezdxf.proxygraphic import ProxyGraphicError
from ezdxf.xref import ConflictPolicy, Loader

from multicad_mcp.adapters.dxf.base import DxfDocument
from multicad_mcp.adapters.dxf.tables import mark_file, read_table_links
from multicad_mcp.core import CADOperationError

logger = logging.getLogger(__name__)

_LOADED = 32  # Flags of a block
_REFERENCE = 4 | 8 | 16 | _LOADED

# The files of the last drawing that was shown: path, date and size -> content
_files: Dict[Tuple[str, int, int], Drawing] = {}


def forget() -> None:
    """Read the files again the next time."""
    _files.clear()


def find_file(folder: Path, name: str) -> Optional[Path]:
    """Look for a linked file where the CAD does: its path and the drawing folder."""
    path = PureWindowsPath(name)
    if not path.name:
        return None
    for candidate in (folder / path, folder / path.name):
        try:
            if candidate.is_file():
                return candidate.resolve()
        except OSError:  # Such as a drive that is not connected
            continue
    return None


def load_references(document: DxfDocument, folder: Path) -> bool:
    """Put in a drawing what its references have. It is for a copy, as it changes.

    Args:
        document: Drawing, which says the path of each reference.
        folder: The one of the real drawing. The relative paths start there.

    Returns:
        Whether some could not be read because the DWG converter is not ready.
    """
    drawing = document.drawing
    _use_full_paths(drawing, folder)
    references = {
        block.name.lower(): block for block in drawing.blocks if _is_reference(block)
    }
    # A file may not say which ones are loaded: the DWG converter loses it
    says_loaded = document.is_cad_copy or any(
        _definition(block).dxf.flags & _LOADED for block in references.values()
    )
    used: Dict[Tuple[str, int, int], Drawing] = {}
    needs_converter = False
    for block in references.values():
        path = find_file(folder, _definition(block).dxf.get("xref_path", ""))
        if path is None:
            logger.warning(f"The file of the reference {block.name} is not found")
        elif says_loaded and not _definition(block).dxf.flags & _LOADED:
            _set_plain(block)  # The user does not want to see it
        else:
            try:
                key, content = _read(path)
                used[key] = content
                _embed(content, block, references)
            except (CADOperationError, ezdxf.DXFError, OSError, ValueError) as e:
                logger.warning(f"The reference {block.name} is not shown: {e}")
                needs_converter |= "install_cadcraft" in str(e)
    _files.clear()
    _files.update(used)
    return needs_converter


def _definition(block: BlockLayout) -> Any:
    return block.block


def _is_reference(block: BlockLayout) -> bool:
    return bool(block.block and (block.block.is_xref or block.block.is_xref_overlay))


def _set_plain(block: BlockLayout) -> None:
    _definition(block).dxf.flags &= ~_REFERENCE


def _read(path: Path) -> Tuple[Tuple[str, int, int], Drawing]:
    from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter  # It uses this one

    if path.suffix.lower() not in (".dwg", ".dxf"):
        raise CADOperationError("open", f"{path.name} is not a DWG or DXF file")
    status = path.stat()
    key = (str(path), status.st_mtime_ns, status.st_size)
    if key not in _files:
        adapter = EzdxfAdapter()
        adapter.open_drawing(str(path))
        drawing = adapter.document.drawing
        _use_full_paths(drawing, path.parent)
        make_plain(drawing)
        _files[key] = drawing
    return key, _files[key]


def _use_full_paths(drawing: Drawing, folder: Path) -> None:
    """The images of a reference are next to it, and not to the main drawing."""
    for item in drawing.objects.query("IMAGEDEF"):
        path = find_file(folder, item.dxf.get("filename", ""))
        if path:
            item.dxf.filename = str(path)


def make_plain(drawing: Drawing) -> None:
    """Replace the objects that cannot be copied to another drawing by their picture.

    They are the ones of other programs, such as Civil 3D, and the tables.
    """
    files = read_table_links(drawing)
    for layout in (drawing.modelspace(), *drawing.blocks):
        if layout.is_any_paperspace:
            continue
        for entity in list(layout):
            if not isinstance(entity, (ACADProxyEntity, DXFTagStorage)):
                continue
            source: Any = entity
            if not isinstance(entity, SupportsVirtualEntities):
                source = DXFGraphicProxy(entity)
            try:
                parts = list(virtual_entities(source))
            except (ProxyGraphicError, ezdxf.DXFError) as e:
                logger.debug(f"{entity} is not shown: {e}")
                continue
            file = files.get(entity.dxf.handle)
            for part in parts:
                layout.add_entity(part)
                if file:
                    mark_file(drawing, part, file)
            entity.destroy()
        layout.purge()  # All at once: one by one takes minutes


def _embed(
    source: Drawing, block: BlockLayout, references: Dict[str, BlockLayout]
) -> None:
    drawing = block.doc
    if source.dxfversion > drawing.dxfversion:
        drawing.dxfversion = source.dxfversion
    loader = Loader(source, drawing, conflict_policy=ConflictPolicy.XREF_PREFIX)
    loader.load_modelspace(block)
    loader.execute(xref_prefix=block.name)
    _set_plain(block)
    _definition(block).dxf.base_point = source.header.get("$INSBASE", (0, 0, 0))
    # The names are now as if the reference was bound: topo$0$WALLS
    prefix = re.compile(re.escape(block.name) + r"\$\d+\$", re.IGNORECASE)
    _rename_layers(drawing, block.name, prefix)
    _join_inner_references(drawing, block, prefix, references)


def _rename_layers(drawing: Drawing, reference: str, prefix: "re.Pattern[str]") -> None:
    """Use the layers that the CAD has for the reference, such as topo|WALLS."""
    names: Dict[str, str] = {}
    for layer in list(drawing.layers):
        old = layer.dxf.name
        name = prefix.sub("", old, count=1) if prefix.match(old) else old
        if name == old:
            continue
        new = name if "|" in name else f"{reference}|{name}"  # Of an inner reference
        names[old.lower()] = new
        if not drawing.layers.has_entry(new):
            drawing.layers.duplicate_entry(old, new)
        drawing.layers.remove(old)
    for entity in drawing.entitydb.values():
        if entity.dxf.hasattr("layer"):
            new_name = names.get(entity.dxf.layer.lower())
            if new_name:
                entity.dxf.layer = new_name


def _join_inner_references(
    drawing: Drawing,
    block: BlockLayout,
    prefix: "re.Pattern[str]",
    references: Dict[str, BlockLayout],
) -> None:
    """Use the references of the main drawing, which has the inner ones too.

    The CAD leaves out the overlays and the ones that go round in circles.
    """
    for inner in list(drawing.blocks):
        if not prefix.match(inner.name) or not _is_reference(inner):
            continue
        _set_plain(inner)  # Empty: nothing is seen
        target = references.get(prefix.sub("", inner.name, count=1).lower())
        if target is None or block.name.lower() in _inside(drawing, target.name):
            continue
        for layout in drawing.blocks:
            for insert in _inserts(layout):
                if insert.dxf.name.lower() == inner.name.lower():
                    insert.dxf.name = target.name


def _inserts(layout: Any) -> Iterator[Any]:
    return (entity for entity in layout if entity.dxftype() == "INSERT")


def _inside(drawing: Drawing, name: str) -> Set[str]:
    """Return the names of a block and of all the ones inside it."""
    found: Set[str] = set()
    pending: List[str] = [name.lower()]
    while pending:
        current = pending.pop()
        if current in found or current not in drawing.blocks:
            continue
        found.add(current)
        pending += [e.dxf.name.lower() for e in _inserts(drawing.blocks.get(current))]
    return found
