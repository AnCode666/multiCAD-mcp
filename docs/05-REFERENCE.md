# 05 - Tool Reference

## Summary

**10 unified MCP tools** providing access to about **100 operations** via a shorthand dispatch format:

| Unified Tool | Actions | Category |
|--------------|---------|----------|
| `manage_session` | connect, disconnect, status, summary, zoom_extents, zoom_window, zoom_center, set_view_preset, set_visual_style, undo, redo, screenshot, export_view, check_running, install_cadcraft, open_dashboard, list_supported | Connection & Control |
| `draw_entities` | line, circle, arc, rect, polyline, spline, text, dimension, leader, mleader, table, hatch | Drawing |
| `manage_blocks` | list, info, insert, create, get_attrs, set_attrs, attach, attach_image, xrefs, reload, detach | Blocks |
| `manage_layers` | create, delete, rename, on, off, set_color, is_on, list, info, purge, template | Layers |
| `manage_files` | save, open, new, close, list, switch | Files |
| `manage_entities` | select, move, rotate, scale, set_color, set_layer, set_color_bylayer, copy, paste, delete, find_text, replace_text, audit, area, set_metadata, get_metadata, at, intersections, snap, label, dimension_outline, offset, fillet, chamfer, explode, matchprop, trim, extend, join, boundary, envelope | Entities |
| `export_data` | scope=all/selected, format=json/excel | Export |
| `prompt_user` | point, entity, distance, string | Ask the user |
| `run_lisp` | — | Run AutoLISP, with permission |
| `manage_layouts` | create, list, activate, delete, viewport, titleblock | Sheets to plot |

---

## Shorthand Format

All tools accept operations as a **plain-text shorthand** (one per line), which is far more token-efficient than JSON:

```
# draw_entities
line|0,0|100,0|red|walls
circle|50,40|10|blue
table|0,0|4|3|3|15|Precios|Item;Cant;Val|Acero;10;150~~Mano;5;120

# manage_layers
create|walls|red|50
off|Defpoints,notes

# manage_entities
select|layer|walls
move|A1B2,C3D4|10|5
```

JSON arrays are also accepted for backwards compatibility.

---

## manage_session

Connection lifecycle, view control, and history.

```
connect                          # use the CAD that is open
connect|bricscad                 # use this one, and open it if needed: autocad, bricscad, zwcad, gcad
connect|dxf                      # work on DXF and DWG files without a CAD
disconnect                       # release COM connection
status                           # current connection status
summary                          # units, size, and entities by type and layer
check_running                    # what this computer has: open, installed, and files without a CAD
list_supported                   # list available CAD types
zoom_extents                     # fit view to all entities (short: ze)
zoom_window|0,0|100,50           # zoom to a rectangle (short: zw)
zoom_center|50,25|30             # center on a point; 30 = view height in units (short: zc)
set_view_preset|sw_iso           # top, bottom, front, back, left, right, sw_iso, se_iso, ne_iso, nw_iso (short: view)
set_visual_style|conceptual      # 2d, wireframe, hidden, realistic, conceptual, shaded, xray (short: style)
undo                             # undo 1 action
undo|3                           # undo 3 actions
redo                             # redo 1 action
screenshot                       # capture window (includes UI chrome)
export_view                      # render drawing internally (works obscured)
install_cadcraft                 # download or update what DWG files need without a CAD
open_dashboard                   # open web dashboard in browser
```

**Which program is used:** say it in the prompt ("use BricsCAD", "do it without a CAD"). If nobody says it, the CAD that is open is used. With none or several open, nothing is drawn: the answer lists the options of the computer, for the assistant to propose them. Only `connect` with a name opens a program. If no CAD is installed, it works on files.

**`summary`:** describes the drawing without exporting it. `types` (DXF names) and `layers` count the entities of model space. `min`, `max` and `size` are those of the active `space`, in drawing units, and `size_m` is added if the drawing has units.

---

## draw_entities

Create geometric entities. Shorthand: `type|param1|param2|...|color|layer`

