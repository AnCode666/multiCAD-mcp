# MCP Tools

The 10 unified MCP tools exposed to Claude (or any MCP client). Each tool uses a shorthand dispatch format to handle multiple operations in a single call.

## draw_entities

::: multicad_mcp.mcp_tools.tools.drawing
    options:
      show_source: false
      members: [register_drawing_tools]
      filters: ["!^_"]

## manage_layers

::: multicad_mcp.mcp_tools.tools.layers
    options:
      show_source: false
      members: [register_layer_tools]
      filters: ["!^_"]

## manage_blocks

::: multicad_mcp.mcp_tools.tools.blocks
    options:
      show_source: false
      members: [register_block_tools]
      filters: ["!^_"]

## manage_entities

::: multicad_mcp.mcp_tools.tools.entities
    options:
      show_source: false
      members: [register_entity_tools]
      filters: ["!^_"]

## manage_files

::: multicad_mcp.mcp_tools.tools.files
    options:
      show_source: false
      members: [register_file_tools]
      filters: ["!^_"]

## manage_session

::: multicad_mcp.mcp_tools.tools.session
    options:
      show_source: false
      members: [register_session_tools]
      filters: ["!^_"]

## export_data

::: multicad_mcp.mcp_tools.tools.export
    options:
      show_source: false
      members: [register_export_tools]
      filters: ["!^_"]

## prompt_user

::: multicad_mcp.mcp_tools.tools.interaction
    options:
      show_source: false
      members: [register_interaction_tools]
      filters: ["!^_"]

## run_lisp

::: multicad_mcp.mcp_tools.tools.lisp
    options:
      show_source: false
      members: [register_lisp_tools]
      filters: ["!^_"]

## manage_layouts

::: multicad_mcp.mcp_tools.tools.layouts
    options:
      show_source: false
      members: [register_layout_tools]
      filters: ["!^_"]
