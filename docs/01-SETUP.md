# 01 - Development Setup

## Prerequisites

- Python 3.11+
- Windows OS with COM support
- CAD application (AutoCAD, ZWCAD, GstarCAD, or BricsCAD), except to work only on DXF and DWG files

## Installation
 
### 1. Install `uv`

`uv` is the recommended Python package manager for this project. To install it on Windows:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

For other methods or platforms, see the [official uv installation guide](https://docs.astral.sh/uv/getting-started/installation/).

### 2. Clone and Setup

```powershell
# Clone
git clone https://github.com/AnCode666/multiCAD-mcp.git
cd multiCAD-mcp

# Install dependencies (creates .venv automatically)
uv sync --dev
uv run python -m pip install --upgrade pywin32

# Verify
uv run pytest tests/ -v
uv run python src/server.py
```

**Note**: If you get an execution policy error:
```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

## Command Line Options

`uv run multicad-mcp` starts the server, like `uv run python src/server.py`. Both accept:

| Option | Effect |
|--------|--------|
| `--transport auto\|stdio\|http` | `auto` (default) uses HTTP in an interactive terminal and stdio otherwise |
| `--host`, `--port` | Address for the dashboard and HTTP mode (default: `%USERPROFILE%\.multicad-mcp\config.json`) |
| `--no-dashboard` | Do not start the web dashboard in stdio mode |
| `--cad auto\|dxf` | Where to start, and the assistant can change it. `auto` (default) uses the CAD that is open. `dxf` works on [files without any](05-REFERENCE.md#dxf-files-without-a-cad) |

**Warning**: The server has no authentication. Keep the host on `127.0.0.1` unless you trust everyone on the network.

## Claude Desktop Integration

Add to `%APPDATA%\Claude\claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "multiCAD": {
      "command": "C:\\path\\to\\multiCAD-mcp\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\multiCAD-mcp\\src\\server.py"]
    }
  }
}
```

**Important**: Use the full path to `.venv\Scripts\python.exe` created by `uv sync`, not the system `py`.

## Project Structure

```
multiCAD-mcp/
├── src/
│   ├── server.py              # Starts the server from the repository
│   └── multicad_mcp/          # The package
│       ├── server.py          # FastMCP entry point
│       ├── __version__.py     # Version, also of the package
│       ├── core/              # CADInterface, settings, exceptions, models
│       ├── adapters/          # CAD implementations
│       │   ├── autocad_adapter.py # The CAD applications, through COM
│       │   ├── mixins/            # Its parts
│       │   ├── ezdxf_adapter.py   # DXF files without a CAD
│       │   ├── dxf/               # Its parts
│       │   └── adapter_manager.py # Which one is in use
│       ├── mcp_tools/         # Shorthand, confirmation and shared code of the tools
│       │   └── tools/         # The 10 tools
│       └── web/               # Web dashboard API and static files
├── tests/                     # pytest tests
└── docs/                      # Documentation
```

## Key Commands

```powershell
uv run pytest tests/ -v                    # Run tests
uv run mypy src/                           # Type check
uv run ruff check src tests                # Lint code (CI checks it)
uv run ruff format src tests               # Format code (CI checks it)
npx -y @modelcontextprotocol/inspector uv run python src/server.py  # MCP Inspector
```

## Git Workflow

### Repository
**URL**: https://github.com/AnCode666/multiCAD-mcp

### Branch Naming
- `feature/<description>` - New features
- `fix/<description>` - Bug fixes
- `refactor/<description>` - Refactoring
- `docs/<description>` - Documentation

### Commit Convention
Use the following format: `<type>(<scope>): <subject>`

- **feat**: New feature
- **fix**: Bug fix
- **docs**: Documentation
- **refactor**: Code refactoring
- **test**: Tests
- **chore**: Build, dependencies

**Example**: `git commit -m "feat(blocks): add insert_block tool"`

### Documentation Website
A change in `docs/` or `src/` is published by itself when it gets to `main` (`.github/workflows/docs.yml`). To see it before: `uv run --extra docs mkdocs serve`.

## Development Tips

1. **Type hints everywhere** - enables IDE autocomplete
2. **Absolute imports** - `from core import X`, not `from ..core`
3. **Log operations** - use `logger.info()` and `logger.debug()`
4. **Test first** - add tests before committing (`uv run pytest tests/ -v`)
5. **Format & Lint** - run `uv run ruff check src/` and `uv run mypy src/` before push

## Next Steps

- [07-USER-GUIDE.md](07-USER-GUIDE.md) - Learn to use it
- [02-ARCHITECTURE.md](02-ARCHITECTURE.md) - Understand the design and how to extend it
- [04-TROUBLESHOOTING.md](04-TROUBLESHOOTING.md) - Debugging guide
