"""
CAD Adapter management and caching.

Handles:
- Adapter resolution (which CAD to use)
- Adapter caching and reuse
- Active CAD type tracking
- Lazy connection on first use, to the CAD that is open. Only choosing one opens it
"""

import logging
import threading
import winreg
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

from multicad_mcp.core import (
    CADBusyError,
    CADConnectionError,
    get_cad_config,
    get_supported_cads,
)

logger = logging.getLogger(__name__)

# A CAD does one thing at a time, and the tools share its selections and undo marks
cad_lock = threading.RLock()

_calls_done = 0

WITHOUT_CAD = "dxf"  # Name of the adapter that works on files, without a CAD


@contextmanager
def cad_call() -> Iterator[None]:
    """Wait until no other call is using the CAD, and count this one when it ends."""
    global _calls_done
    with cad_lock:
        try:
            yield
        finally:
            _calls_done += 1


def calls_done() -> int:
    """Return how many tool calls have ended: with a new one, the drawing may differ."""
    return _calls_done


def is_installed(cad_type: str) -> bool:
    """Return whether Windows knows how to open this CAD."""
    try:
        key = f"{get_cad_config(cad_type).prog_id}\\CLSID"
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, key))
        return True
    except OSError:
        return False


def cad_options() -> List[Dict[str, str]]:
    """Return what can be used on this computer, without opening or connecting anything."""
    from multicad_mcp.adapters import AutoCADAdapter
    from multicad_mcp.adapters.dxf.dwg import CONVERTER, HOW_TO

    options = []
    for name in get_supported_cads():
        state = "installed" if is_installed(name) else "not installed"
        try:
            if AutoCADAdapter(name).is_running():
                state = "open"
        except CADBusyError:
            state = "open, but busy"
        options.append({"cad": name, "state": state})
    files = "DXF and DWG files" if CONVERTER.is_file() else f"DXF files. {HOW_TO}"
    state = f"always available, works without a CAD on {files}"
    return [*options, {"cad": WITHOUT_CAD, "state": state}]


def _ask_which(reason: str) -> CADConnectionError:
    """Return an error that lets the assistant propose what to use."""
    options = "; ".join(
        f"connect|{option['cad']} ({option['state']})"
        for option in cad_options()
        if option["state"] != "not installed"
    )
    return CADConnectionError(
        "cad",
        f"{reason}. Choose with manage_session: {options}. If the user did not say "
        "which one, propose these. An installed one is opened",
    )


