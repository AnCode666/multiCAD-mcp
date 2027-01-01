# Web Dashboard

## Overview

The multiCAD-mcp server includes an integrated web dashboard for real-time monitoring and control of CAD applications. The dashboard provides a user-friendly interface for viewing CAD status, managing layers and blocks, and monitoring entities.

## Access

When the server is running, the dashboard is available at (default: 8888):

```
http://localhost:8888
```

Each server has its own drawings and its own dashboard. If the port is taken, for example because the MCP client starts two servers, the next free one is used. Ask the assistant to open the dashboard (`open_dashboard`), and it opens the right one.

The dashboard provides a real-time monitor of the CAD state. It updates itself a few seconds after the MCP tools stop working on the drawing.

It does not update itself, until you press "Refrescar", if:
- You change the drawing by hand in the CAD.
- The last update took more than 8 seconds, because the CAD cannot do anything else meanwhile. A message says that the drawing may have changed.

It waits while its browser tab is hidden, or while a list of entities or a block is open, so as not to close it.

## Features

### 1. Status Cards

**CAD Connection Status**
- Shows current CAD application type (AutoCAD, ZWCAD, GstarCAD, BricsCAD)
- Displays connection status (Connected/Disconnected)
- Indicates active drawing name

**Statistics**
- Total entity count in active drawing
- Active layer information
- Block library size

**Choosing the CAD**
- The list under "Plano", in the menu on the left, has the CADs of this computer, open, closed or not installed, and the mode without a CAD
- Choosing one changes it for the page and also for the assistant. It asks before opening one that is closed
- "Refrescar" looks again for what is open

### 2. Drawing Section ("Plano")

**Choosing what to see**, in the menu on the left
- "Abrir archivo…" opens any DWG or DXF file of the computer, up to 512 MB. It needs no CAD, and it does not change the drawing of the CAD or of the assistant. DWG files need CADCraft: the page asks before downloading it
- The file is read once, and never written. To see later changes, open it again. Opening another one replaces it
- "Abiertos en el CAD" has the drawings that are open in the chosen CAD. Choosing one makes it the active one
- The other sections and "Exportar" are also of what you choose
- If part of a file cannot be read, because it is damaged, a message says so

**Drawing Viewer**
- It is the first thing that the page shows
- Shows model space with its colors, texts, blocks and hatches
- The tabs under the drawing are the model and the layouts, as in the CAD. A layout is its sheet of paper with the model in its viewports. The ones that do not look from above are empty
- Zoom with the wheel, move by dragging, and "Encuadrar" to see everything
- Turn layers on and off, only in the viewer
- Click inside a closed polyline or circle to see its area, perimeter, layer, handle and name (the metadata `name`)

The drawing is prepared after opening the page, pressing "Refrescar" or changing the drawing or the CAD, and updated as the rest of the page. Layers that are off or frozen, images and the content of external references are not shown.

**Download**
- "Descargar HTML" saves the drawing and its viewer in a single file, which works without the server or a CAD. It is a copy: it does not change with the drawing.

With a CAD, all the page reads a temporary DXF copy that the CAD writes, which is much faster than asking for each object. A drawing with 10,000 entities and 450 blocks takes 5 to 10 seconds.

### 3. Layers Section

**Layer Management**
- View all layers in the active drawing
- Toggle layer visibility directly from dashboard
- Color-coded layer information
- See locked/unlocked status

**Real-time Updates**
- Reflects the changes made with the MCP tools, and after "Refrescar" those made in the CAD

### 4. Blocks Section

**Block Library**
- Browse all blocks in active drawing
- View block properties
- See block references count
- Copy block information

### 5. Entities Section

**Entity Browser**
- List all entities in active drawing
- Filter by entity type (line, circle, arc, text, etc.)
- View entity properties
- Entity count statistics

## API Endpoints

The dashboard uses these backend API endpoints:

### GET `/api/cad/options`
List the CADs of this computer and their state (`open`, `open, but busy`, `installed` or `not installed`), and the mode without a CAD (`dxf`). It opens nothing.

### POST `/api/cad/choose`
Use a CAD from now on, also for the assistant: `{"cad": "bricscad"}`. If it is closed, it is opened. After an error the previous one stays.

### POST `/api/file?name=plan.dwg`
Show a DWG or DXF file, which is the body of the request. After an error the previous one stays. `needs_converter` says that CADCraft is missing or old.

### POST `/api/file/converter`
Download CADCraft, which reads the DWG files.

