# 02 - Architecture

## Overview

```
┌─────────────────────────────────────┐
│  FastMCP Server (server.py)         │
│     About 100 operations            │
└──────────────┬──────────────────────┘
               │
       ┌───────┴──────────┐
       │                  │
       ▼                  ▼
┌──────────────┐  ┌──────────────┐
│ Tools Layer  │  │ Config       │
│ (mcp_tools/) │  │ (core/)      │
└──────┬───────┘  └──────────────┘
       │
       ▼
┌────────────────────────────────────┐
│  AutoCADAdapter (Mixin Composition)│
│  ├── UtilityMixin                  │
│  ├── ConnectionMixin               │
│  ├── DrawingMixin                  │
│  ├── LayerMixin                    │
│  ├── ... (17 mixins total)         │
│  └── CADInterface (ABC)            │
└────────────────┬───────────────────┘
                 │
    ┌────────────┼────────────┬───────────────┐
    │            │            │               │
 AutoCAD      ZWCAD      GstarCAD      BricsCAD
    │            │            │               │
    └────────────┼────────────┴───────────────┘
                 ▼
        Windows COM Layer (pywin32)
```

---

## Components

### 1. Server (`server.py`)

Entry point that registers **10 unified MCP tools** via FastMCP. These tools act as dispatchers for about **100 operations**.

### 2. Tools (`mcp_tools/tools/`)

10 modules, each providing one unified tool that dispatches multiple CAD commands:

| session.py | `manage_session` | 15 | Connection, view, history, dashboard |
| drawing.py | `draw_entities` | 10 | Unified entity creation |
| blocks.py | `manage_blocks` | 6 | Block management & attributes |
| layers.py | `manage_layers` | 11 | Layer management, queries, purge & templates |
| files.py | `manage_files` | 6 | File operations |
| entities.py | `manage_entities` | 13 | Select, move, rotate, scale, color, find and replace text, audit |
| export.py | `export_data` | 4 | Data extraction & Excel |
| interaction.py | `prompt_user` | 4 | Ask the person at the CAD |
| lisp.py | `run_lisp` | 1 | AutoLISP, with the permission of the user |
| layouts.py | `manage_layouts` | 6 | Sheets to plot |

`mcp_tools/operations.py` has the loop that all of them share: it checks each operation, runs it, and builds the JSON answer.

### 3. Adapter (`adapters/`)

**Mixin-based architecture** - The adapter was refactored from a 3,198-line monolithic file to a composite class using 17 specialized mixins:

```python
class AutoCADAdapter(
    UtilityMixin,       # Helpers, converters, property access
    ConnectionMixin,    # COM connection lifecycle
    DrawingMixin,       # draw_line, draw_circle, etc.
    LayerMixin,         # Layer management
    FileMixin,          # File operations
    ViewMixin,          # Zoom, undo, redo
    SelectionMixin,     # Entity selection
    EntityMixin,        # Entity properties
    ManipulationMixin,  # Move, rotate, scale, copy
    BlockMixin,         # Block operations
    ExportMixin,        # Excel export
    InteractionMixin,   # Ask the person at the CAD
    CADInterface,       # Abstract base class
):
    pass  # All functionality via mixins
```

**Why Mixins?**

- Each file <500 lines (maintainable)
- Single responsibility per mixin
- Easy code review and navigation
- Reduced merge conflicts
- Testable in isolation

**Why Single Universal Adapter?**

- All compatible CADs use identical COM API
- No code duplication (DRY)
- Bug fixes apply to all CAD types
- Add new CAD = add config only