class AdapterRegistry:
    """
    Singleton registry for managing CAD adapter instances.

    Encapsulates global state for adapter caching and active CAD tracking.
    Thread-safe with locks for concurrent access.
    """

    _instance: Optional["AdapterRegistry"] = None
    _lock = threading.Lock()  # Class-level lock for singleton instantiation

    def __init__(self):
        """Initialize the registry with empty state."""
        # Single active adapter instance
        self._adapter: Optional[Any] = None
        # Currently active CAD type name (e.g., "zwcad")
        self._cad_type: Optional[str] = None
        # The one to use, instead of looking for a CAD that is open
        self._chosen: Optional[Any] = None
        # The one without a CAD: its drawings stay open while another is in use
        self._files: Optional[Any] = None
        # Instance-level lock for mutations
        self._instance_lock = threading.Lock()

    @classmethod
    def get_instance(cls) -> "AdapterRegistry":
        """Return the singleton AdapterRegistry instance, creating it if necessary.

        Thread-safe via double-checked locking.

        Returns:
            The singleton AdapterRegistry instance.
        """
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        """Destroy the singleton instance, forcing re-creation on next access.

        Primarily used in tests to reset state between test cases.
        """
        cls._instance = None

    def get_cad_type(self) -> str:
        """Get the currently active CAD type name, or 'None' if disconnected."""
        return self._cad_type or "None"

    def use_adapter(self, adapter: Any) -> None:
        """Always use this adapter, even after disconnecting, instead of auto-detecting."""
        with self._instance_lock:
            self._chosen = adapter
            if adapter.cad_type == WITHOUT_CAD:
                self._files = adapter

    def _without_cad(self) -> Any:
        if self._files is None:
            from multicad_mcp.adapters.ezdxf_adapter import EzdxfAdapter  # Slow to load

            self._files = EzdxfAdapter()
        return self._files

    def choose(self, name: str) -> None:
        """Use a CAD from now on, and open it if it is not, or work without any.

        Raises:
            CADConnectionError: If it cannot be used. The previous one stays.
        """
        from multicad_mcp.adapters import AutoCADAdapter

        name = name.strip().lower()
        known = [*get_supported_cads(), WITHOUT_CAD]
        if name not in known:
            raise CADConnectionError(name, f"unknown CAD. Use: {', '.join(known)}")
        with self._instance_lock:
            is_file = name == WITHOUT_CAD
            adapter = self._without_cad() if is_file else AutoCADAdapter(name)
            if not adapter.connect():
                raise CADConnectionError(
                    name, "it is not open, and MULTICAD_NO_LAUNCH does not let open it"
                )
            self._adapter = self._chosen = adapter
            self._cad_type = name

    def get_adapter(self) -> Any:
        """
        Get the active CAD adapter instance. It never opens a CAD.

        Returns:
            CAD adapter instance

        Raises:
            CADConnectionError: If it is not clear which one to use, or it is not open
            CADBusyError: If the CAD is running but stays busy
        """
        with self._instance_lock:
            adapter = self._adapter or self._chosen
            if adapter is not None:
                if adapter.is_connected() or adapter.connect(only_if_running=True):
                    self._adapter, self._cad_type = adapter, adapter.cad_type
                    return adapter
                if self._chosen is not None:
                    raise _ask_which(f"{adapter.cad_type} is not open")

            self._adapter = self._cad_type = None
            adapter = self._detect()
            self._adapter, self._cad_type = adapter, adapter.cad_type
            return adapter

    def _detect(self) -> Any:
        """Connect to the CAD that is open, or work without one if none is installed.

        A busy one is an error: using another would draw in the wrong program.
        """
        from multicad_mcp.adapters import AutoCADAdapter

        adapters = [AutoCADAdapter(name) for name in get_supported_cads()]
        running = [adapter for adapter in adapters if adapter.is_running()]
        if len(running) > 1:
            names = ", ".join(adapter.cad_type for adapter in running)
            raise _ask_which(f"more than one CAD is open: {names}")
        if running and running[0].connect(only_if_running=True):
            return running[0]
        if not any(is_installed(name) for name in get_supported_cads()):
            adapter = self._without_cad()
            adapter.connect()
            return adapter
        raise _ask_which("no CAD is open")

    def get_cad_instances(self) -> Dict[str, Any]:
        """
        Get the dictionary of all CAD adapter instances.

        Returns:
            Dictionary mapping CAD type to adapter instance
        """
        if self._adapter and self._adapter.is_connected() and self._cad_type:
            return {self._cad_type: self._adapter}
        return {}

    def shutdown_all(self) -> None:
        """
        Disconnect and cleanup all CAD adapter instances (thread-safe).
        """
        with self._instance_lock:
            if self._adapter is not None:
                try:
                    if self._adapter.is_connected():
                        logger.info(f"Disconnecting {self._cad_type}...")
                        self._adapter.disconnect()
                        logger.info(f"Disconnected {self._cad_type}")
                except Exception as e:
                    logger.error(f"Error disconnecting {self._cad_type}: {e}")

            self._adapter = None
            self._cad_type = None
            logger.info("All adapters shutdown successfully")


# Singleton instance
_registry = AdapterRegistry.get_instance()


# Module-level convenience functions
def get_active_cad_type() -> str:
    """Return the currently active CAD type."""
    return _registry.get_cad_type()


def get_adapter() -> Any:
    """Convenience function - delegates to singleton registry."""
    return _registry.get_adapter()


def use_adapter(adapter: Any) -> None:
    """Convenience function - delegates to singleton registry."""
    _registry.use_adapter(adapter)


def get_cad_instances() -> Dict[str, Any]:
    """Convenience function - delegates to singleton registry."""
    return _registry.get_cad_instances()


def choose_cad(name: str) -> None:
    """Convenience function - delegates to singleton registry."""
    _registry.choose(name)


def shutdown_all() -> None:
    """Convenience function - delegates to singleton registry."""
    _registry.shutdown_all()
