# Changelog

All notable changes to multiCAD-mcp will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- **Which CAD is used**: say it in the prompt, and `connect|bricscad` or `connect|dxf` (without a CAD) changes it at any time. With no CAD open, or several, the assistant gets the options of the computer to propose them, instead of opening or using one on its own.
- **Settings and logs** are in the folder of the user, `%USERPROFILE%\.multicad-mcp`. If you edited `src/config.json`, copy to `config.json` in that folder only what you changed. A `config.json` in the current folder is no longer read, the log no longer grows without a limit, and a wrong value is an error.
- **Several servers at once**: each one has its own dashboard, on the next free port if 8888 is taken. `open_dashboard` opens the one with your drawing.
- **One package**: the code is in `multicad_mcp`, so `from adapters import …` is now `from multicad_mcp.adapters import …`. Starting it with `src/server.py` still works.
- **FastMCP 4.2 / MCP SDK 2.4**: Raised the minimum versions, and moved to the `fastmcp` import path. They need **Python 3.11** or newer.
- **Safer default**: `output.allow_arbitrary_paths` now ships as `false`. Set it to `true` in `config.json` to save outside the output directory.
- **Save**: `save` alone saves the drawing in its own file. It is an error to replace another drawing without `overwrite` (`save|plan.dwg|||true`).
- **Close**: `close` is an error if there are unsaved changes, instead of discarding them. Use `close|true` or `close|false`.
- **Active drawing**: every tool works on the drawing that is active in the CAD, also if the user changed it by hand.
- **Colors and layers**: an unknown color is an error, instead of white, and a missing layer is created, instead of using layer 0.
- **Select** uses the filters of the CAD, so it is several times faster in large drawings. `select|type|line` finds only lines, not polylines or construction lines, and a failed search is an error instead of an empty result.
- **JSON export** returns 500 entities, without the empty values, and says where to continue (`limit`, `offset`). The answers of `export_data`, `manage_layers` and `manage_blocks` no longer have a second copy of the data. An export that fails says why.
- **Screenshots**: `screenshot` and `export_view` give the model an image that it can see, instead of a long text.
- **Shorter answers**: the JSON of every tool has no indentation.
- **Fewer dependencies**: 13 packages less to install (`fastmcp[tasks]`, which nothing used, `pydantic-settings` and `typing-extensions`).
- **Copy and paste** do not use the clipboard. `paste` returns the new handles.

### Added

