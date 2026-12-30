"""
Decorators for MCP tools.

Provides decorators for standardizing adapter access and error handling:
- @cad_tool: Standard CAD tool decorator
"""

from functools import wraps
from typing import Any, Callable, Optional, TypeVar

from fastmcp import FastMCP
from mcp.types import ToolAnnotations

from multicad_mcp.core import CADOperationError
from multicad_mcp.mcp_tools.confirm import Confirm, ask_first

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


def annotations(read_only: bool = False, destructive: bool = False) -> ToolAnnotations:
    """Tell the client what a tool can do to the drawings."""
    return ToolAnnotations(
        read_only_hint=read_only,
        destructive_hint=destructive,
        open_world_hint=False,  # Only the CAD of this computer
    )


def cad_tool(
    mcp: FastMCP,
    operation_name: str,
    confirm: Optional[Confirm] = None,
    before: Optional[Callable[..., Any]] = None,
    read_only: bool = False,
    destructive: bool = False,
):
    """
    Decorator for standardizing adapter access and error handling.

    CAD (COM) calls block, so the tools must be synchronous: FastMCP runs those in a
    worker thread, while async ones would stall the whole server.

    Automatically:
    1. Asks the user, if the call does something that has no undo. Before using the CAD,
       so that nothing else has to wait for the answer
    2. Waits until no other call is using the CAD
    3. Resolves the CAD adapter and goes to the drawing that is active in the CAD
    4. Sets current adapter in context for the decorated function
    5. Raises CADOperationError on failure
    6. Registers with FastMCP

    Args:
        mcp: FastMCP instance
        operation_name: Name of operation for error reporting
        confirm: Which of its operations the user has to confirm. The tool needs an
            ``operations`` argument, the first one.
        before: Called first, with the arguments of the tool and without the CAD. If it
            returns something, that is the answer and the tool does not run.
        read_only: Whether it never changes anything.
        destructive: Whether it can delete or replace something.
    """

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        def wrapper(*args, **kwargs) -> Any:
            from multicad_mcp.adapters.adapter_manager import cad_call, get_adapter

            if before:
                answer = before(*args, **kwargs)
                if answer is not None:
                    return answer
            if confirm:
                operations = args[0] if args else kwargs["operations"]
                answer = ask_first(operations, confirm)
                if answer is not None:
                    return answer
            try:
                with cad_call():
                    adapter = get_adapter()
                    adapter.check_document_change()
                    set_current_adapter(adapter)
                    return func(*args, **kwargs)
            except CADOperationError:
                raise
            except Exception as e:
                raise CADOperationError(operation_name, str(e))

        hints = annotations(read_only, destructive)
        return mcp.tool(annotations=hints)(wrapper)

    return decorator
