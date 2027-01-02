# User Guide

How to use multiCAD-mcp day to day, without programming. [Manual en español](07-MANUAL-USUARIO.md).

## What you can do

- **Ask your AI assistant to work in your CAD**: draw, edit, measure, tidy layers, fill in title blocks or export to Excel, in your own words.
- **See any drawing in the browser**: open DWG and DXF files without a CAD, with their external references and images, turn layers off and measure rooms.

It works with AutoCAD, ZWCAD, GstarCAD and BricsCAD, on Windows. You can also work on files without any of them.

## Before you start

1. Install the server and add it to your assistant, as in [Getting Started](01-SETUP.md).
2. Restart the assistant.
3. Open your drawing in the CAD, or have the DWG or DXF file at hand.

To check that it works, ask: *"Which CAD programs do I have, and what is open?"*

## Asking the assistant

Write what you want, with sizes and places. Some examples:

| To... | Say... |
|-------|--------|
| Choose the program | "Use BricsCAD" or "Do it without a CAD" |
| Open a file | "Open C:\drawings\house.dwg" |
| Know a drawing | "Sum up this drawing: units, size and layers" |
| Draw | "Draw a 5 x 4 m room at 0,0 on the layer WALLS" |
| Measure | "Give me the area of every room on the layer ROOMS, and the total" |
| Label | "Write the name and the area inside each room" |
| Dimension | "Dimension the outside of the building" |
| Change texts | "Replace 'Hall' with 'Lobby' in all the sheets" |
| Look for mistakes | "Look for duplicate lines and objects on layer 0" |
| Tidy up | "Delete the unused layers" |
| Make a sheet | "Make an A3 sheet at 1:50 with a title block, and save it as PDF" |
| Export | "Export all the objects to Excel" |

Tips:

- **Say the units.** A drawing made in metres can be marked as millimetres. Check the first measure.
- **Say which objects**: by layer, by type, by color or "the ones I have selected".
- **Ask it to ask you.** "Let me click where the door goes" waits for your click in the CAD.
- **Undo**: "Undo the last change". It needs a CAD.

The assistant works on the drawing that is active in the CAD. If you change to another one by hand, it changes too.

### When it asks for permission

It asks you before:

- Replacing another file, or closing a drawing without saving the changes. Some assistants cannot show this question, and then it goes on without asking.
- Running AutoLISP code. It always shows the code. Accept it only if you understand it or trust it, because it can also change files.

### Where the files are saved

In `Documents\multiCAD Exports`, unless you say another folder that is allowed in the [settings](https://github.com/AnCode666/multiCAD-mcp#configuration).

## The dashboard

Ask *"Open the dashboard"*, or go to `http://localhost:8888` while the assistant is open. It is in Spanish if your browser is, and in English if not.

![The dashboard with the plan of a house and the area of a room](images/dashboard.png)

### Choose what to see

In the menu on the left, under "Drawing":

- **"Open file…"** opens any DWG or DXF file of your computer. It is only read: neither the file nor the drawings of the CAD change.
- **"Open in the CAD"** is for the drawings that are open in a CAD. Choose the program, and then the drawing. It becomes the active one in the CAD, and the program is also the one that the assistant uses.

The first time you open a DWG file, the page may ask to download CADCraft (97 MB), the program that reads them.

### Look at the drawing

- **Zoom** with the wheel, and **move** by dragging. "Fit" shows everything.
- **Model and layouts**: the tabs at the bottom.
- **Layers**: the list on the right turns them on and off, only in the page. If the drawing has external references, images, PDF files or linked Excel tables, their structure is shown: each file inside the one that contains it. Turning a reference off turns off all it contains. What the page does not draw is marked as "not drawn".
- **Measure**: in the model, click inside a closed outline to see its area and perimeter.
- **Linked files**: the images and external references are drawn too. They are looked for in the path that the drawing has, full or relative, and then in the folder of the drawing. PDFs are not drawn. If anything is missing, a notice on the right says what. With many large references, the first time can take a minute or more, and the next ones a few seconds.
- **Share**: "Download HTML" saves a page that anyone can open without a CAD.

### The other sections

| Section | What it has |
|---------|-------------|
| "Summary" | How many objects, layers and blocks there are |
| "Entities" | The objects by type, with their layer, color and measures |
| "Layers" | The layers, their color and whether they are visible |
| "Blocks" | The blocks and how many times each one is used |
| "Console" | What the server is doing, and its errors |

"Export" writes an Excel file of the drawing that you see.

### When it updates

- After the assistant changes the drawing of the CAD, alone, in a few seconds.
- After you change it by hand, press "Refresh".
- After a file changes, open it again with "Open file…".

## Working without a CAD

Say *"Do it without a CAD"*. The assistant draws and edits DXF and DWG files directly.

- Ask it to save: what is not saved is lost when the assistant closes.
- A DWG file that you open is never replaced: it is saved with another name.
- There is no undo, no screenshot and no AutoLISP.

## Common problems

| What happens | What to do |
|--------------|------------|
| "No CAD is open" | Open the CAD, or ask for the work without one |
| The CAD does not answer | It may be waiting for you. Close its open windows, such as a trial notice, and press Esc |
| The page does not show a change | Press "Refresh" |
| "Part of the drawing is missing" | The file could not be read completely, and may be damaged. Try to open it in the CAD |
| A viewport is empty in the page | It does not look from above. Those are not shown |
| "Linked files are missing" | Put the files in the path that the drawing has, or next to the drawing, and open it again |
| A large drawing takes long to open | The first time, all its references are read. The next ones take seconds |
| The drawing looks tiny | Something is very far from the rest. Zoom with the wheel |
| An area is far too large or too small | The units of the drawing are wrong. Tell the assistant the real ones |
| AutoCAD asks to save a DXF that you did not change | Reading it for the page can mark it as changed. You can say no |

More in [Troubleshooting](04-TROUBLESHOOTING.md). If you report a problem, add the lines of "Console".
