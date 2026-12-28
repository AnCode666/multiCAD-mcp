"""Read many CAD entities quickly.

pywin32 looks up each property name again for every object, which takes most of the
time in a large drawing. Entities of the same type share the ids, so they are kept.
"""

from typing import Any, Dict, Iterator, Tuple

import pythoncom

_BATCH = 100


class EntityReader:
    """Read-only access to the properties of an entity. ``com_object`` is the entity."""

    def __init__(self, com_object: Any, ids: Dict[Tuple[str, str], int]):
        self.com_object = com_object
        self._ids = ids
        # The type is not known yet, so this id is not shared.
        self.ObjectName: str = self._get(com_object.GetIDsOfNames("ObjectName"))

    def _get(self, dispid: int) -> Any:
        return self.com_object.Invoke(dispid, 0, pythoncom.DISPATCH_PROPERTYGET, True)

    def __getattr__(self, name: str) -> Any:
        key = (self.ObjectName, name)
        if key not in self._ids:
            self._ids[key] = self.com_object.GetIDsOfNames(name)
        return self._get(self._ids[key])


def iter_entities(
    block: Any, ids: Dict[Tuple[str, str], int], batch_size: int = _BATCH
) -> Iterator[Any]:
    """Yield a reader for each entity of a block, layout or selection set.

    Args:
        block: COM block, such as ``layout.Block``.
        ids: Property ids already found. Pass the same dictionary for every block.
        batch_size: Entities read at once. Use 1 for a selection set: AutoCAD leaves
            out its last batch if it is not full.
    """
    enumerator = block._oleobj_.InvokeTypes(
        pythoncom.DISPID_NEWENUM,
        0,
        pythoncom.DISPATCH_METHOD | pythoncom.DISPATCH_PROPERTYGET,
        (pythoncom.VT_UNKNOWN, 0),
        (),
    ).QueryInterface(pythoncom.IID_IEnumVARIANT)
    while batch := enumerator.Next(batch_size):
        for item in batch:
            yield EntityReader(item.QueryInterface(pythoncom.IID_IDispatch), ids)
