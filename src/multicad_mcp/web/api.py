import collections
import importlib
import logging
import threading
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, Literal, Optional, TypeVar
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from multicad_mcp.__version__ import __version__
from multicad_mcp.adapters.adapter_manager import cad_lock, calls_done
from multicad_mcp.core import (
    CADBusyError,
    CADConnectionError,
    CADOperationError,
    get_config,
    get_supported_cads,
)
from multicad_mcp.web.choose_file import choose_file
from multicad_mcp.web.details import read_details
from multicad_mcp.web.page_file import PageFile

logger = logging.getLogger(__name__)

T = TypeVar("T")


# ---------- In-memory log buffer for dashboard console ----------


class _LogBuffer:
    """Thread-safe circular buffer for log records."""

    def __init__(self, maxlen: int = 500):
        self._lock = threading.Lock()
        self._entries: collections.deque = collections.deque(maxlen=maxlen)
        self._seq = 0

    def append(self, level: str, name: str, msg: str, time_str: str) -> None:
        with self._lock:
            self._seq += 1
            self._entries.append(
                {
                    "seq": self._seq,
                    "time": time_str,
                    "level": level,
                    "name": name,
                    "msg": msg,
                }
            )

    def since(self, seq: int) -> list:
        with self._lock:
            return [e for e in self._entries if e["seq"] > seq]


class _MemoryLogHandler(logging.Handler):
    """Logging handler that stores records in _LogBuffer."""

    def __init__(self, buffer: _LogBuffer):
        super().__init__()
        self._buffer = buffer

    def emit(self, record: logging.LogRecord) -> None:
        try:
            from datetime import datetime

            time_str = datetime.fromtimestamp(record.created).strftime("%H:%M:%S")
            self._buffer.append(
                level=record.levelname,
                name=record.name,
                msg=record.getMessage(),
                time_str=time_str,
            )
        except Exception:
            self.handleError(record)


log_buffer = _LogBuffer(maxlen=500)
log_handler = _MemoryLogHandler(log_buffer)
log_handler.setLevel(logging.INFO)

# FastAPI App
api_app = FastAPI(title="multiCAD-MCP Dashboard API")

_LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


@api_app.middleware("http")
async def only_for_this_page(request: Request, call_next: Any) -> Response:
    """Refuse the requests of other web pages, which could read the drawing.

    A page can make its own name point to this computer, so the name is checked too,
    unless the dashboard is open to the network.
    """
    host = request.headers.get("host", "")
    origin = request.headers.get("origin")
    is_local = get_config().dashboard.host in _LOCAL_HOSTS
    if (is_local and urlsplit(f"//{host}").hostname not in _LOCAL_HOSTS) or (
        origin is not None and urlsplit(origin).netloc != host
    ):
        return JSONResponse({"detail": "Request from another page"}, status_code=403)
    response = await call_next(request)
    # Or after an update, the browser would keep the old page for days
    response.headers["Cache-Control"] = "no-cache"
    return response


def uses_cad(function: Callable[..., T]) -> Callable[..., T]:
    """Wait until no other call is using the CAD.

    The endpoints with it cannot be async: they would stop the whole server.
    """

    @wraps(function)
    def wrapper(*args: Any, **kwargs: Any) -> T:
        with cad_lock:
            return function(*args, **kwargs)

    return wrapper


# What an endpoint reads: the active drawing of the CAD, or the file opened in the page
Source = Literal["cad", "file"]
page_file = PageFile()


@contextmanager
def _reading(source: Source) -> Iterator[Any]:
    """Give the adapter to read from. A file does not wait for the CAD."""
    if source == "file":
        with page_file.lock:
            yield page_file.adapter
        return
    from multicad_mcp.adapters.adapter_manager import get_adapter

    with cad_lock:
        adapter = get_adapter()
        if hasattr(adapter, "check_document_change"):
            adapter.check_document_change()
        yield adapter


@api_app.post("/api/file")
async def api_file_open(request: Request, name: str = Query(min_length=1)) -> dict:
    """Show a DWG or DXF file, which is the body of the request."""
    try:
        await page_file.receive(request, name)
        return {"success": True}
    except Exception as e:
        return _not_opened(name, e)


def _not_opened(name: str, error: Exception) -> dict:
    logger.error(f"Failed to open {name}: {error}")
    # The message is for the assistant, which can install it
    needs_converter = "install_cadcraft" in str(error)
    return {"success": False, "error": str(error), "needs_converter": needs_converter}


def _is_this_computer(request: Request) -> bool:
    return request.client is not None and request.client.host in _LOCAL_HOSTS


