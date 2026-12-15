# TectoniQ-Lite - User Manual

Version 0.4.3

## 1. What the plugin does

TectoniQ-Lite is a QGIS plugin for digitizing geological cross-sections. It links the image of a section to its trace on the map, calibrates the relation between pixels, distance along the section and elevation, and stores every interpreted line twice: in the section, and on the map with real X, Y and Z coordinates. Lines and dips can also be digitized directly on the map, with the elevation read from a DEM.

It uses only what QGIS already provides: no other software has to be installed. Its workspaces are shared with TectoniQ-3D, the full version of the plugin, and the same workspace can be opened with either.

## 2. Requirements

- QGIS 3 (tested on Windows with QGIS 3.40 and 3.44 LTR).
- A line vector layer with the section traces.
- An image of each section (PNG, JPG or TIF).
- A folder for the workspace.
- Optional: a DEM loaded in the QGIS project, to digitize on the map.

## 3. Workflow

1. Create or open a workspace (`1. Workspace`).
2. Define the horizons, units and faults in the database (`Define Database...`).
3. Add the sections from their traces on the map.
4. Load the image of each section and calibrate it (`2. Calibration`).
5. Digitize in the section window or on the map (`3. Digitize`).
6. Check, select and reorganise the lines (`4. Objects`).
7. Export to FaultStudio (`5. Utilities`), or use the layers directly in QGIS or TectoniQ-3D.

## 4. Interface

The panel has six tabs: `1. Workspace`, `2. Calibration`, `3. Digitize`, `4. Objects`, `5. Utilities` and `6. About`.

Sections are shown in a separate **section window**, opened with `Open Section Window`. It holds the image, the grid and the drawing tools.

## 5. Workspace

`Set / Open Workspace` chooses the project folder. For a new workspace the plugin asks for the coordinate reference system and creates the `shp`, `raster` and `symbol` subfolders.

The workspace mainly relies on these files:

- `workspace_config.json`: stores the sections, their calibration parameters and the fault line width. Keys written by TectoniQ-3D (GemPy, 3D view, visibility, time-depth, ...) are kept unchanged when TectoniQ-Lite saves.
- `geosection_data.gpkg`: stores the digitized lines in two representations, a 2D section view and a 3D map representation, and the **geological database** (the `gm_*` tables) shared with TectoniQ-3D.

A workspace can be opened alternately with TectoniQ-Lite (0.2 or later) and TectoniQ-3D: both read and write the same database. Do not open it with TectoniQ-Lite 0.1 any more: that version reads only `workspace_config.json` and would work on stale definitions.

**Older workspaces.** The first time a workspace without the database is opened, it is migrated once, as TectoniQ-3D does: `workspace_config.json` is copied to `workspace_config.pre_database_<date>.json`, the horizons and units are copied into the database, a fault is created for every fault name used by the lines (with *model in GemPy* off), every line is linked to its object (`ObjectUID`), and each fault gets a colour (the colour of its old kinematics button). The migration only adds; a report is shown and saved as `database_migration_report.txt`.

## 6. Geological database (Define Database)

Horizons, stratigraphic units and faults are defined only in the geological database of the workspace. The `Geological Database` box of the `Workspace` tab shows a summary; **Define Database...** opens the editing window. It edits a draft: nothing is saved until **Apply** or **OK**; **Cancel** drops the draft.

- **Horizons**: name, colour, line width; `+ Horizon`, `Rename`, `Remove`, `Up`, `Down`.
- **Stratigraphic units** (young to old): name, bottom horizon (chosen from the horizons; `None (Basement)` for the deepest unit without a mapped base), colour, age notes, average thickness, V0 and k of the time-depth conversion.
- **Faults**, organised in **fault systems**: a master fault and its secondary faults (two levels). `+ Master fault`, `+ Secondary` (under the selected master), `Rename`, `Remove`, `Make master`, `Up`, `Down`. Each fault has a **default kinematics** (written on every new line of the fault) and its own **colour** (a new master takes the next colour of a palette, a new secondary the colour of its master).

Rules shared with TectoniQ-3D:

- **Renaming** an object that has lines asks first; at Apply the names of its lines (and of its dips, in a TectoniQ-3D workspace) are rewritten. Renaming a horizon also renames it as bottom horizon of its units.
- **Removing** an object that still has lines, dips or well intervals is refused; delete them or move them to another object first (`Objects` tab, *Move to another database entry...*).
- Every fault is its own GemPy fault group (`<fault>_series`); the master fault offsets its secondary faults, never the reverse; a new master fault starts with *model in GemPy* off. The GemPy settings themselves (groups, offsets, kernel range, mesh cut, finite faults) are edited in TectoniQ-3D and kept unchanged by TectoniQ-Lite.

If the database cannot be written (workspace locked by another program, or unreadable), a red line says so and Apply is off.

**Fault line width**: in the `Utilities` tab (`Fault lines`).