```
line|start|end|color|layer                    → line|0,0|10,10|red|walls
circle|center|radius|color                    → circle|5,5|3|blue
arc|center|radius|start_angle|end_angle       → arc|0,0|5|0|90
rect|corner1|corner2|color                    → rect|0,0|20,15
polyline|pts(;sep)|closed|color               → polyline|0,0;10,10;20,0|closed
spline|pts(;sep)|closed|color                 → spline|0,0;5,10;10,0
hatch|pts(;sep) or handle|pattern|scale|angle|color|layer → hatch|0,0;10,0;10,10|ANSI31|2|45
text|pos|text|height|color                    → text|5,5|Hello World|2.5
dimension|start|end|color                     → dimension|0,0|10,0
leader|pts(;sep)|text|height|color|layer      → leader|0,0;10,10|My note|2.5|red
leader|group1~~group2|text|...                → leader|0,0;10,10~~20,0;10,10|Label
table|ins|rows|cols|row_h|col_w|title|headers|data → table|0,0|4|3|3|15|Precios|Item;Cant;Val|Acero;10;150~~Mano;5;120
```

**DEFAULTS:** `color=white`, `layer=0`

**Hatches (aliases `sombreado`, `rayado`):** Give the points of the area, or the handle of an existing closed entity (`hatch|2F1|concrete`). With a handle, the hatch is linked to the entity and follows it when you edit it in the CAD. The pattern is `SOLID` by default, any name the CAD has (`ANSI31`, `AR-CONC`...), or a material in English or Spanish: concrete, brick, steel, sand, gravel, earth.

**Leaders:** first point = arrowhead, last point = text attach. Use `~~` for multi-arrow.

**Tables (alias `tab`):** Row 0 is Title, Row 1 contains column Headers, Row 2 onwards are Data rows. Semicolon `;` separates column/cell values. Double tildes `~~` separate data rows.

---

## manage_layers

```
create|name|color|lineweight     → create|walls|red|50
delete|name                      → delete|temp
rename|old|new                   → rename|Layer1|furniture
on|names(,sep)                   → on|walls,doors
off|names(,sep)                  → off|Defpoints
set_color|name|color             → set_color|0|white
is_on|name                       → is_on|walls
list                             # list all layer names
info                             # full layer details (color, locked, frozen)
purge                            # delete all unused layers
template|name                    → template|aeco
```

**DEFAULTS:** `color=white`, `lineweight=25`

**`purge`:** the CAD decides which layers are unused. It keeps the current one and those used in model space, layouts or block definitions, and `kept` gives the reason. `0`, `Defpoints` and the layers of external references (`xref|layer`) are never deleted. One `undo` brings them all back.

**`template`:** creates a set of layers with their colors and lineweights, and says what each one is for. The layers that exist do not change. One `undo` removes them all.

| Template | Layers |
|----------|--------|
| `aeco` (or `arquitectura`, `edificacion`) | `A-MURO-ESTR`, `A-TABI-PART`, `A-CARP-EXTE`, `A-CARP-INTE`, `A-MOBI-SANI`, `A-COTA-ALIN`, `A-TEXT-ESTA`, `A-PAVI-TRAM`, `E-INST-ELEC`, `E-INST-FONT` |
| `aia` (or `us`) | `A-WALL-FULL`, `A-WALL-PRTN`, `A-DOOR`, `A-GLAZ`, `A-FLOR-FIXT`, `A-ANNO-DIMS`, `A-ANNO-TEXT` |
| `mep` (or `instalaciones`) | `M-HVAC-DUCT`, `P-PLUM-PIPE`, `E-POWR-CBLT`, `F-PROT-EQPM` |

The names follow the style of the usual standards, but none of them is an official list.

---

## manage_blocks

```
list                                           # list all block definitions
info|block_name|include                        → info|Door|both
insert|name|point|scale|rotation|layer|color  → insert|Door|10,20|1.5|90|walls|red
create|name|handles|point|description         → create|MyBlock|A1,B2|0,0|Desc
get_attrs|handle                              → get_attrs|A1B2C3
set_attrs|handle|{"TAG": "value"}             → set_attrs|A1B2C3|{"POLOS": "4P"}
attach|path|point|scale|rotation|name         → attach|C:/work/site.dwg|0,0
attach_image|path|point|width|rotation        → attach_image|C:/work/photo.jpg|0,0|500
xrefs                                         → xrefs
reload|name                                   → reload|site
detach|name                                   → detach|site
```

