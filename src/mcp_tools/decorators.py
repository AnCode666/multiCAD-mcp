"""
Decorators for MCP tools.

Provides decorators for standardizing adapter access and error handling:
- @cad_tool: Standard CAD tool decorator
- @cad_tool_with_ui: CAD tool decorator with MCP Apps UI support
"""

import inspect
from functools import wraps
from typing import Callable, TypeVar, Optional, Any

from fastmcp import FastMCP

from core import CADOperationError

T = TypeVar("T")


class AdapterContext:
    """
    Manages the current adapter context for tool execution.

    Encapsulates the global state of the current adapter, making it easier
    to test and manage adapter lifecycle.
    """

    _instance: Optional["AdapterContext"] = None

    def __init__(self):
        """Initialize with no adapter set."""
        self._current_adapter: Any = None

    @classmethod
    def get_instance(cls) -> "AdapterContext":
        """Get or create the singleton instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        """Reset the singleton instance (useful for testing)."""
        cls._instance = None

    def get_current_adapter(self) -> Any:
        """Get the current adapter with proper type handling.

        Returns:
            Current CAD adapter instance

        Raises:
            CADOperationError: If no adapter is initialized
        """
        if self._current_adapter is None:
            raise CADOperationError("adapter", "No adapter initialized")
        return self._current_adapter

    def set_current_adapter(self, adapter: Any) -> None:
        """Set the current adapter.

        Args:
            adapter: CAD adapter instance to set as current
        """
        self._current_adapter = adapter


# Singleton instance
_context = AdapterContext.get_instance()


# Module-level convenience functions for backward compatibility
def get_current_adapter() -> Any:
    """Convenience function - delegates to singleton context."""
    return _context.get_current_adapter()


def set_current_adapter(adapter: Any) -> None:
    """Convenience function - delegates to singleton context."""
    _context.set_current_adapter(adapter)


def cad_tool(mcp: FastMCP, operation_name: str, **tool_kwargs: Any):
    """
    Decorator for standardizing adapter access and error handling.

    Supports both synchronous and asynchronous tool functions. CAD (COM) calls
    block, so tools that make them should be synchronous: FastMCP runs those in a
    worker thread, while async ones would stall the whole server.

    Automatically:
    1. Resolves the active or default CAD adapter automatically
    2. Sets current adapter in context for the decorated function
    3. Wraps with try/except for consistent error handling
    4. Raises CADOperationError on failure
    5. Registers with FastMCP

    Args:
        mcp: FastMCP instance
        operation_name: Name of operation for error reporting
        **tool_kwargs: Additional arguments passed to mcp.tool (e.g., task=True)
    """

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        if inspect.iscoroutinefunction(func):

            @wraps(func)
            async def async_wrapper(*args, **kwargs) -> T:
                from adapters.adapter_manager import get_adapter

                try:
                    set_current_adapter(get_adapter(None))
                    return await func(*args, **kwargs)
                except CADOperationError:
                    raise
                except Exception as e:
                    raise CADOperationError(operation_name, str(e))

            return mcp.tool(**tool_kwargs)(async_wrapper)
        else:

            @wraps(func)
            def sync_wrapper(*args, **kwargs) -> T:
                from adapters.adapter_manager import get_adapter

                try:
                    set_current_adapter(get_adapter(None))
                    return func(*args, **kwargs)
                except CADOperationError:
                    raise
                except Exception as e:
                    raise CADOperationError(operation_name, str(e))

            return mcp.tool(**tool_kwargs)(sync_wrapper)

    return decorator


def cad_tool_with_ui(
    mcp: FastMCP,
    operation_name: str,
    ui_resource: Optional[str] = None,
    **tool_kwargs: Any,
):
    """
    Decorator for CAD tools with MCP Apps UI support.

    Extends the standard cad_tool decorator with UI resource metadata
    for enhanced visualization in MCP Apps-compatible hosts.
    Supports both synchronous and asynchronous functions.
    """

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        merged_kwargs = dict(tool_kwargs)
        if ui_resource:
            merged_kwargs["annotations"] = {
                **merged_kwargs.get("annotations", {}),
                "ui": {"resourceUri": f"ui://multicad/{ui_resource}"},
            }

        if inspect.iscoroutinefunction(func):

            @wraps(func)
            async def async_wrapper(*args, **kwargs) -> T:
                from adapters.adapter_manager import get_adapter

                try:
                    set_current_adapter(get_adapter())
                    return await func(*args, **kwargs)
                except CADOperationError:
                    raise
                except Exception as e:
                    raise CADOperationError(operation_name, str(e))

            return mcp.tool(**merged_kwargs)(async_wrapper)
        else:

            @wraps(func)
            def sync_wrapper(*args, **kwargs) -> T:
                from adapters.adapter_manager import get_adapter

                try:
                    set_current_adapter(get_adapter())
                    return func(*args, **kwargs)
                except CADOperationError:
                    raise
                except Exception as e:
                    raise CADOperationError(operation_name, str(e))

            return mcp.tool(**merged_kwargs)(sync_wrapper)

    return decorator