- **Dashboard in English** or Spanish, as the browser. Before, it was only in Spanish.
- **User guide**, in English and Spanish, and a corrected page of the dashboard.
- **Any file in the dashboard**: "Open file…" shows a DWG or DXF file of the computer, without a CAD and without changing the drawing of the assistant. The list of the CADs and their open drawings are now in the menu on the left.
- **AutoLISP**: new `run_lisp` tool. The assistant writes code, runs it in the CAD and gets its value or its error. The user sees the code, with the parts that can touch files or programs named, and has to accept it each time. If it fails or takes too long, the drawing goes back to how it was. Useful routines can be saved with a name. Calling an AutoLISP routine with `command`, which hangs AutoCAD, is an error at once.
- **DWG files without a CAD**: with `connect|dxf` and the program of [CADCraft](https://github.com/storytold/cadcraft), `open` reads DWG files and `save` writes them as a copy. The original is never replaced. `install_cadcraft` downloads or updates the program, when the assistant proposes it.
- **Confirmation**: the user has to accept what has no undo (`save` with `overwrite`, `close|false`), if the MCP client can ask. Every tool also says if it only reads or if it can delete.
- **Progress reporting** for batch drawing and data export.
- **Command line**: `multicad-mcp` with `--transport`, `--host`, `--port` and `--no-dashboard`. Contributed by Jose Manuel Caamaño (#5).
- **Native lists and objects**: Tools accept real JSON arrays and objects as well as text. Contributed by Jose Manuel Caamaño (#5).
- **View control** in `manage_session`: `zoom_window`, `zoom_center`, `set_view_preset` and `set_visual_style`. Contributed by Jose Manuel Caamaño (#9).
- **Shorthand in `manage_session`**: `zw|0,0|100,50`, `view|top`, `undo|3`. Contributed by Jose Manuel Caamaño (#9).
- **Hatches** in `draw_entities`: `hatch` with pattern, scale and angle, from points or from an existing entity. Contributed by Jose Manuel Caamaño (#20).
- **Find and replace text** in `manage_entities`: `find_text` and `replace_text` for TEXT, MTEXT and block attributes, with layer, case and regular expression options. Contributed by Jose Manuel Caamaño (#21).
- **Ask the user**: New `prompt_user` tool to pick a point or an entity, or type a distance or a text, in the CAD window. It cancels itself if nobody answers. Contributed by Jose Manuel Caamaño (#10).
- **Audit** in `manage_entities`: finds zero-length lines, duplicates and entities on layer 0, without changing the drawing. Contributed by Jose Manuel Caamaño (#8).
- **Purge** in `manage_layers`: deletes the unused layers and says why the others were kept. Contributed by Jose Manuel Caamaño (#8).
- **PDF plotting**: `save|plan.pdf|pdf|A1` writes a vector PDF with the plotter of the CAD, from A4 to A0. Contributed by Jose Manuel Caamaño (#11).
- **Areas** in `manage_entities`: `area` measures closed entities, by handle or by layer, in drawing units and m². Contributed by Jose Manuel Caamaño (#12).
- **Metadata** in `manage_entities`: `set_metadata` and `get_metadata` keep custom data, such as fire resistance or a cost code, inside the entities of the drawing. Contributed by Jose Manuel Caamaño (#12).
- **External references and images** in `manage_blocks`: `attach`, `attach_image`, `xrefs`, `reload` and `detach`. Contributed by Jose Manuel Caamaño (#13).
- **Drawing summary** in `manage_session`: `summary` gives the units, the size and the entities by type and layer. Contributed by Jose Manuel Caamaño (#14).
- **What is here** in `manage_entities`: `at` finds the closed outlines around a point, with their area and metadata. Contributed by Jose Manuel Caamaño (#14).
- **Labels and dimensions of rooms** in `manage_entities`: `label` writes the name and an area that updates itself, and `dimension_outline` adds overall dimensions or one for each side. Contributed by Jose Manuel Caamaño (#15).
- **DXF files without a CAD**: `--cad dxf` draws, measures, edits and plots DXF files with the same tools and no CAD application, based on the engine by Jose Manuel Caamaño (#7).
- **Drawing viewer** in the dashboard: shows the drawing with zoom, layers and the area of each room, and downloads it as a single HTML file. Contributed by Jose Manuel Caamaño (#14, #18).
- **Intersections** in `manage_entities`: `intersections` finds where lines, curves and blocks cross. Contributed by Jose Manuel Caamaño (#18).
- **Snap points** in `manage_entities`: `snap` finds the exact end, midpoint or center near a point. Contributed by Jose Manuel Caamaño (#18).
- **Offset, fillet, chamfer, explode and match properties** in `manage_entities`, with a CAD and on DXF files. Contributed by Jose Manuel Caamaño (#16).
- **Trim, extend, join and boundary** in `manage_entities`, with a CAD and on DXF files. `boundary` draws the outline of the room around a point. Contributed by Jose Manuel Caamaño (#17).
- **Sheets to plot**: New `manage_layouts` tool, with a CAD and on DXF files. It creates layouts from A4 to A0 with a frame, a title block and the drawing at a scale. Contributed by Jose Manuel Caamaño (#19).
- **Layer templates** in `manage_layers`: `template|aeco` creates a set of layers for architecture, `aia` with American names and `mep` for services. Contributed by Jose Manuel Caamaño (#19).
- **Walls and windows for CE3X** in `manage_entities`: `envelope` measures the facades of a floor by orientation, with their windows, for the energy certificate. Contributed by Jose Manuel Caamaño (#19).
- **PDF at its real scale**: `save|plan.pdf` plots the active layout on its own sheet. With a paper, such as `save|plan.pdf|pdf|A3`, it is fitted to it as before.
- **Faster dashboard**: it reads the drawing from one copy, instead of asking the CAD for each object. A drawing with 10,000 entities and 450 blocks took more than a minute, and now some seconds.
- **Choose the CAD in the dashboard**: a list with the ones of the computer, and the mode without a CAD. It changes also for the assistant.
- **External references and images in the dashboard**: they are drawn, also the nested ones, with "Open file…" and from the CAD. They are looked for in the path that the drawing has, and then in its folder.
- **Structure of the references**: the layers of the viewer are in a tree, with each file inside the one that contains it. What is not drawn, such as a PDF, is marked.
- **Large drawings in the dashboard**: the external references are read once, several at a time, and kept for the next time. A drawing with 25 references, two of them huge, took more than 4 minutes for each layout: now about one the first time, and then 2 seconds.
- **Exact small texts** in the viewer when something is very far from the rest of the drawing, annotative texts only once, and no spots from hatches with an open boundary.
- **Layouts in the dashboard**: "Drawing" is now the first thing that the page shows, with the tabs of the model and the layouts under the drawing, as in the CAD.
- **Dashboard that updates itself** a few seconds after the tools stop working on the drawing.
- **Open files** in `manage_files`: `open|C:/drawings/plan.dwg`.
- **Continuous integration**: Unit tests and type checking on Windows for every pull request.

### Fixed

- **Screenshot** showed the windows in front of the CAD instead of the CAD. It no longer takes the focus either, and it works in BricsCAD.
- **Export**: arcs had no length in AutoCAD, frozen layers were shown as visible, and in BricsCAD the blocks were counted as 0 and the locked layers were left out. A text that starts with `=` is no longer an Excel formula.
- **PDF of a layout** without a CAD: the viewports of a layout that was never open in the CAD were empty, and an empty layout had the model.
- **Disconnect** connected again at once to refresh the dashboard. The dashboard also said that it was connected after closing the CAD.
- **Connecting** waited one second for each CAD that was not open.
- **Claude Desktop** could not use any tool: "this connection serves the handshake protocol era" (#33).
- **`manage_session`** did not wait for the other calls, and `summary` could describe the previous drawing after changing it by hand.
- **Two calls at once** could draw in different drawings. Now only one uses the CAD at a time, and the dashboard waits too.
- **Switch** in BricsCAD said that it worked while its window was minimised, but the active drawing was the same.
- **Move, rotate, scale, copy, color, layer and delete** counted entities that did not exist. Now they say which ones were skipped.
- **Entity counts** of the dashboard left out the less common types, such as 3D solids.
- **Dashboard**: other web pages could read the drawing through the browser. Removed `/api/debug/registry`.
- **What is here**: `at` did not find a circle from its exact center.
- **Installed package**: it now includes the files of the web dashboard.
- **Multileaders**: `mleader` in shorthand format always failed because its points were not read.
- **Splines**: `spline` entities failed with a COM argument error. They are now drawn, open or closed. Only cubic splines are supported.
- **Busy CAD**: Calls that the CAD application rejects while it is busy are now retried for up to 10 seconds. Before, exports could silently contain `Unknown` entities. If the CAD stays busy, the export fails with a clear message.
- **Wrong CAD**: With several CAD applications installed, the server uses the one that is running instead of launching another, and says so if it is busy instead of connecting to a different one.
- **Save as DXF and PDF**: `save` wrote a DWG named `plan.pdf.dwg` or `plan.dxf.dwg` and reported success. It now writes the requested format, or fails with the reason.
- **Save location**: `save` now returns the path of the file actually written, and says so when it differs from the requested location.

---

## [0.2.1] - 2026-06-27

### Added

- **Table Entity Support**: Added support for drawing native table entities using the `table` command in `draw_entities` (shorthand alias `tab`).
- **Bypass path traversal restrictions**: Added `allow_arbitrary_paths` configuration parameter in `output` settings. This allows users to save drawings to any absolute path on their host system, bypassing standard path traversal protection if explicitly enabled.
- **Selection mapping for tables**: Registered `table` to map to `AcDbTable` in entity selections.

### Fixed

- **Type Checking Warning**: Fixed a type-checking error in `DrawMLeaderRequest` initialization where `text_height` could resolve to `Any | None` instead of a non-nullable `float`.

---

## [0.2.0] - 2026-03-14

### Security (CRITICAL)

- **Path Traversal Prevention**: Added `_validate_export_path()` to prevent directory traversal attacks in file export operations.
- **Command Injection Mitigation**: Added `_sanitize_command_input()` to sanitize CAD command inputs, preventing malicious command injection.
- **Thread-Safe Singletons**: Implemented double-checked locking pattern in `AdapterRegistry` and `ConfigManager` for thread-safe operation.
- **COM Initialization Safety**: Improved error handling in `connection_mixin.py` for COM initialization across threads.

### Added

- **Block attribute management**: `get_attrs` and `set_attrs` actions in `manage_blocks` — read and write attribute tag values on block references.
- **Modern packaging**: `pyproject.toml` with full project metadata, dev/docs dependency groups, `[tool.ruff]`, `[tool.mypy]`, `[tool.interrogate]`, and `[tool.pytest]` configuration.
- **MkDocs documentation site**: Material theme with auto-generated API reference via mkdocstrings.

### Changed

- **Unified tool architecture**: 55 specific CAD commands replaced by 7 unified dispatch tools using compact shorthand format (~85% token reduction).
  - `manage_session` (11 actions), `draw_entities` (10 types), `manage_blocks` (6 actions), `manage_layers` (9 actions), `manage_files` (5 actions), `manage_entities` (10 actions), `export_data` (4 combinations).
- **Auto-named exports**: Excel export defaults to `[drawing_name]_data.xlsx` instead of `drawing_data.xlsx`.
- **Excel improvements**: autofilter enabled on all sheets (Entities, Layers, Blocks); `limit=0` ensures full export.
- **Dashboard refactor**: removed background refresher thread; export and refresh run directly on MCP thread; centralized configuration in `config.json` (port 8888).
- **Test suite**: expanded from 62 to 171 tests.

### Performance

- **O(n*m) → O(1) Optimization**: Optimized entity lookup in `set_entities_color_bylayer()` using `HandleToObject()` API.
  - Replaced inefficient nested loop iteration with direct handle-to-object lookups.
  - Expected 60%+ improvement on drawings with 10,000+ entities.

### Bug Fixes

- **Missing Return Statement**: Fixed `_paste()` function missing return value in `entities.py`.
- **Hardcoded Version**: Updated `web/api.py` to import version from `__version__.py` instead of hardcoding.
- **JSON Error Handling**: Added JSON error handling in `_set_color_bylayer()` with proper error messages.
- **Coordinate Validation**: Improved coordinate parsing with better error messages in paste operations.

---

## [0.1.3] - 2026-02-12

### Changed - Mixin Architecture Refactor

Major refactoring of the adapter layer for better maintainability.

#### Architecture

- **Mixin-based adapter**: `autocad_adapter.py` reduced from 3,198 to 99 lines.
- **11 specialized mixins**: Each mixin handles a specific responsibility (Utility, Connection, Drawing, Layer, File, View, Selection, Entity, Manipulation, Block, Export).
- **AdapterRegistry**: Encapsulated global state in singleton class.
- **Removed NLP**: Natural language processor removed (use direct tool calls).

#### Bug Fixes

- Fixed `@staticmethod` error in `validate_lineweight`.

#### Improvements

- **Refactored `DrawingMixin`**: Reduces boilerplate code in drawing methods using `_finalize_entity` helper.
- **Simplified `draw_mleader`**: Extracted complex fallback logic to improve readability.
- **Documentation**: Simplified `README.md` and updated documentation structure.

---

## [0.1.2] - 2025-12-09

### Added

- **Block creation**: `create_block` tool (from handles or selection).
- Core methods: `create_block_from_entities()`, `create_block_from_selection()`.
- 7 new tests (42 total).

### Changed

- Direct instantiation: `AutoCADAdapter(cad_type)` replaces factory.
- Context managers: `com_session()`, `SelectionSetManager`.
- Performance: `PickfirstSelectionSet` for fast entity access.

---

## [0.1.1] - 2025-11-22

### Added - Batch Operations

**13 batch operation tools** (legacy tools replaced by current unified architecture in 0.2.0):

- Drawing: `draw_lines`, `draw_circles`, `draw_arcs`, `draw_rectangles`, `draw_polylines`, `draw_texts`, `add_dimensions`.
- Layers: `rename_layers`, `delete_layers`, `turn_layers_on`, `turn_layers_off`.
- Entities: `change_entities_colors`, `change_entities_layers`.

---

## [0.1.0] - 2025-11-12

### Initial Release

- **Multi-CAD support**: AutoCAD, ZWCAD, GstarCAD, BricsCAD.
- **FastMCP 2.0** server with MCP tools.
- **Universal adapter** via COM API.
- **Excel export** with locale support.
- **Type safety**: 100% type hints.
- **Testing**: Comprehensive test suite.