**`include`:** `info` (default) | `references` | `both`

**External references (xrefs):** `attach` links another DWG, which keeps its own file.

- A relative path starts at the folder of the drawing, which must be saved. The full path is stored.
- `name` is the name of the file by default. Attaching the same file again adds another insertion.
- `xrefs` lists each reference with its `path`, and says if the file is found (`file_found`) and `loaded`.
- `reload` reads the file again after it has changed. If the file is missing, it fails and changes nothing.
- `detach` removes the reference and **all its insertions**.

**`attach_image`:** `point` is the bottom left corner and `width` is in drawing units. The height keeps the proportions. World files are not read. An image is an entity: use its `handle` to move or delete it.

---

## manage_entities

```
select|by|value               → select|layer|walls
move|handles|dx|dy            → move|A1,B2|10|5
rotate|handles|angle|cx|cy   → rotate|A1|45|0|0
scale|handles|factor|cx|cy   → scale|A1|2.0|0|0
set_color|handles|color      → set_color|A1,B2|red
set_layer|handles|layer      → set_layer|A1|walls
set_color_bylayer|handles    → set_color_bylayer|A1,B2
copy|handles                 → copy|A1,B2
paste|base_point             → paste|100,200
delete|handles               → delete|A1,B2
find_text|find|layer|case_sensitive|regex            → find_text|Hall|A-TEXT
replace_text|find|replace|layer|case_sensitive|regex → replace_text|Hall|Lobby
audit                                                # look for common mistakes
area|handles                 → area|A1,B2 (or area|layer|ROOMS)
set_metadata|handles|key|value → set_metadata|A1|fire|EI60
get_metadata|handles         → get_metadata|A1
at|x,y                       → at|10,20
intersections|handles        → intersections|A1,B2 (or intersections|layer|WALLS)
envelope|handle|height|windows|window_height|party|north|units|filename → envelope|A1|2.7|WINDOWS|1.2|2,4
snap|x,y|tolerance|kinds     → snap|10,20|0.5
label|handles|height|layer   → label|A1,B2
dimension_outline|handles|mode|offset|height|layer → dimension_outline|A1|sides
offset|handle|distance|side  → offset|A1|0.3|out (or in, or a point: offset|A1|0.3|5,5)
fillet|handles|radius        → fillet|A1,B2|5
chamfer|handles|distance1|distance2 → chamfer|A1,B2|5|3
explode|handles              → explode|A1,B2
matchprop|source|handles     → matchprop|A1|B2,C3
trim|handle|limits|x,y       → trim|A1|B2,C3|5,0
extend|handle|limits|x,y     → extend|A1|B2
join|handles|tolerance       → join|A1,B2,C3
boundary|x,y|layer           → boundary|5,5|ROOMS
```

**Changes to several entities:** `count` is how many changed. The others are in `skipped`, with the reason. It is an error if none changed.

**`set_color`:** a name, `bylayer`, or a number from 0 to 256. Another value is an error. **`set_layer`** creates the layer if needed.

**`copy` and `paste`:** they do not use the clipboard of Windows. `paste` puts the lower left corner of what was copied at the point, also in another open drawing (only with a CAD), and returns the new handles.

**`by`:** `color` | `layer` | `type`
**`handles`:** comma-separated entity handles (e.g. `A1B2,C3D4`)

**`find_text` / `replace_text`:** cover TEXT, MTEXT and block attributes in model space and all layouts. Case is ignored by default.

- MTEXT formatting is kept: only the visible text is searched.
- `replace_text|Hall|` deletes the text. Leaving out the second `|` is an error.
- Use JSON for texts with `|`, line breaks or outer spaces, or to limit it to some `handles`.
- `skipped` lists the texts left as they were, with the reason: a locked layer, a field, a match with mixed formatting, or an error from the CAD.
- Texts inside block definitions, dimensions, leaders and tables are not searched.

**`audit`:** checks model space and all layouts, without changing anything. Only checks that found something are listed, with their `count` and up to 50 `handles`:

- `zero_length`: lines, polylines and arcs without length.
- `duplicates`: groups with the same type, layer and geometry. Lines, circles, arcs, polylines, points, texts and blocks are compared.
- `layer_0`: entities on layer `0`.
- `unreadable`: entities that the CAD could not read.

