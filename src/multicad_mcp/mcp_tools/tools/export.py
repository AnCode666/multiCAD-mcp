"""
Unified export tool.

Two dimensions:
  scope:  "all" or "selected"
  format: "json" or "excel"
"""

import logging
from typing import Any, Dict, Optional

from fastmcp import Context

from multicad_mcp.mcp_tools.decorators import cad_tool, get_current_adapter
from multicad_mcp.mcp_tools.operations import to_json
from multicad_mcp.mcp_tools.progress import progress_reporter

logger = logging.getLogger(__name__)

_DEFAULT_LIMIT = 500


def _export_json(selected: bool, limit: int, offset: int, on_progress: Any) -> Dict:
    # One more, to know if there are others
    rows = get_current_adapter().extract_drawing_data(
        only_selected=selected,
        limit=limit + 1,
        offset=offset,
        progress_callback=on_progress,
    )
    entities = [
        {name: value for name, value in row.items() if value not in ("", 0.0)}
        for row in rows[:limit]
    ]
    result: Dict[str, Any] = {
        "success": True,
        "count": len(entities),
        "entities": entities,
    }
    if len(rows) > limit:
        result["next_offset"] = offset + limit
        result["message"] = (
            f"There are more entities: use offset={offset + limit} for the next ones,"
            " format='excel' for all of them in a file, or manage_entities to search"
        )
    elif not entities:
        result["message"] = (
            "No entities selected" if selected else "No entities in this range"
        )
    return result


def _export_excel(selected: bool, filename: str, on_progress: Any) -> Dict[str, Any]:
    path = get_current_adapter().export_to_excel(
        filename, only_selected=selected, progress_callback=on_progress
    )
    return {"success": True, "message": f"Exported to {path}", "path": path}


# ========== Tool Registration ==========


def register_export_tools(mcp):
    """Register unified export tool with FastMCP."""

    @cad_tool(mcp, "export_data")
    def export_data(
        scope: str = "all",
        format: str = "json",
        filename: str = "",
        limit: int = _DEFAULT_LIMIT,
        offset: int = 0,
        ctx: Optional[Context] = None,
    ) -> str:
        """
        Extract or export drawing data, reporting its progress.

        Args:
            scope: What to export.
                   - "all": all entities in the drawing
                   - "selected": only currently selected entities
            format: Output format.
                    - "json": return data as JSON (for analysis by the LLM)
                    - "excel": save all the entities to an Excel file
            filename: Excel filename (only used when format="excel").
                      Default: "[drawing_name]_data.xlsx".
                      Saved to the configured output directory.
            limit: Most entities to return as JSON. Default: 500.
            offset: Entities to skip in the JSON, to read the next ones.


        Returns:
            JSON result with entity data or export status. "next_offset" is there if
            there are more entities.

        Examples:
            scope="all", format="json"              → first 500 entities as JSON
            scope="all", format="json", offset=500  → the next ones
            scope="all", format="excel"             → export all to Excel
            scope="selected", format="json"         → extract selected as JSON
            scope="selected", format="excel", filename="selection.xlsx"

        Data columns: Handle, ObjectType, Layer, Color, Length, Area,
                      Radius, Circumference, Name. The empty ones are left out of the JSON.
        """
        scope, format = scope.lower(), format.lower()
        try:
            if scope not in ("all", "selected"):
                raise ValueError(f"Unknown scope '{scope}'. Use: all, selected")
            if format not in ("json", "excel"):
                raise ValueError(f"Unknown format '{format}'. Use: json, excel")
            if limit < 1 or offset < 0:
                raise ValueError("limit must be 1 or more, and offset 0 or more")

            selected = scope == "selected"
            on_progress = progress_reporter(ctx, "Exported")
            result = (
                _export_json(selected, limit, offset, on_progress)
                if format == "json"
                else _export_excel(selected, filename, on_progress)
            )
        except Exception as e:
            logger.error(f"Export failed: {e}")
            result = {"success": False, "error": str(e), "count": 0}
        return to_json(result)