The `GET` endpoints for layers, blocks, entities and the plan, and the export, read the drawing of the CAD, or that file with `?source=file`.

### GET `/api/cad/status`

Get current CAD connection status.

```json
{
  "success": true,
  "status": {
    "connected": true,
    "cad_type": "autocad",
    "drawings": ["Drawing1.dwg"],
    "current_drawing": "Drawing1.dwg",
    "supported": ["autocad", "zwcad", "gcad", "bricscad"],
    "file": null
  }
}
```

### GET `/api/cad/layers`

Get layers from active drawing.

```json
{
  "success": true,
  "layers": [
    {
      "name": "0",
      "color": 7,
      "frozen": false,
      "locked": false
    }
  ]
}
```

### GET `/api/cad/blocks`

Get blocks from active drawing.

```json
{
  "success": true,
  "blocks": [
    {
      "name": "Block1",
      "count": 5
    }
  ]
}
```

### GET `/api/cad/entities`

Get entities from active drawing.

```json
{
  "success": true,
  "entities": [
    {
      "handle": "ABC",
      "type": "LINE",
      "layer": "0",
      "color": 256
    }
  ]
}
```

### GET `/api/cad/plan`

Get the visible part of model space, or of a layout with `?layout=Layout1`. The paths are SVG, in whole numbers, and the longest side of the drawing is 1,000,000. A `weight` of 0 means that the shape is filled.

```json
{
  "success": true,
  "plan": {
    "name": "plan.dxf",
    "layout": null,
    "layouts": ["Layout1", "Layout2"],
    "units": "m",
    "metres": 1.0,
    "size": [1000000, 500000],
    "background": "#0f172a",
    "layers": ["ROOMS"],
    "shapes": [
      {"layer": "ROOMS", "color": "#ff0000", "weight": 0.25, "paths": ["M0 0l1000000 0"]}
    ],
    "outlines": [
      {"handle": "2F", "layer": "ROOMS", "name": "Hall", "area": 50.0, "perimeter": 30.0, "path": "M0 0L1000000 0L1000000 500000Z"}
    ]
  }
}
```

### POST `/api/cad/refresh`

Manually trigger a dashboard cache refresh.

```json
{
  "success": true,
  "detail": "Refresh completed"
}
```

### GET `/api/health`

Health check endpoint.

```json
{
  "status": "ok",
  "version": "0.2.0"
}
```

## Architecture

### Thread Safety

The dashboard runs in a separate thread from the MCP server to avoid blocking CAD operations. Communication between threads is handled through a thread-safe cache:

- **MCP Thread**: Owns COM objects, updates cache after operations
- **Dashboard Thread**: Reads from cache, provides UI

This design ensures CAD operations remain responsive even during heavy UI activity.

### Cache System

The `DashboardCache` class provides thread-safe read/write operations:

```python
cache = DashboardCache()
cache.update(connected=True, cad_type="autocad")  # From MCP thread
layers = cache.get("layers")  # From dashboard thread
```

Cache is automatically populated when:
- Server connects to CAD application
- Manual refresh is triggered
- The MCP tools have used the CAD, and are idle again

## Configuration

The dashboard provides a real-time view of the CAD state. This is configurable in `%USERPROFILE%\.multicad-mcp\config.json`:

- **Dashboard Port**: Change `dashboard.port` to your preferred port.
- **Manual Refresh**: Click the "Refrescar" button to sync with current CAD state.

### Static Files

Dashboard static files are located in `src/multicad_mcp/web/static/`. The server automatically mounts these at `/static/`.

## Performance Considerations

### Large Drawings

For drawings with 10,000+ entities:

- Initial load may take 1-2 seconds
- Entity filtering is recommended
- Close the dashboard, or leave its tab hidden, if you do not need it

### Network Optimization

- All data is served locally (no external requests)
- WebSocket support not implemented (uses polling via HTTP)
- Cache is regenerated on manual refresh

## Troubleshooting

### Dashboard Shows "No Connection"

1. Verify CAD application is running
2. Check server logs for connection errors
3. Try manual refresh

### Stale Data

1. Click the "Refrescar" button to force update
2. Verify CAD window is not minimized
3. Check for operation locks in CAD application

### Performance Issues

1. Click the "Refrescar" button
2. Filter entity list by type
3. Verify CAD application performance

## Future Enhancements

Planned improvements for v0.3.0+:

- WebSocket support for real-time updates
- Entity property editor
- Layer/block creation from dashboard
- Drawing comparison tools
- Export drawing metadata
- Multi-drawing support