**`area`:** area and perimeter of closed polylines, circles, ellipses, splines, regions and hatches, with the totals.

- Values are in drawing units. `area_m2` is added if the drawing has units (`INSUNITS`). Check them: a drawing made in metres can be marked as millimetres.
- A polyline that ends at its first point counts as closed. Open entities, and those without area, are listed in `skipped` and not added up.
- `area|layer|ROOMS` measures model space and leaves out the hatches, which usually fill an outline that is already measured. Give their handles to measure them.
- The CAD does not give the perimeter of ellipses, splines and hatches.
- Up to 200 entities are listed. The totals include all of them.

**`at`:** closed polylines and circles of model space around a point, such as the room at that place. The result is the same as in `area` without the totals, with the smallest one first and the `metadata` of each one. Layers that are off, frozen or locked are included. With `prompt_user`, the user can pick the point.

**`intersections`:** points of model space where lines, polylines, circles, arcs, ellipses, splines and blocks cross or touch, with the two `handles` of each one.

- The contents of blocks are included. Texts, hatches and dimensions are listed in `skipped`.
- Two lines along the same line have none, even if they overlap. Entities at different heights do not cross.
- Up to 200 points are listed, and `count` includes all of them. If too many entities are near each other it fails, and asks for fewer.

**`snap`:** exact points near another one, to draw from them: ends, midpoints and centers of lines, polylines, circles, arcs, ellipses and splines of model space. The nearest is the first, and up to 5 are listed.

- `tolerance` is in drawing units and has no default: 0.5 is half a metre in one drawing and half a millimetre in another.
- `kinds`: some of `endpoint`, `midpoint` and `center`. All of them by default.
- It does not look inside blocks.

With a CAD, both work on a temporary DXF copy that the CAD writes. In large drawings that takes some seconds.

**`envelope`:** outer walls and windows of a floor, to fill in the CE3X energy certificate. It changes nothing in the drawing.

- `handle`: closed polyline or circle around the heated floor. `boundary` can draw it. The result depends on it, so check it: whether it follows the inner or the outer face of the walls is up to the technician.
- `height` and `window_height` are in metres. All the windows of the layer `windows` have the same height.
- `party`: numbers of the sides that touch other buildings, such as `2,4`. Without it, all the sides are facades. Run it once to see the number, `start` and `end` of each side.
- `north`: angle of the north arrow as the CAD measures it. 90 (up) by default, 0 is to the right.
- `units`: `mm`, `cm` or `m`, if the drawing has no units or they are wrong. Check `floor_area_m2`.
- `filename` writes a JSON file in the `data` folder of the output directory.

The result:

- `opacos`: a row for each side, with its orientation (N, NE, E, SE, S, SO, O or NO), length, height and area. `superficie` includes the windows, because CE3X subtracts them.
- `huecos`: windows, each one on the nearest side, with their `cerramiento` (the wall). What is drawn on the same part of a wall is one window, and its width is measured along the wall. A corner window counts only on one side.
- `by_orientation`: total areas of facades and windows. Party walls are not included.
- `skipped`: entities of the layer that are not measured, such as those more than 1 m from the outline.
- Curved walls are split into parts of up to 45°.
- The names of the fields are those of [CE3X-MCP-Server](https://github.com/jmcaamanog/CE3X-MCP-Server). It does not import this file: give it the values.
- The U values and the solar factor are not in the drawing, and roofs and ground floors are not measured.

With a CAD, it works on a temporary DXF copy too.

**`set_metadata` / `get_metadata`:** custom data saved inside the entity (XDATA of the application `MULTICAD_BIM`), up to about 15,000 characters.

- `set_metadata` keeps the other keys. `set_metadata|A1|fire|` deletes one.
- Use JSON for several keys, numbers or texts with `|`: `[{"action": "set_metadata", "handles": "A1,B2", "metadata": {"fire": "EI60", "u_value": 0.28}}]`.
- A copy of the entity has the same metadata.

**`label`:** writes the name and the area inside closed polylines and circles of model space.

- The name is the metadata `name` (or `nombre`, `type`, `tipo`) of the outline. Without it, only the area is written.
- The area is a field: the CAD updates it when the drawing is regenerated after a change. Do not label the outline again, because that adds a second label. The name is plain text.
- The area is in m² if the drawing has units (`INSUNITS`), and in drawing units if not.
- By default, `height` depends on the size of the outlines and is the same for all of them.

**`dimension_outline`:** aligned dimensions outside closed polylines and circles of model space.

- `mode`: `overall` (default) gives the width and the height. `sides` gives each straight side: arcs are left out and counted in `arcs_not_dimensioned`.
- `offset` is the distance to the dimension line, 3 times the text height by default.
- `height` is the height of the text and scales the arrows too. By default, the dimension style decides.
- The dimensions do not follow later changes of the outline.

**`offset`:** draws a parallel line, arc, circle or polyline, with the same layer and color. The original stays.

- `side`: `out` or `in` for closed entities and arcs, or a point of that side. Lines and open polylines always need a point.
- A polyline can give several, for example when a narrow part disappears. If there is no room at that distance, it is an error.

**`fillet` / `chamfer`:** trim or extend two lines to their corner, and join them with an arc or with a straight cut. The longest part of each line, from the corner, is the one that stays.

- `radius` 0, the default, leaves a sharp corner. `distance2` is the same as `distance1` by default.
- The new arc or line takes the layer and color of the first line.
- If the lines are parallel or too short, it is an error and they do not change.

**`explode`:** replaces blocks and polylines by their parts. The arcs stay as arcs, and the visible attributes of a block become texts with their values. The metadata of the original is lost.

**`matchprop`:** gives some entities the layer, color, linetype, linetype scale, lineweight and transparency of `source`.

**`trim` / `extend`:** cut or lengthen a line, an arc or a polyline up to other entities, the `limits`. They can be of any type with lines or curves, also blocks. `trim` accepts circles too, that become arcs.

- In `trim`, the point is on the part to remove. If it is between two limits, two entities are left.
- In `extend`, the point is near the end to extend. Without it, it is the end closest to a limit. The limits must really be on its way: their prolongation does not count.
- If no limit cuts or reaches the entity, it is an error and it does not change.

**`join`:** makes one polyline from lines, arcs and open polylines, in any order and direction, and closes it if the ends meet. It has the layer and color of the first one. The others are deleted.

- The ends must touch. `tolerance` allows gaps up to that distance.
- If an entity does not fit in a single path, the error says which one and nothing changes.

**`boundary`:** draws a closed polyline along the visible lines and arcs around a point of model space, such as the walls of a room, even if they cross or go further than the room. It returns its area.

- It needs no gaps. If there is one, the error says where the loose ends are. If a line ends inside of the outline, it is drawn without it, and `loose_ends` says where.
- What is inside, such as a column, is not subtracted from the area.
- Ellipses and splines are followed with short straight sides.
- It can take several seconds in large drawings.

In both, `layer` is created if needed, and is the current one by default. A locked layer is an error. Each operation is a single undo step.

---

## manage_files

```
save                          # save in its own file
save|path_or_filename|format|paper|overwrite → save|plan.pdf|pdf|A1
open|path                     → open|C:/drawings/plan.dwg
new                           # create new drawing
close|save_changes            → close|true
list                          # list open drawings
switch|drawing_name           → switch|floor_plan.dwg
```

**`format`:** `dwg` | `dxf` | `pdf`. By default, the extension of the file, or `dwg`.

**`paper`:** `A4` | `A3` | `A2` | `A1` | `A0`, only for PDF.

- With `paper`, the PDF has the active space or layout in its current view, scaled to fit it. It is not to scale.
- Without it, an active layout is plotted on its own sheet **at its real scale**, and the model is fitted to A3. If the sheet of the layout is not A4 to A0 in millimetres, it is an error that asks for the paper.
- The page setup of the drawing does not change.
- A model in a 3D view, as in the BIM template of BricsCAD, is plotted in 3D. Change to a plan view first if you need one.
- It is written with the PDF plotter of the CAD (`DWG To PDF` or `Print As PDF`). Without one, `Microsoft Print to PDF` is used, which has fewer paper sizes.
- `open` accepts DWG and DXF files. If the file is already open, it becomes the active drawing.
- Saving with another name makes the open drawing the new file, as `SAVEAS` does in the CAD. The original stays as it was last saved.
- If the name belongs to another drawing, it is an error. Use `save|plan.dwg|||true` to replace it. A PDF is always replaced.
- `close` is an error if there are unsaved changes: use `close|true` to save them or `close|false` to discard them. A DXF without a CAD does not know if it changed, so it always asks unless it is blank.
- `switch` and `open` are an error if the CAD does not go to the drawing.

---

## export_data

Extract entity data as JSON or export to Excel (3 sheets: Entities, Layers, Blocks).

```
scope=all, format=json              # the first 500 entities as JSON
scope=all, format=json, offset=500  # the next ones (limit changes how many)
scope=all, format=excel             # export to [drawing_name]_data.xlsx
scope=selected, format=json         # selected entities as JSON
scope=selected, format=excel, filename=selection.xlsx
```

**Excel columns:** `Handle`, `ObjectType`, `Layer`, `Color`, `Length`, `Area`, `Radius`, `Circumference`, `Name`

---

## prompt_user

Asks the person at the CAD and waits for the answer. One request per call.

```
point|message|base_point     → point|Where does the door go?|0,0
entity|message               → entity|Click the wall to edit
distance|message|base_point  → distance|Room width
string|message               → string|Room name
```

**`timeout`:** seconds to wait, from 15 to 600 (default 60). After that the request is cancelled in the CAD.

Without an answer, `success` is `false` and the result has `cancelled` (Esc), `empty` (Enter without a value), `missed` (entity: click on an empty area) or `timed_out`. For an entity, AutoCAD reports Enter as `cancelled`.

---

## run_lisp

Runs AutoLISP code in the active drawing, for what the other tools cannot do. It needs a CAD.

| Argument | Meaning |
|----------|---------|
| `code` | One or more expressions. The value of the last one is the answer |
| `name` | With `code`, save it with this name if it works. Alone, run the routine saved with it |
| `timeout` | Seconds before cancelling it, from 5 to 600 (default 60) |

Without `code` or `name`, it lists the saved routines. They are `.lsp` files in the `lisp` folder of the output directory, so they can also be loaded in the CAD by hand.

- **The user always sees the code and has to accept it**, also for saved routines. If the MCP client cannot ask, a window of Windows does, on the computer with the CAD. Without an answer in 2 minutes, it is a no. AutoLISP can also change files and programs of the computer, and that has no undo: the question names the functions of the code that can do it, as a help, but read the code too. The question is in Spanish if Windows is, and otherwise in English.
- `command` only runs commands of the CAD. If the code uses it with a routine defined in AutoLISP (`c:NAME`), it stops there with an error that says what to do, because AutoCAD would hang.
- All the changes to the drawing are one step for `undo`.
- After `timeout`, Esc is sent to the CAD, and the answer has `timed_out`.
- If the code fails or is cancelled, its changes to the drawing are undone, and the answer has `undone: true`. With `undone: false` a part may be done. That happens if undo is off, if the code undoes more than its own changes or uses the variable `USERI5`, if it leaves another drawing active, or if the CAD goes on working 10 seconds after the cancel.
- Functions and variables stay in the drawing session, as when they are typed in the CAD.

---

## manage_layouts

```
create|name|paper|orientation|scale|title|author|date|sheet_number|center|unit
                              → create|Plan_01|A3|landscape|1:50|GROUND FLOOR|J. M. Caamaño
list                          → list
activate|name                 → activate|Plan_01 (or activate|Model)
delete|name                   → delete|Plan_01
viewport|name|rect|scale|center|unit → viewport|Plan_01|80,200,100,70|1:20|5,3
titleblock|name|title|author|scale|sheet_number|date → titleblock|Plan_01|GROUND FLOOR
```

**`create`:** makes a layout with a frame, the drawing at that scale and, if there is a title or an author, a title block. The layout becomes the active one, so `save|plan.pdf` in `manage_files` plots it at its real scale.

- `paper`: `A4` | `A3` (default) | `A2` | `A1` | `A0`. `orientation`: `landscape` (default) | `portrait`.
- `scale`: `1:50` by default. If the drawing does not fit, the `warning` says at which scale it would.
- `center`: the point of the model in the middle. By default, the center of the drawing.
- `unit`: `mm` | `cm` | `m` | `in` | `ft`. By default, the one of the drawing. Use it if the drawing says millimetres but was drawn in metres, or if it has no units.

**`viewport`:** adds another view, such as a detail. `rect` is `x,y,width,height` by its center, in millimetres from the lower left corner of the sheet.

- The frame and the title block are on the layer `SHEET`. The viewports are on `VIEWPORTS`, that is not plotted, and their scale is locked. Both layers are created if needed.
- With a CAD, it needs its PDF plotter (`DWG To PDF` or `Print As PDF`), which has the paper sizes.
- Each operation is a single undo step. If it fails, there is no layout left halfway.

---

## DXF files without a CAD

`connect|dxf` works on DXF files, and optionally DWG, with no CAD application. The server can also start like that, with `--cad dxf`. The drawings stay open while another program is in use. All the tools and the web dashboard work as with one, and any CAD can open the files.

```
open|C:/drawings/plan.dxf
save|plan.dxf
save|plan.pdf|pdf|A1
```

- Drawings are in memory: what is not saved is lost when the server stops. New ones are in millimetres.
- DWG files need [CADCraft](https://github.com/storytold/cadcraft) 0.22.1. If it is missing or it is another version, the assistant proposes to install or update it, and `install_cadcraft` does it: it downloads the official file, checks it, and puts `cadcraft-cli.exe` in `%USERPROFILE%\.multicad-mcp`. Each version of multiCAD knows which one it needs.
    - The DWG that was opened is never replaced: `save` needs another name, and `save|copy.dwg` writes a DWG in the version of the original. New drawings use the 2018 one.
    - `warning` in the answer of `open` and `save` says what could not be read or written.
    - External references with a relative path are not found if the copy is in another folder.
- These need a CAD, and fail saying so: `undo`, `redo`, `screenshot`, `set_view_preset`, `set_visual_style`, `reload`, the area of regions, `run_lisp` and `prompt_user`.
- `zoom_extents`, `zoom_window` and `zoom_center` set the view that a CAD shows when it opens the file.
- `export_view` writes an SVG file. It always has model space, and the PDF has the active layout or model space. Images and the content of external references are not drawn.
- The area that `label` writes is a plain text: it does not change with the outline. Hatches do not follow their boundary either.
- `draw_entities` draws tables as a block of lines and texts.
- `offset` does not work on polylines with sides of different width, and `explode` only works on blocks and polylines.
- The area of splines is approximate, with an error below 0.001 %.

---

## Confirmation

`manage_files` asks the user before what `undo` cannot bring back: `save` with `overwrite` and `close|false`. It asks once for all the operations of a call.

- Without a yes, **no operation of that call** is done, not even the others.
- The client shows the question (MCP *elicitation*). If it cannot, the operations run without asking. `run_lisp` is different: it [always asks](#run_lisp).
- Each tool also tells the client what it can do: `prompt_user` changes nothing, `manage_entities`, `manage_layers`, `manage_blocks`, `manage_layouts`, `manage_files` and `run_lisp` can delete or replace, and the rest only add or change (`readOnlyHint`, `destructiveHint`).

## Common Parameters

### Coordinates
```
"0,0"        # 2D
"0,0,0"      # 3D
"100.5,-20"  # Floats and negatives
```

### Colors
`red`, `blue`, `green`, `yellow`, `cyan`, `magenta`, `white`, `black`, `gray`, `orange`

### CAD Types
`autocad`, `zwcad`, `gcad`, `bricscad`

### Entity Types (for select|type|...)
`LINE`, `CIRCLE`, `ARC`, `LWPOLYLINE`, `POLYLINE`, `TEXT`, `MTEXT`, `INSERT`, `DIMENSION`, `SPLINE`, `POINT`, `HATCH`

Several types can be given at once: `select|type|CIRCLE,ARC`. `polyline` finds both kinds of polyline, `text` finds TEXT and MTEXT, `leader` finds both kinds of leader, and `block` finds INSERT. Use the CAD name for only one of them, such as `AcDbText`.
