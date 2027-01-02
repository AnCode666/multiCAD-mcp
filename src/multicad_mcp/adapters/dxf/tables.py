"""The tables of a drawing that come from a file, such as an Excel one."""

from pathlib import PureWindowsPath
from typing import Any, Dict, Optional

from ezdxf.document import Drawing
from ezdxf.entities import DXFTagStorage

_SOURCE = 302  # In a link: C:\works\data.xlsx!Sheet1!A1:C4
_USERS = 330  # In a link: the tables that use it, among others
_MARK = "MULTICAD_MCP_FILE"


def read_table_links(drawing: Drawing) -> Dict[str, str]:
    """Return the name of the file of each linked table, by the handle of the table."""
    links: Dict[str, str] = {}
    for item in drawing.objects:
        if item.dxftype() != "DATALINK" or not isinstance(item, DXFTagStorage):
            continue
        tags = [tag for part in item.xtags.subclasses for tag in part]
        source = next((str(tag.value) for tag in tags if tag.code == _SOURCE), "")
        name = PureWindowsPath(source.split("!")[0]).name
        if name:
            links.update({tag.value: name for tag in tags if tag.code == _USERS})
    return links


def mark_file(drawing: Drawing, entity: Any, name: str) -> None:
    """Write in a part of a table the file of the table, which is going to be lost."""
    if not drawing.appids.has_entry(_MARK):
        drawing.appids.add(_MARK)
    entity.set_xdata(_MARK, [(1000, name)])


def marked_file(entity: Any) -> Optional[str]:
    """Return what mark_file wrote, or None."""
    if not entity.has_xdata(_MARK):
        return None
    return next(
        (tag.value for tag in entity.get_xdata(_MARK) if tag.code == 1000), None
    )