## 7. Adding a section

1. Select the layer of the section traces in the QGIS layer panel.
2. Press `Select Trace on Canvas` and click the trace on the map.
3. Choose the `ID Field`. The section is named *layer name - field value*.
4. Press `Add Section to Workspace`.

The trace is copied into the workspace, so the section opens even if the original layer is no longer in the project.

`- Remove Selected Section` deletes the section **and every line digitized on it**, after a confirmation.

## 8. Loading the section image

In the `Calibration` tab choose the `Target Section` and press `Load Image`. If the section is already calibrated, the plugin warns that a new image deletes the calibration.

The image is **linked, not copied**. Put it in the `raster` folder of the workspace before loading it: the workspace can then be moved or shared as one folder.

A section needs a calibrated image before lines can be digitized on it.

## 9. Calibration

Calibration converts image pixels into distance along the section and elevation.

1. Press `Start (A)` and click the point of the image where the trace starts.
2. Press `End (B)` and click the point where it ends.
3. Press `Ref Z1` and click a point of known elevation; do the same with `Ref Z2` at another elevation.
4. Type the two elevations in `Z1` and `Z2`.
5. Press `Approve Calibration & Scale Image`.

The image is scaled, a metric grid is drawn and the digitizing tools are enabled. Press `Save Workspace` to keep the calibration.

**Flip Section and Flip View.** `Invert X Direction (Flip Section)` reverses the distance along the section: use it when the image runs opposite to the trace. The stored lines are not rewritten. `Flip View`, in the section window, only mirrors the display.

## 10. Digitizing in a section

1. In the `Digitize` tab set `Digitize / Edit` to `In Section` and choose the `Active Section`.
2. Choose `Draw New` and the type: `Fault (F)`, `Horizon (H)` or `Line (L)`.
3. Choose the horizon or fault in the `Database Object` box.
4. Press `Start Digitizing`. Left click adds a vertex; right click, or `Save Line`, finishes the line.
5. Type a description, if wanted, and confirm.

Secondary faults are indented under their master fault. *Kinematics (database)* shows the default kinematics of the fault: it is written on the new line and is changed only in Define Database. A **Line (L)** is a generic line, linked to no object. If the list you need is empty, define the objects first.

**Section window controls**

- Mouse wheel: zoom. Middle button: pan.
- `Snap`: attach the pointer to the vertices and segments of the digitized lines.
- `Show Grid`: show or hide the grid.
- `Measure`: click two points to read the distance and its horizontal and vertical components.
- `Undo`, `Cancel Line` and `Save Line` act on the line being drawn. Use the buttons: the keys written on some of them are not active.

While the pointer moves in the section, a red cross shows the same position on the QGIS map.

## 11. Editing lines

Choose `Select / Edit` in the `Digitize` tab.

- **Select a line**: left click. `Ctrl`+click adds a line to the selection or removes it.
- **Move a vertex**: drag its white square and release it where wanted.
- **Add a vertex**: double click on the line.
- **Delete a vertex**: right click on its square.
- **Delete the line**: `Delete Selected Line`.
- **Resample the line**: set `Step` (metres) and press `Resample Line`.
- **Join two lines**: select them and press `Join Selected Lines` in the section window. They must belong to the same database object.

Every change is saved at once, in the section and on the map.

## 12. Digitizing on the map and dips

`Digitize / Edit: On Map` in the `Digitize` tab switches from the section window to the QGIS map.

