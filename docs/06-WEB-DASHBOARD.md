# Web Dashboard

## Overview

The server has a web page that shows a drawing and its data: one that is open in a CAD, or any DWG or DXF file of the computer. To learn how to use it, start with the [User Guide](07-USER-GUIDE.md#the-dashboard). This page has the details.

It is in Spanish if the browser is, and in English if not. The texts are in `web/static/i18n.js`. The errors of the server are always in English.

![The dashboard with the plan of a house](images/dashboard.png)

## Access

When the server is running, the dashboard is available at (default: 8888):

```
http://localhost:8888
```

Each server has its own drawings and its own dashboard. If the port is taken, for example because the MCP client starts two servers, the next free one is used. Ask the assistant to open the dashboard (`open_dashboard`), and it opens the right one.

It updates itself a few seconds after the MCP tools stop working on the drawing.

It does not update itself, until you press "Refresh", if:

- You change the drawing by hand in the CAD.
- The last update took more than 8 seconds, because the CAD cannot do anything else meanwhile. A message says that the drawing may have changed.

It waits while its browser tab is hidden, or while a list of entities or a block is open, so as not to close it.

## Features

### Drawing

**Choosing what to see**, in the menu on the left

- "Open file…" opens any DWG or DXF file of the computer, up to 512 MB. It needs no CAD, and it does not change the drawing of the CAD or of the assistant. DWG files need CADCraft: the page asks before downloading it
- The file is read once, and never written. To see later changes, open it again. Opening another one replaces it
- "Open in the CAD" has the drawings that are open in the chosen CAD. Choosing one makes it the active one
- The list of CADs says which ones are open, closed or not installed, and has the mode without a CAD. Choosing one changes it also for the assistant. It asks before opening one that is closed
- "Refresh" looks again for what is open
- The other sections and "Export" are also of what you choose
- If part of a file cannot be read, because it is damaged, a message says so

**Drawing Viewer**

- It is the first thing that the page shows
- Shows model space with its colors, texts, blocks, hatches, external references and images
- The tabs under the drawing are the model and the layouts, as in the CAD. A layout is its sheet of paper with the model in its viewports. The ones that do not look from above are empty
- Zoom with the wheel, move by dragging, and "Fit" to see everything
- Turn layers on and off, only in the viewer. They are in a tree with the external references, the images and the linked tables, and turning a reference off turns off all it contains
- Click inside a closed polyline or circle to see its area, perimeter, layer, handle and name (the metadata `name`)

The drawing is prepared after opening the page, pressing "Refresh" or changing the drawing or the CAD, and updated as the rest of the page. Layers that are off or frozen are not shown. The images and the external references are read from their own files and drawn; the DWG ones need CADCraft, which the page offers to install. They are looked for in the path that the drawing has, which can be full or start in the folder of the drawing, and then in that folder. PDF underlays, and the linked files in the mode without a CAD, are not drawn. Neither are they with "Open file…" if the page is open in another computer, as only that file arrives. A notice on the right names the files that are missing.

Each linked file is read once, in other processes, and what it draws is kept in `%USERPROFILE%\.multicad-mcp\cache` (2 GB at most, then the oldest is deleted). So a drawing with many large references takes long only the first time, or when one of them changes. Deleting the folder is safe. In the model, a hatch with too many lines is drawn with fewer of them. An annotative text that an old file keeps once for each scale is seen once, for the scale of its viewport.

**Download**

- "Download HTML" saves the drawing and its viewer in a single file, which works without the server or a CAD. It is a copy: it does not change with the drawing.

With a CAD, all the page reads a temporary DXF copy that the CAD writes, which is much faster than asking for each object. A drawing with 10,000 entities and 450 blocks takes 5 to 10 seconds.

### The other sections

- **"Summary"**: the program, the drawing, and how many entities, layers and blocks there are
- **"Entities"**: the entities by type, in pages of 500, with handle, layer, color, length or radius, area and perimeter
- **"Layers"**: color, whether they are visible, and number of entities. They cannot be changed here
- **"Blocks"**: how many times each one is inserted, and how many entities it has
- **"Console"**: the last messages of the server

"Export" writes an Excel file of the drawing that is shown, in the `sheets` folder of the output directory.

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
      "Name": "WALLS",
      "ObjectCount": 1,
      "Color": "white",
      "Linetype": "Continuous",
      "Lineweight": "-3",
      "IsLocked": false,
      "IsVisible": true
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
      "Name": "Door",
      "Origin": [0.0, 0.0, 0.0],
      "ObjectCount": 4,
      "IsXRef": false,
      "Comments": "",
      "Count": 5
    }
  ]
}
```

### GET `/api/cad/entities`

Get entities from the drawing, in pages: `?type=Circle&page=1&limit=500`. Without `type`, all of them.

```json
{
  "success": true,
  "entities": [
    {
      "Handle": "9D",
      "ObjectType": "AcDbCircle",
      "Layer": "FURNITURE",
      "Color": "ByLayer",
      "Length": 0.0,
      "Area": 0.95,
      "Radius": 0.55,
      "Circumference": 3.456,
      "Name": ""
    }
  ],
  "pagination": {"page": 1, "limit": 500, "total": 1, "total_pages": 1, "type": "Circle", "dxf_type": "CIRCLE"}
}
```

### GET `/api/cad/plan`

Get the visible part of model space, or of a layout with `?layout=Layout1`. The paths are SVG, in whole numbers, and the longest side of the drawing is 1,000,000. `boxes` has the left, top, right and bottom of each path. `places` has where each path starts to count, and how many of its steps are one unit: a point of a path is at `left + x / steps`, `top + y / steps`. A `weight` of 0 means that the shape is filled. The layers of an external reference are `reference|LAYER`, or `outer|inner|LAYER` if it is inside another one. An image or a table linked to a file has `file:photo.png` instead of its layer. `not_drawn` has the linked files that are not drawn, in the same way: `reference|plan.pdf`.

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
      {"layer": "ROOMS", "color": "#ff0000", "weight": 0.25, "paths": ["M0 0l1000000 0"], "boxes": [[0, 0, 1000000, 0]], "places": [[0, 0, 1]]}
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

- The CAD does one thing at a time, so the page waits for the tools to use it, and the tools for the page.
- The file opened with "Open file…" has its own copy in memory (`web/page_file.py`). It does not wait for the CAD.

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

Change the port with `dashboard.port` in `%USERPROFILE%\.multicad-mcp\config.json`.

### Static Files

Dashboard static files are located in `src/multicad_mcp/web/static/`. The server automatically mounts these at `/static/`.

## Troubleshooting

- **The list of the CAD is empty**: choose the program in "Open in the CAD". If it does not connect, close its open windows, such as a trial notice, and press Esc in it.
- **The page shows old data**: press "Refresh". For a file, open it again.
- **A reference is missing**: the notice on the right has its name. Check that its file is in the path that the drawing has, or next to the drawing, and open it again. A DWG one needs CADCraft.
- **A drawing with many references is slow**: only the first time, while they are read. If it always is, check that the folder `%USERPROFILE%\.multicad-mcp\cache` can be written.
- **It is slow with a CAD**: most of the time is the CAD writing the copy. Hide the tab of the browser if you are not using it.
- **Anything else**: the reason of an error is in "Console".
