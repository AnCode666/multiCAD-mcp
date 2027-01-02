"""The linked files of a drawing that are never drawn: underlays and objects."""

from pathlib import PureWindowsPath
from typing import Any, Optional

from ezdxf.entities.oleframe import OLE2Frame
from ezdxf.entities.underlay import Underlay


def missing_file(entity: Any) -> Optional[str]:
    """Return the file that an entity would show, or None if nothing is missing."""
    if isinstance(entity, Underlay):
        definition = entity.get_underlay_def() if entity.on else None
        if definition is None:
            return entity.dxftype() if entity.on else None
        return file_name(definition.dxf.get("filename", "")) or entity.dxftype()
    if isinstance(entity, OLE2Frame):  # It says its program, and not its file
        values = dict(entity.acdb_ole2frame or ())
        # Or the drawing has it inside
        return str(values.get(3) or "OLE") if values.get(71) == 1 else None
    return None


def file_name(path: str) -> str:
    """Return a name without its folders: a downloaded plan has it."""
    return PureWindowsPath(path).name
