"""The traces of the files that a drawing links, which are made once for each file.

They are kept in a folder of the user, so the next time they take no time. They are
read by other processes, several at a time, which then give their memory back.
"""

import ctypes
import hashlib
import json
import logging
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, Iterable, List, Tuple, Union
from weakref import WeakValueDictionary
from zipfile import BadZipFile

import ezdxf

from multicad_mcp.adapters.dxf.trace import Trace, trace_layout
from multicad_mcp.core import CADOperationError
from multicad_mcp.core.config import USER_DIR

logger = logging.getLogger(__name__)

FOLDER = USER_DIR / "cache"
_VERSION = 4  # To change when a trace of the same file would be another one
_MAX_KEPT = 2 << 30  # Bytes in the folder
_SMALL = 1 << 20  # Bytes. Starting a process for less is slower
_MAX_PROCESSES = min(8, max(1, (os.cpu_count() or 2) // 2))
_MEMORY = 1 << 30  # Bytes that each one can use
_TIMEOUT = 900

Key = Tuple[str, int, int]  # Path, date and size
# The ones of the drawings that are open: with no drawing, nobody else keeps them
_last: WeakValueDictionary[Key, Trace] = WeakValueDictionary()
_lock = threading.Lock()


def forget() -> None:
    """Read the files again the next time, or what is kept of them."""
    _last.clear()


def read_traces(paths: Iterable[Path]) -> Dict[Path, Union[Trace, Exception]]:
    """Return what each file draws, or why it is not known."""
    result: Dict[Path, Union[Trace, Exception]] = {}
    new: List[Path] = []
    for path in paths:
        try:
            if path.suffix.lower() not in (".dwg", ".dxf"):
                raise CADOperationError("open", f"{path.name} is not a DWG or DXF file")
            kept = _find(path)
            if kept:
                result[path] = kept
            else:
                new.append(path)
        except (CADOperationError, OSError) as e:
            result[path] = e
    groups = _group(new)
    if len(groups) == 1 and sum(path.stat().st_size for path in new) < _SMALL:
        result.update((path, _try(path)) for path in new)
    elif groups:
        with ThreadPoolExecutor(min(_count_processes(), len(groups))) as pool:
            for found in pool.map(_read_apart, groups):
                result.update(found)
    with _lock:
        _last.update(
            {_key(path): x for path, x in result.items() if isinstance(x, Trace)}
        )
    return result


def _group(paths: List[Path]) -> List[List[Path]]:
    """Return what each process reads: a large file, or several small ones.

    The largest ones go first, so that none of them is left alone at the end.
    """
    groups: List[List[Path]] = []
    size = _SMALL
    for path in sorted(paths, key=lambda path: -path.stat().st_size):
        if size >= _SMALL:
            groups.append([])
            size = 0
        groups[-1].append(path)
        size += path.stat().st_size
    return groups


def _count_processes() -> int:
    """Return how many can read at once without filling the memory."""
    free = _free_memory()
    if free is None:
        return min(2, _MAX_PROCESSES)
    return min(_MAX_PROCESSES, max(1, free // _MEMORY - 1))


def _free_memory() -> Union[int, None]:
    if sys.platform == "win32":
        status = (ctypes.c_ulonglong * 8)()  # Two 32-bit numbers, and seven of 64
        ctypes.cast(status, ctypes.POINTER(ctypes.c_ulong))[0] = 64
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(status):
            return None
        return int(status[2])
    try:
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (AttributeError, OSError, ValueError):  # Such as in macOS
        return None


def _key(path: Path) -> Key:
    status = path.stat()
    return str(path), status.st_mtime_ns, status.st_size


def _place(path: Path) -> Path:
    name = repr((_VERSION, ezdxf.__version__, *_key(path)))
    return FOLDER / f"{hashlib.sha256(name.encode()).hexdigest()[:32]}.npz"


def _find(path: Path) -> Union[Trace, None]:
    with _lock:
        known = _last.get(_key(path))
    if known:
        return known
    place = _place(path)
    try:
        trace = Trace.load(place)
        os.utime(place)  # The ones that are not used are deleted first
        return trace
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, EOFError, BadZipFile) as e:  # Damaged
        logger.warning(f"What was kept of {path.name} is read again: {e}")
        return None


def make_trace(path: Path) -> Trace:
    """Read a file, and keep what it draws.

    Raises:
        CADOperationError: If the file cannot be read.
    """
    from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter  # It uses this one

    place = _place(path)  # Before reading: it could change meanwhile
    adapter = EzdxfAdapter()
    adapter.open_drawing(str(path))
    drawing = adapter.document.drawing
    trace = trace_layout(drawing, drawing.modelspace(), is_reference=True)
    try:
        FOLDER.mkdir(parents=True, exist_ok=True)
        draft = place.with_suffix(f".{os.getpid()}-{threading.get_ident()}")
        trace.save(draft)
        os.replace(draft, place)
        _clean()
    except OSError as e:  # Such as a full disk. It is only slower the next time
        logger.warning(f"What {path.name} draws is not kept: {e}")
    return trace


def _try(path: Path) -> Union[Trace, Exception]:
    try:
        return make_trace(path)
    except (CADOperationError, ezdxf.DXFError, OSError, ValueError) as e:
        return e


def _read_apart(paths: List[Path]) -> Dict[Path, Union[Trace, Exception]]:
    """Make the traces of some files in another process."""
    command = [sys.executable, "-m", __name__, *map(str, paths)]
    try:
        done = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=_TIMEOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            encoding="utf-8",
            errors="replace",
        )
        errors = json.loads(done.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        logger.warning(f"The process that reads the references failed: {e}")
        errors = {}
    result: Dict[Path, Union[Trace, Exception]] = {}
    for path in paths:
        error = errors.get(str(path), f"{path.name}: no answer")
        result[path] = _find(path) or CADOperationError("open", error)
    return result


def _clean() -> None:
    """Delete the oldest ones when they take too much."""
    files = []
    for file in FOLDER.iterdir():
        try:
            files.append((file.stat().st_mtime, file.stat().st_size, file))
        except OSError:  # Another process deleted it
            continue
    total = 0
    for _, size, file in sorted(files, reverse=True):
        total += size
        if total > _MAX_KEPT:
            try:
                file.unlink()
            except OSError as e:  # In use
                logger.debug(f"{file} is not deleted: {e}")


if __name__ == "__main__":
    logging.disable(logging.WARNING)
    answers = {path: _try(Path(path)) for path in sys.argv[1:]}
    errors = {k: str(x) for k, x in answers.items() if isinstance(x, Exception)}
    sys.stdout.write(json.dumps(errors))