**Without a CAD** - `EzdxfAdapter` (`ezdxf_adapter.py`, with its parts in `adapters/dxf/`) implements the same `CADInterface` on DXF files, with [ezdxf](https://ezdxf.mozman.at/). The tools do not know which adapter they use. It shares with the COM mixins the geometry of outlines, the search of texts, the format of the metadata and the Excel export.

With a CAD, `DxfCopyMixin` uses this adapter too: the CAD writes a temporary DXF copy, with the same handles, and `intersections`, `snap` and the viewer of the dashboard work on it. The geometry is in `crossings.py`.

The viewer draws a plan in three steps, with the modules of `adapters/dxf/`:

1. **Read** (`trace.py`, `hatching.py`): what each file draws, as numpy arrays. Each external reference is read once, by other processes, and `traces.py` keeps the result in `%USERPROFILE%\.multicad-mcp\cache`.
2. **Place** (`placing.py`, `compose.py`): put each file where it is inserted, and in each viewport, with the colors and layers that it has there. `links.py` finds the linked files.
3. **Write** (`svg.py`, `web_plan.py`): SVG paths for the page, in groups with the same style. Each path counts from its own place, so small texts are exact in very large drawings.

If a change makes step 1 give something different, raise `_VERSION` in `traces.py`, so that what was kept is not used.

`EditMixin` never types commands such as `_FILLET`: their options depend on the language of the CAD, and can leave it waiting for an answer. `fillet` and `chamfer` use the geometry of `corners.py` with and without a CAD. `offset` uses the one of the CAD, or `offsetting.py` on DXF files.

`PathMixin` does the same with `trim`, `extend`, `join` (`trimming.py`) and `boundary` (`tracing.py`, on the DXF copy).

`SheetMixin` creates the sheets of the layouts for all the adapters, with the design in `sheets.py`. `LayoutMixin` and `DxfLayoutMixin` only say how to draw on them.

### 4. AdapterRegistry (`adapter_manager.py`)

Singleton class that encapsulates adapter state:

```python
class AdapterRegistry:
    _instances: Dict[str, AutoCADAdapter]  # Cached adapters
    _active_type: Optional[str]            # Current CAD

    def get_adapter(cad_type) -> AutoCADAdapter
    def set_active(cad_type) -> None
    def reset() -> None  # For testing
```

**Benefits over global variables:**

- Thread-safe state management
- Testable (can reset between tests)
- Explicit lifecycle control

### 5. Core (`core/`)

- **CADInterface**: Abstract base class defining 50+ methods
- **ConfigManager**: Singleton with cascading config search
- **Exceptions**: 8 domain-specific exception types

---

## Data Flow

```
┌─────────────┐    MCP     ┌─────────────┐
│ MCP Client  │ ─────────> │  server.py  │
│ (Claude)    │  Protocol  │  (FastMCP)  │
└─────────────┘            └──────┬──────┘
                                  │
                                  ▼
                           ┌─────────────┐
                           │ @cad_tool   │ ← Resolves adapter
                           │  decorator  │ ← Error handling
                           └──────┬──────┘
                                  │
                                  ▼
                           ┌─────────────┐
                           │ Adapter     │ ← get_adapter(cad_type)
                           │ Registry    │
                           └──────┬──────┘
                                  │
                                  ▼
                           ┌─────────────┐
                           │ AutoCAD     │ ← Mixin methods
                           │ Adapter     │
                           └──────┬──────┘
                                  │
                                  ▼
                           ┌─────────────┐
                           │ Windows COM │ ← pywin32/pythoncom
                           │ Layer       │
                           └──────┬──────┘
                                  │
                                  ▼
                           ┌─────────────┐
                           │ CAD App     │
                           │ (AutoCAD)   │
                           └─────────────┘
```

---

## Design Patterns

| Pattern | Location | Purpose |
|---------|----------|---------|
| **Mixin Composition** | AutoCADAdapter | Modular functionality |
| **Singleton** | AdapterRegistry, ConfigManager | Shared state |
| **Context Manager** | com_session, SelectionSetManager | Resource cleanup |
| **Decorator** | @cad_tool, @com_safe | Cross-cutting concerns |
| **Abstract Base** | CADInterface | Contract definition |
| **Dataclass** | All configs | Type-safe configuration |

---

## Exception Hierarchy

```
MultiCADError
├── CADConnectionError     (cad_type, reason)
├── CADOperationError      (operation, reason)
├── InvalidParameterError  (param, value, expected)
│   ├── CoordinateError
│   └── ColorError
├── LayerError             (layer_name, reason)
├── CADNotSupportedError   (cad_type, supported_cads)
└── ConfigError            (config_file, reason)
```

**Benefits:**

- Context-rich error messages
- Granular error handling
- Clear debugging info

---

## Extending the System

### 1. Adding a New Drawing Operation

1.  **Define in `CADInterface`**: Add the abstract method to `src/multicad_mcp/core/cad_interface.py`.
2.  **Implement in Mixin**: Add the implementation to the relevant mixin in `src/multicad_mcp/adapters/mixins/`.
3.  **Add MCP Tool**: Register the tool in `src/multicad_mcp/mcp_tools/tools/` using the `@cad_tool` decorator.
4.  **Add Test**: Ensure the new operation is covered in `tests/`.

### 2. Adding a New CAD Application

If it's **COM-compatible** (same API as AutoCAD), just add its `prog_id` to `%USERPROFILE%\.multicad-mcp\config.json`. The universal adapter handles it automatically.

### 3. Adding a New Tool Category

1.  **Create Module**: Add a new file in `src/multicad_mcp/mcp_tools/tools/`.
2.  **Register in Server**: Call the registration function in `src/multicad_mcp/server.py`.

---

## Architectural Strengths

### 1. Clean Layer Separation

```
Core (abstractions) ← Adapters (implementation) ← Infrastructure ← Tools ← Server
```

- **0 circular dependencies**
- Each layer only knows the one below
- Easy to replace implementations

### 2. 100% Type Safety

- Type hints on all functions
- Dataclasses for configuration
- mypy-clean (no type errors)

### 3. Robust Resource Management

```python
# Context managers ensure cleanup
with com_session():
    # COM initialized
    with SelectionSetManager(doc, "TempSet") as ss:
        # Selection set created
        ss.SelectAll()
    # Selection set deleted
# COM uninitialized
```

### 4. Performance Optimizations

| Optimization | Impact |
|--------------|--------|
| Connection pooling | Avoids 5-20s reconnections |
| Batch operations | 60-70% fewer API calls |
| PickfirstSelectionSet | Fast entity access |
| Deferred refresh | `_skip_refresh=True` for batches |
| LRU cache | `@lru_cache` on `get_adapter` |

---

## Configuration

The defaults are in `src/multicad_mcp/core/config.py`. `%USERPROFILE%\.multicad-mcp\config.json` changes some of them, and needs only those. The logs are in the same folder. `MULTICAD_DIR` uses another folder.

Type-safe via dataclasses:

```python
@dataclass
class CADConfig:
    type: str
    prog_id: str
    startup_wait_time: float

@dataclass
class DashboardConfig:
    port: int
    host: str = "127.0.0.1"

@dataclass
class ServerConfig:
    cad: Dict[str, CADConfig]
    output: OutputConfig
    dashboard: DashboardConfig
    logging_level: str = "INFO"
```