- **Elevation** (`On Map` box): choose a raster layer of the project as **DEM** (`Refresh DEM List` after adding one) and a **Default Z** (m). Each vertex or dip takes its Z from the DEM; where the DEM has no value (outside, no-data) or no DEM is chosen, it takes the Default Z.
- **Mode: Lines**: choose `Horizon (H)` or `Fault (F)` and the object in the database lists, then `Start Map Editing`. The QGIS add-feature tool is activated on `horizons_map` or `faults_map`; draw the line and finish it with a right click. The line gets the object (`ObjectUID`, name, kinematics of the fault), `DataSource = map`, no section, and every vertex the DEM height. `Stop Map Editing & Save` saves the edits. Generic lines are drawn in sections only.
- **Mode: Dip**: choose `Stratigraphic Unit` or `Fault` and the object, then `Pick Dip On Map` and click on the map. A window asks strike (right-hand rule), dip, name and description (and Z when no DEM is chosen). The dip is saved in the `dip` layer exactly as TectoniQ-3D saves it (azimuth = strike + 90, gradient, `ObjectUID`; a unit dip also gets the unit's bottom horizon). The pick tool stays active for further dips until `Stop Map Pick`.

Only QGIS functions are used (raster sampling of the QGIS layer, coordinate transformation between the map, the workspace and the DEM CRS).

Lines drawn with the QGIS editing tools directly on `horizons_map` and `faults_map`, outside this mode, also get the horizon or fault chosen in the `Digitize` tab, but not the elevation of the DEM.

## 13. Objects tab

The `4. Objects` tab (as in TectoniQ-3D) lists everything digitized in the workspace by database object, in four lists:

- **Horizons** and **Faults**: one row per object with its number of polylines; expand it to see each polyline and its section (`map` for a line drawn on the map). The tooltip of a fault names its fault system. The last row, *Not in the database* (italics), holds lines linked to no object.
- **Generic lines**: one row per generic line (type L), with its section and description.
- **Dips**: one row per unit and per fault that has dips (type, number of dips), then *Unlinked*; expand to see each dip (source, azimuth, dip, Z).

**One selection everywhere.** Selecting rows selects the lines in the section window (drawn in magenta), on the QGIS map (QGIS selection highlight) and in the tab; an object row selects all its polylines. It works the other way round too: a click on a line in the section window (*Select / Edit* mode; **Ctrl+click** adds or removes a line), or a selection on the map with the QGIS tools, selects the rows. Selected lines that lie in another section are named in the status line of the section window; the section is not switched. Dips take part in the same selection on the map and in the Dips list. *Zoom Map to Selection* zooms the QGIS map; *Clear Selection* clears every view.

**2D check box**: show or hide an object, or one polyline, in the section window. The flags are saved in `workspace_config.json` (`object_visibility`) with the keys of TectoniQ-3D; the 3D flags set in TectoniQ-3D are kept.

**Right click**: *Show / Hide in 2D*, *Zoom Map to Selection*, **Move to another database entry...** (the polylines, section and map copies together, get the `ObjectUID` and the name of the chosen horizon or fault; for horizon lines *Generic line* makes them type L, for fault lines *No object* unlinks them; dips move to a unit or a fault), and **Delete** (after a confirmation; the database entries are kept).

## 14. FaultStudio export

In the `Utilities` tab, `Export for FaultStudio` writes a point shapefile in WGS84 (`EPSG:4326`) in the format read by the FaultStudio plugin.

- The list shows **one entry per database object** (faults first, then horizons) with the number of its lines (from sections and from the map) and, for a fault, of its dips. Lines not linked to the database (generic lines) are listed one by one.
- **Each selected entry becomes one FaultStudio fault**: an integer `faultId` (1, 2, 3...) and `nickname` = the object name. All its lines (section and map lines, through their map copies) and, for a fault, all the dips linked to it are exported under that id.
- `pointId` runs 1..n inside each fault: the section lines (by section name), then the map lines, vertex by vertex, then the dips.
- `depth` is the elevation in metres, **positive up** (the map Z: section lines from the calibration, map lines and dips from the DEM or the default Z). FaultStudio uses the same convention (a point down-dip gets a lower value).
- Every point is a FaultStudio **poor point**: `dip`, `dipDir`, `extrudeUD`, `extrudeDD`, `extrudeSx`, `extrudeDx` = -999999. The strike, dip and dip direction of a dip are written in `notes` (with the dip's identifier and description).

*Planned:* dips may later be exported as FaultStudio **rich points** (`dip`, `dipDir`, up-dip and down-dip extrusions); the export is prepared for it.

## 15. What is stored

- The **database** is saved when you press Apply or OK in Define Database.
- **Lines drawn in a section** and **dips** are saved as soon as you confirm or change them. **Lines drawn on the map** are saved by `Stop Map Editing & Save`.
- **Section settings** (image, calibration, visibility) are saved by `Save Workspace`.

Lines are stored in `geosection_data.gpkg`:

- `horizons_section` and `faults_section`: the lines in section coordinates (distance along the trace, elevation);
- `horizons_map` and `faults_map`: the same lines, and those drawn on the map, with X, Y and Z;
- `dip`: the dips. `sections`: the section traces.

Main fields of a line:

- `Type`: `H` horizon, `F` fault, `L` generic line. Generic lines are stored in the horizon layers.
- `ObjectUID`: identifier of the horizon or fault in the database.
- `Name`, `Horizon`: name of the object. `Kinematics`: kinematics of the fault.
- `Section`: name of the section (empty for a line drawn on the map). `Desc`: description.
- `FeatureUID`: identifier shared by the section and map copies of the line.

On sections whose vertical axis is positive downwards (time or depth, prepared in TectoniQ-3D), the map copy stores Z = datum - value, as in TectoniQ-3D.

## 16. Tips and limits

- Place the calibration points far apart, both horizontally and vertically.
- Turn `Snap` off for small adjustments close to other lines.
- If a layer of the workspace has unsaved edits in QGIS, save or discard them before opening the workspace again.
- SEG-Y files cannot be loaded. A SEG-Y section prepared in TectoniQ-3D is shown through its preview image.
- Stratigraphic units are defined in the database but are not drawn as polygons.
- Dips are digitized on the map only, and are not drawn in the section window.
- 3D views, surfaces, wells and GemPy models need TectoniQ-3D.