@api_app.post("/api/file/choose")
def api_file_choose(
    request: Request,
    title: str = Query(default="", max_length=100),
    again: bool = False,
) -> dict:
    """Let the user choose a file in a window of this computer, and show it.

    The page never says the path: it could ask for any file.

    Args:
        title: Of the window.
        again: Open the last one that was chosen, without asking.
    """
    if not _is_this_computer(request):
        raise HTTPException(403, "The window would open in another computer")
    path = None
    try:
        path = page_file.path if again else choose_file(title or "multiCAD-mcp")
        if path is None:
            return {"success": False, "cancelled": True}
        page_file.open_path(path)
        return {"success": True, "name": path.name}
    except Exception as e:
        name = path.name if path else "a file"
        return {**_not_opened(name, e), "name": path.name if path else ""}


@api_app.post("/api/file/converter")
def api_file_converter() -> dict:
    """Download the DWG converter. The page asks the user first."""
    from multicad_mcp.adapters.dxf import dwg

    try:
        dwg.install()
        return {"success": True}
    except CADOperationError as e:
        logger.error(f"Failed to install the DWG converter: {e}")
        return {"success": False, "error": str(e)}


@api_app.post("/api/cad/export")
def api_cad_export(source: Source = "cad") -> dict:
    """Trigger an Excel export."""
    if source == "cad" and not _cache.get("connected"):
        return {"success": False, "detail": "No CAD connection"}
    try:
        with _reading(source) as adapter:
            return {
                "success": True,
                "detail": f"Exportado: {adapter.export_to_excel()}",
            }
    except Exception as e:
        logger.error(f"Error in export: {e}")
        return {"success": False, "detail": f"Error: {str(e)}"}


@api_app.post("/api/cad/refresh")
@uses_cad
def api_cad_trigger_refresh(reconnect: bool = True) -> dict:
    """Read the drawing again. The page does it alone without ``reconnect``."""
    try:
        refresh_dashboard_cache(reconnect)
        return {"success": True, "detail": "Refresh completed"}
    except Exception as e:
        logger.error(f"Error refreshing dashboard: {e}")
        return {"success": False, "detail": str(e)}


# ---------- Thread-safe dashboard cache ----------
# COM objects cannot be accessed cross-thread on Windows (STA threading).
# The MCP thread calls refresh_dashboard_cache() after connecting or
# performing operations, and the dashboard thread just reads the cache.


_NO_CAD: Dict[str, Any] = {
    "connected": False,
    "cad_type": "None",
    "drawings": [],
    "current_drawing": "None",
    "layers": [],
    "blocks": [],
    "entity_counts": {},
    "total_entities": 0,
}


