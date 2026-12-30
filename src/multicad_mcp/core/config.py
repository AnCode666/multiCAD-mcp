"""
Centralized configuration for multiCAD-MCP server.
The defaults are here. A config.json in the folder of the user changes some of them.
"""

import json
import os
import threading
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, TypeVar

from .exceptions import ConfigError

# For the configuration and the logs. Not in %APPDATA%: Windows gives another one to the
# programs of the Microsoft Store, such as Claude Desktop
USER_DIR = Path(os.environ.get("MULTICAD_DIR") or Path.home() / ".multicad-mcp")
CONFIG_FILE = USER_DIR / "config.json"


@dataclass
class CADConfig:
    """Configuration for a specific CAD application."""

    type: str  # AUTOCAD, ZWCAD, GCAD or BRICSCAD
    prog_id: str  # COM ProgID for Windows
    startup_wait_time: float  # Seconds to wait for CAD to start


@dataclass
class OutputConfig:
    """Configuration for output files."""

    directory: str  # Where to save generated DWG files
    format: str  # File format (dwg, dxf, etc.)
    allow_arbitrary_paths: bool = False


@dataclass
class DashboardConfig:
    """Configuration for the web dashboard."""

    port: int
    host: str = "127.0.0.1"


@dataclass
class ServerConfig:
    """Complete server configuration."""

    cad: Dict[str, CADConfig]
    output: OutputConfig
    dashboard: DashboardConfig
    logging_level: str = "INFO"
    debug: bool = False


_SIMPLE = ("logging_level", "debug")
_T = TypeVar("_T", CADConfig, OutputConfig, DashboardConfig, ServerConfig)


def _changed(settings: _T, changes: Dict[str, Any]) -> _T:
    """Return a copy of some settings, with other values of the same type."""
    values = {}
    for field in fields(settings):
        if field.name in changes:
            usual, value = getattr(settings, field.name), changes[field.name]
            if isinstance(usual, float) and type(value) is int:
                value = float(value)
            if type(value) is not type(usual):
                expected = type(usual).__name__
                raise ValueError(f"'{field.name}' must be {expected}, not {value!r}")
            values[field.name] = value
    return replace(settings, **values)


class ConfigManager:
    """Manages loading and accessing configuration (thread-safe singleton)."""

    _instance: Optional["ConfigManager"] = None
    _config: Optional[ServerConfig] = None
    _lock = threading.Lock()  # Class-level lock for singleton instantiation

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:  # Acquire lock for singleton creation
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._load_config()
        return cls._instance

    @classmethod
    def reset(cls):
        """Reset singleton (useful for testing)."""
        cls._instance = None
        cls._config = None

    def _load_config(self) -> None:
        """Load the defaults, with the changes of the user."""
        try:
            changes = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
            self._config = self._parse_config(changes)
        except FileNotFoundError:
            self._config = self._get_default_config()
        except json.JSONDecodeError as e:
            raise ConfigError(str(CONFIG_FILE), f"Invalid JSON: {e}")
        except Exception as e:
            raise ConfigError(str(CONFIG_FILE), str(e))

    @staticmethod
    def _get_default_config() -> ServerConfig:
        """Return default configuration."""
        return ServerConfig(
            cad={
                "autocad": CADConfig("AUTOCAD", "AutoCAD.Application", 20.0),
                "zwcad": CADConfig("ZWCAD", "ZWCAD.Application", 15.0),
                "gcad": CADConfig("GCAD", "GCAD.Application", 15.0),
                "bricscad": CADConfig("BRICSCAD", "BricscadApp.AcadApplication", 15.0),
            },
            output=OutputConfig(directory="~/Documents/multiCAD Exports", format="dwg"),
            dashboard=DashboardConfig(port=8888),
        )

    @classmethod
    def _parse_config(cls, changes: Dict[str, Any]) -> ServerConfig:
        """Return the defaults with some changes. What is not known is ignored."""
        config = cls._get_default_config()
        cads = dict(config.cad)
        for name, values in changes.get("cad", {}).items():
            usual = cads.get(name) or CADConfig(name.upper(), "", 20.0)
            cads[name] = _changed(usual, values)
        return replace(
            _changed(config, {k: changes[k] for k in _SIMPLE if k in changes}),
            cad=cads,
            output=_changed(config.output, changes.get("output", {})),
            dashboard=_changed(config.dashboard, changes.get("dashboard", {})),
        )

    @property
    def config(self) -> ServerConfig:
        """Get the loaded configuration."""
        if self._config is None:
            self._load_config()
        # _config is guaranteed to be non-None after _load_config()
        assert self._config is not None
        return self._config

    def get_cad_config(self, cad_type: str) -> CADConfig:
        """Get configuration for a specific CAD application."""
        config = self.config.cad.get(cad_type.lower())
        if config is None:
            raise ConfigError(
                "config.json",
                f"CAD type '{cad_type}' not configured. "
                f"Available: {list(self.config.cad.keys())}",
            )
        return config

    def get_supported_cads(self) -> List[str]:
        """Get list of supported CAD applications."""
        return list(self.config.cad.keys())

    def ensure_output_directory(self) -> Path:
        """Ensure output directory exists, create if needed."""
        output_dir = Path(self.config.output.directory).expanduser().resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir


# Singleton instance
_config_manager = ConfigManager()


def get_config() -> ServerConfig:
    """Get global configuration instance."""
    return _config_manager.config


def get_cad_config(cad_type: str) -> CADConfig:
    """Get CAD-specific configuration."""
    return _config_manager.get_cad_config(cad_type)


def get_supported_cads() -> List[str]:
    """Get list of supported CAD applications."""
    return _config_manager.get_supported_cads()