class DashboardCache:
    """Thread-safe cache for dashboard data.

    Populated by the MCP thread (which owns the COM objects).
    Read by the dashboard web thread (which cannot touch COM).
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._data = dict(_NO_CAD)

    def update(self, **kwargs):
        """Update cache from MCP thread."""
        with self._lock:
            self._data.update(kwargs)

    def get(self, key: str, default=None):
        """Read cache from dashboard thread."""
        with self._lock:
            return self._data.get(key, default)


_cache = DashboardCache()
_copy: Dict[str, Any] = {"of": None, "adapter": None, "plans": {}, "details": None}


def _reading_copy(adapter: Any, again: bool = False) -> Any:
    """Return what to read the drawing from, instead of asking the CAD for each object.

    It is kept while no tool is used. Only the refresh sees what the user does by hand.
    """
    try:
        document = adapter.document
        drawing = (id(adapter), document.FullName, document.Name, calls_done())
        if again or _copy["of"] != drawing:
            copy = adapter.reading_copy()
            _copy.update(of=drawing, adapter=copy, plans={}, details=None)
        return _copy["adapter"]
    except Exception as e:
        logger.warning(f"Without a copy of the drawing, reading it is slow: {e}")
        _copy.update(of=None, adapter=None, plans={}, details=None)
        return adapter


def refresh_dashboard_cache(reconnect: bool = True) -> None:
    """Refresh the dashboard cache from the current CAD connection.

    Args:
        reconnect: Look for a CAD again after a ``disconnect``.
    """
    from multicad_mcp.adapters.adapter_manager import get_active_cad_type, get_adapter

    active = get_active_cad_type()
    try:
        if not reconnect and active == "None":
            raise CADConnectionError("cad", "disconnected")
        adapter = get_adapter()
        active = get_active_cad_type()
    except CADConnectionError as e:
        logger.info(f"Dashboard without a CAD: {e}")
        _cache.update(**_NO_CAD)
        return
    except CADBusyError as e:
        logger.warning(f"The dashboard keeps the last data: {e}")
        return

    try:
        # Ask adapter to verify if active document has changed behind the scenes
        if hasattr(adapter, "check_document_change"):
            adapter.check_document_change()

        # Single drawing extraction (Active Document)
        try:
            current_drawing = adapter.document.Name if adapter.document else "None"
        except Exception:
            current_drawing = "None"

        # Get all open drawings
        try:
            open_drawings = adapter.get_open_drawings()
        except Exception:
            open_drawings = [current_drawing] if current_drawing != "None" else []

        # The page asks alone after the tools: another page may have read it already
        source = _reading_copy(adapter, again=reconnect)

        # The entities are not here: the page asks for them by type
        # Showing the plan puts the references in the copy, which are not of the drawing
        details = _copy["details"] or read_details(source, _cache.get("layers", []))
        if _copy["of"]:
            _copy["details"] = details
        _cache.update(
            connected=True,
            cad_type=active,
            drawings=open_drawings,
            current_drawing=current_drawing,
            **details,
        )

        logger.info(
            f"Dashboard cache refreshed: {active}, drawing '{current_drawing}' — "
            f"Total Entities: {details['total_entities']}, "
            f"{len(details['layers'])} layers, {len(details['blocks'])} blocks."
        )
    except Exception as e:
        logger.error(f"Failed to refresh dashboard cache: {e}")


# ---------- Static files ----------
STATIC_DIR = Path(__file__).parent / "static"


class ProjectState:
    """Project state tracking."""

    def __init__(self):
        self.last_refresh = None


state = ProjectState()


class SwitchDrawingRequest(BaseModel):
    drawing_name: str


class ChooseCadRequest(BaseModel):
    cad: str


@api_app.get("/")
async def get_index() -> FileResponse:
    """Serve the main dashboard page."""
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend not found")
    # Slow to load, and the page needs it for any drawing
    library = "multicad_mcp.adapters.ezdxf_adapter"
    threading.Thread(target=importlib.import_module, args=(library,)).start()
    return FileResponse(index_path)


@api_app.get("/api/health")
async def api_health() -> dict:
    """Health check endpoint."""
    return {"status": "ok", "version": __version__}


@api_app.get("/api/cad/options")
@uses_cad
def api_cad_options() -> dict:
    """List what can be used on this computer. It opens nothing."""
    from multicad_mcp.adapters.adapter_manager import cad_options

    return {"success": True, "options": cad_options()}


@api_app.post("/api/cad/choose")
@uses_cad
def api_cad_choose(request: ChooseCadRequest) -> dict:
    """Use a CAD from now on, also for the assistant. If it is closed, open it."""
    from multicad_mcp.adapters.adapter_manager import choose_cad

    try:
        choose_cad(request.cad)
    except Exception as e:
        logger.error(f"Failed to change to {request.cad}: {e}")
        return {"success": False, "error": str(e)}
    refresh_dashboard_cache()
    return {"success": True}


@api_app.post("/api/cad/switch_drawing")
@uses_cad
def api_cad_switch_drawing(request: SwitchDrawingRequest) -> dict:
    """Switch the active CAD drawing and trigger a cache refresh."""
    if not _cache.get("connected"):
        return {"success": False, "error": "No CAD connection"}

    from multicad_mcp.adapters.adapter_manager import get_adapter

    try:
        adapter = get_adapter()
    except Exception:
        return {"success": False, "error": "No active CAD adapter found"}

    try:
        if not adapter.switch_drawing(request.drawing_name):
            return {"success": False, "error": f"{request.drawing_name} is not open"}
        logger.info(f"Switched drawing to: {request.drawing_name}")

        # Trigger cache refresh synchronously
        refresh_dashboard_cache()

        return {"success": True, "message": f"Switching to {request.drawing_name}"}
    except Exception as e:
        logger.error(f"Failed to switch drawing: {e}")
        return {"success": False, "error": str(e)}


@api_app.get("/api/cad/status")
async def api_cad_status(request: Request) -> dict:
    """Get current CAD connection status (from cache), and the file of the page."""
    file = page_file.details
    return {
        "success": True,
        "status": {
            "connected": _cache.get("connected", False),
            "cad_type": _cache.get("cad_type", "None"),
            "drawings": _cache.get("drawings", []),
            "current_drawing": _cache.get("current_drawing", "None"),
            "supported": get_supported_cads(),
            "total_entities": _cache.get("total_entities", 0),
            "entity_counts": _cache.get("entity_counts", {}),
            "calls": calls_done(),  # To know when to refresh
            "can_choose": _is_this_computer(request),
            "file": file
            and {key: file[key] for key in file if key not in ("layers", "blocks")},
        },
    }


def _details(source: Source) -> Optional[Dict[str, Any]]:
    """Return the data of the drawing that was already read, or None without one."""
    if source == "file":
        return page_file.details
    if not _cache.get("connected"):
        return None
    names = ("layers", "blocks", "entity_counts", "total_entities")
    return {name: _cache.get(name) for name in names}


@api_app.get("/api/cad/layers")
async def api_cad_layers(source: Source = "cad") -> dict:
    """Get layers from the drawing (from cache)."""
    details = _details(source)
    if details is None:
        return {"success": False, "error": "No drawing"}
    return {"success": True, "layers": details["layers"]}


@api_app.get("/api/cad/blocks")
async def api_cad_blocks(source: Source = "cad") -> dict:
    """Get block definitions from the drawing (from cache)."""
    details = _details(source)
    if details is None:
        return {"success": False, "error": "No drawing"}
    return {"success": True, "blocks": details["blocks"]}


@api_app.get("/api/cad/entities")
def api_cad_entities(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=500, ge=1, le=2000),
    type: Optional[str] = Query(default=None),
    source: Source = "cad",
) -> dict:
    """Get entities from the drawing dynamically (paginated, by type)."""
    details = _details(source)
    if details is None:
        return {"success": False, "error": "No drawing"}

    try:
        # Map friendly name or internal count key to DXF name
        # Values are lists of DXF types to try in order.
        mapping = {
            # Friendly (Spanish)
            "Línea": ["LINE"],
            "Polilínea": ["LWPOLYLINE", "POLYLINE"],
            "Círculo": ["CIRCLE"],
            "Arco": ["ARC"],
            "Bloque": ["INSERT"],
            "Texto": ["TEXT", "MTEXT"],
            "Cota": ["DIMENSION"],
            "Spline": ["SPLINE"],
            "Punto": ["POINT"],
            "Sombreado": ["HATCH"],
            # Internal (English - from get_entity_counts)
            "Line": ["LINE"],
            "Polyline": ["LWPOLYLINE", "POLYLINE"],
            "Polyline2D": ["POLYLINE", "LWPOLYLINE"],
            "Circle": ["CIRCLE"],
            "Arc": ["ARC"],
            "Block": ["INSERT"],
            "Text": ["TEXT", "MTEXT"],
            "MText": ["MTEXT", "TEXT"],
            "Dimension": ["DIMENSION"],
            "Point": ["POINT"],
            "Hatch": ["HATCH"],
        }

        requested_types = mapping.get(type) if type else None
        if type and not requested_types:
            requested_types = [type]

        # Without a type, all of them
        dxf_type = requested_types[0] if requested_types else None
        entities: list = []
        with _reading(source) as adapter:
            reader = adapter if source == "file" else _reading_copy(adapter)
            kinds: list[Optional[str]] = (
                list(requested_types) if requested_types else [None]
            )
            for kind in kinds:
                entities = reader.extract_drawing_data(
                    only_selected=False,
                    limit=limit,
                    offset=(page - 1) * limit,
                    entity_type=kind,
                )
                if entities:
                    dxf_type = kind
                    break

        # Get total for this specific type or global
        counts, total = details["entity_counts"], details["total_entities"]
        total_items = counts.get(type, 0) if type else total

        return {
            "success": True,
            "entities": entities,
            "pagination": {
                "page": page,
                "limit": limit,
                "total": total_items,
                "total_pages": (total_items + limit - 1) // limit
                if total_items > 0
                else 1,
                "type": type,
                "dxf_type": dxf_type,
            },
        }
    except Exception as e:
        logger.error(f"Failed to extract entities: {e}")
        return {"success": False, "error": str(e)}


@api_app.get("/api/cad/plan")
def api_cad_plan(
    layout: Optional[str] = Query(default=None), source: Source = "cad"
) -> JSONResponse:
    """Get the visible part of the drawing, or a layout, to show it in the page.

    It can take some seconds, so it runs in its own thread (it is not async).
    """
    try:
        if source == "file":
            plan = page_file.plan(layout)
        else:
            with _reading(source) as adapter:
                copy = _reading_copy(adapter)
                plan = _copy["plans"].get(layout) or copy.get_plan(layout)
                if _copy["of"]:
                    _copy["plans"][layout] = plan
        return JSONResponse({"success": True, "plan": plan})
    except Exception as e:
        logger.error(f"Failed to show the drawing: {e}")
        return JSONResponse({"success": False, "error": str(e)})


@api_app.get("/api/cad/drawings")
async def api_cad_drawings() -> dict:
    """Get summary of all open drawings (from cache)."""
    if not _cache.get("connected"):
        return {"success": False, "error": "No CAD connection"}

    drawing_names = _cache.get("drawings", [])
    current = _cache.get("current_drawing", "None")

    drawings_info = []
    for name in drawing_names:
        drawings_info.append(
            {
                "name": name,
                "is_active": name == current,
            }
        )

    return {"success": True, "drawings": drawings_info, "current": current}


@api_app.get("/api/logs")
async def api_logs(since: int = Query(default=0, ge=0)) -> dict:
    """Get server log entries newer than the given sequence number."""
    return {"success": True, "entries": log_buffer.since(since)}


# Mount static files (at the end to not shadow API routes)
if STATIC_DIR.exists():
    api_app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
else:
    logger.warning(f"Static directory not found: {STATIC_DIR}")
