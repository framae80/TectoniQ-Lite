# GeoDigitizer Lite - User Manual

## 1. Plugin purpose

GeoDigitizer Lite is a QGIS plugin designed to digitize geological or geophysical raster sections directly into 3D map space. The plugin links a section image to a linear trace on the map, calibrates the relationship between pixels, distance along section, and elevation, and stores digitized objects both in the 2D section view and in the real 3D map.

## 2. Minimum operating requirements

- QGIS 3.x.
- An active linear vector layer in QGIS, used to select the section trace.
- A raster image of the section, for example PNG, JPG, or TIF.
- A workspace folder where the plugin can create configuration files and a working GeoPackage.

## 3. General workflow logic

The plugin workflow is organized in five main steps.

- Create or open the workspace.
- Define the section trace from a linear geometry already available on the map.
- Load the section image and perform geometric calibration.
- Digitize or edit interpreted objects.
- Export and reuse the data in QGIS or external software.

## 4. Plugin interface

The main panel is organized into five tabs.

- `1. Workspace`
- `2. Calibration`
- `3. Digitize`
- `4. Utilities`
- `5. About`

The plugin also uses a dedicated floating window, called the Section Window, which displays the section image and hosts the interactive tools for drawing, measuring, snapping, grid display, and visual inspection.

## 5. Workspace

The `Set / Open Workspace` button defines the project working folder. On first use, the plugin creates the `shp`, `raster`, and `symbol` subfolders, and uses the workspace to manage configuration files and the geometry GeoPackage.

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
- **Removing** an object that still has lines, dips or well intervals is refused; delete them or move them to another object first (in TectoniQ-3D: Objects tab, *Move to another database entry*).
- Every fault is its own GemPy fault group (`<fault>_series`); the master fault offsets its secondary faults, never the reverse; a new master fault starts with *model in GemPy* off. The GemPy settings themselves (groups, offsets, kernel range, mesh cut, finite faults) are edited in TectoniQ-3D and kept unchanged by TectoniQ-Lite.

If the database cannot be written (workspace locked by another program, or unreadable), a red line says so and Apply is off.

**Fault line width**: in the `Utilities` tab (`Fault lines`). Fault colours no longer depend on kinematics: the four kinematics colour buttons are gone.

## 7. Section definition

To add a section to the workspace:

1. activate `Select Trace on Canvas`;
2. make sure a linear vector layer is active in QGIS;
3. click the correct trace on the map;
4. choose the ID field to use as identifier;
5. press `Add Section to Workspace`.

The plugin stores the trace geometry in WKT format inside the workspace configuration. This allows the section to be reopened even if the original layer is no longer active, although keeping the original trace in the project is still recommended.

## 8. Loading the section image

In the `Calibration` tab, select the target section and use `Load Image` to associate the raster with that section. If the section has already been calibrated, the plugin warns that loading a new image will reset the previous calibration.

Once the image is available, the plugin shows it in the Section Window and prepares the graphic scene for the next steps.

## 9. Calibration

Calibration defines the transformation between image coordinates and geological coordinates.

The available buttons are:

- `Start (A)`: start point of the trace along the image X axis.
- `End (B)`: end point of the trace along the image X axis.
- `Ref Z1`: first elevation reference.
- `Ref Z2`: second elevation reference.

The operator should:

1. choose the two horizontal points in the image that represent the beginning and end of the section;
2. choose two vertical references corresponding to known elevations;
3. enter the numerical values of `Z1` and `Z2`;
4. press `Approve Calibration & Scale Image`.

Once the section is calibrated, the plugin:

- computes the pixel-to-distance ratio along the trace;
- computes the pixel-to-elevation ratio;
- applies the correct vertical scaling to the view;
- draws a metric grid on the section;
- enables the digitizing tools;
- saves the transformation parameters into the workspace.

## 10. Data flip and view flip

The plugin distinguishes between two concepts.

- `Inverti Direzione X (Flip Section)`: mathematically reverses the distance direction along the section. The geometries in the GeoPackage are not rewritten; only the transformation logic is updated.
- `Flip View`: mirrors only the visual display in the Section Window. It is meant for visual inspection and does not alter the data.

This distinction is important because it avoids destructive modifications of the dataset.

## 11. Digitizing

In the `Digitize` tab, select the active section and choose the operating mode.

- `Draw New`: creates new geometries.
- `Select / Edit`: selects and edits existing geometries.

For drawing new lines, the available feature types are:

- `Fault (F)`
- `Horizon (H)`
- `Line (L)`

The object of the line is chosen from the database lists of the `Database Object` box: the **Horizon** list for a horizon, the **Fault** list for a fault (secondary faults are indented under their master). *Kinematics (database)* shows the default kinematics of the chosen fault; it is written on the new line and is changed only in Define Database. A **Line (L)** is a generic line: it is linked to no object and is not used by TectoniQ-3D for GemPy. If the list you need is empty, digitizing a line of that kind stops with a message: define the objects first.

Lines drawn directly on the QGIS map layers `horizons_map` and `faults_map` with the QGIS editing tools also get the horizon or fault chosen in the Digitize tab.

Using `Start Digitizing`, the plugin enters acquisition mode.

## 12. Interactions in the Section Window

The main interactions are the following.

- Mouse wheel: zoom.
- Middle mouse button: pan the view.
- Left click in draw mode: add a vertex.
- Right click in draw mode: close and save the current geometry.
- Snapping enabled: snap to existing vertices or segments.
- Grid: can be shown or hidden.
- Ruler: measures total distance, horizontal component, and vertical component directly in geological units.

While the mouse moves, the plugin also updates a marker in the QGIS map canvas, so the real-world position of the point under the cursor is visible once projected onto the 3D trace.

## 13. Geometry attributes

When a line is saved, the plugin opens a dialog to enter the `Description`. It shows the database object of the line (and, for a fault, its kinematics); there is no free name any more.

It also automatically stores:

- `Section`
- `Type` (`H`, `F` or `L`)
- `ObjectUID`: the identifier of the horizon or fault in the database (empty for a generic line)
- `Name` and `Horizon`: the name of the object
- `Kinematics`: the default kinematics of the fault

Two lines can be joined only if they belong to the same database object.

For a positive-down section (time or depth), the map copy of a line stores Z = datum - value, as TectoniQ-3D does (datum = `segy_datum` of the section, 0 when not set).

Each geometry is stored in parallel:

- in `Digitized_Section_2D`, with distance-elevation coordinates;
- in `Digitized_Map_3D`, with real X, Y, Z coordinates.

## 14. Editing existing geometries

In `Select / Edit` mode, several operations are available.

- Left click on a line: select it.
- `Ctrl + click` on a second line: multi-selection for join operations.
- Dragging the edit handles: move a vertex.
- Double click on a segment: insert a new vertex.
- Right click on an edit handle: delete the vertex.
- `Delete Selected Line`: delete the selected line.
- `Resample Line`: resample the line at a regular step.
- `Join Selected Lines`: merge two lines into a single geometry.

Each modification is projected and updated both in the 2D representation and in the corresponding 3D geometry.

## 15. Resampling

The `Resample Line` command inserts vertices at a regular interval expressed in meters along the 2D section geometry. After resampling, the plugin reconstructs the corresponding 3D geometry using the active section transformation.

## 16. FaultStudio export

In the `Utilities` tab, `Export for FaultStudio` writes a point shapefile in WGS84 (`EPSG:4326`) in the format read by the FaultStudio plugin.

- The list shows **one entry per database object** (faults first, then horizons) with the number of its lines (from sections and from the map) and, for a fault, of its dips. Lines not linked to the database (generic lines) are listed one by one.
- **Each selected entry becomes one FaultStudio fault**: an integer `faultId` (1, 2, 3...) and `nickname` = the object name. All its lines (section and map lines, through their map copies) and, for a fault, all the dips linked to it are exported under that id.
- `pointId` runs 1..n inside each fault: the section lines (by section name), then the map lines, vertex by vertex, then the dips.
- `depth` is the elevation in metres, **positive up** (the map Z: section lines from the calibration, map lines and dips from the DEM or the default Z). FaultStudio uses the same convention (a point down-dip gets a lower value).
- Every point is a FaultStudio **poor point**: `dip`, `dipDir`, `extrudeUD`, `extrudeDD`, `extrudeSx`, `extrudeDx` = -999999. The strike, dip and dip direction of a dip are written in `notes` (with the dip's identifier and description).

*Planned:* dips may later be exported as FaultStudio **rich points** (`dip`, `dipDir`, up-dip and down-dip extrusions); the export is prepared for it.

## 16b. Digitizing on the map (DEM elevation) and dips

`Digitize / Edit: On Map` in the `Digitize` tab switches from the section window to the QGIS map.

- **Map Elevation**: choose a raster layer of the project as **DEM** (`Refresh DEM List` after adding one) and a **Default Z** (m). Each vertex or dip takes its Z from the DEM; where the DEM has no value (outside, no-data) or no DEM is chosen, it takes the Default Z.
- **Mode: Lines**: choose `Horizon (H)` or `Fault (F)` and the object in the database lists, then `Start Map Editing`. The QGIS add-feature tool is activated on `horizons_map` or `faults_map`; draw the line and finish it with a right click. The line gets the object (`ObjectUID`, name, kinematics of the fault), `DataSource = map`, no section, and every vertex the DEM height. `Stop Map Editing & Save` saves the edits. Generic lines are drawn in sections only.
- **Mode: Dip**: choose `Stratigraphic Unit` or `Fault` and the object, then `Pick Dip On Map` and click on the map. A window asks strike (right-hand rule), dip, name and description (and Z when no DEM is chosen). The dip is saved in the `dip` layer exactly as TectoniQ-3D saves it (azimuth = strike + 90, gradient, `ObjectUID`; a unit dip also gets the unit's bottom horizon). The pick tool stays active for further dips until `Stop Map Pick`.

Only QGIS functions are used (raster sampling of the QGIS layer, coordinate transformation between the map, the workspace and the DEM CRS).

## 16c. Objects tab

The `4. Objects` tab (as in TectoniQ-3D) lists everything digitized in the workspace by database object, in four lists:

- **Horizons** and **Faults**: one row per object with its number of polylines; expand it to see each polyline and its section (`map` for a line drawn on the map). The tooltip of a fault names its fault system. The last row, *Not in the database* (italics), holds lines linked to no object.
- **Generic lines**: one row per generic line (type L), with its section and description.
- **Dips**: one row per unit and per fault that has dips (type, number of dips), then *Unlinked*; expand to see each dip (source, azimuth, dip, Z).

**One selection everywhere.** Selecting rows selects the lines in the section window (drawn in magenta), on the QGIS map (QGIS selection highlight) and in the tab; an object row selects all its polylines. It works the other way round too: a click on a line in the section window (*Select / Edit* mode; **Ctrl+click** adds or removes a line), or a selection on the map with the QGIS tools, selects the rows. Selected lines that lie in another section are named in the status line of the section window; the section is not switched. Dips take part in the same selection on the map and in the Dips list. *Zoom Map to Selection* zooms the QGIS map; *Clear Selection* clears every view.

**2D check box**: show or hide an object, or one polyline, in the section window. The flags are saved in `workspace_config.json` (`object_visibility`) with the keys of TectoniQ-3D; the 3D flags set in TectoniQ-3D are kept.

**Right click**: *Show / Hide in 2D*, *Zoom Map to Selection*, **Move to another database entry...** (the polylines, section and map copies together, get the `ObjectUID` and the name of the chosen horizon or fault; for horizon lines *Generic line* makes them type L, for fault lines *No object* unlinks them; dips move to a unit or a fault), and **Delete** (after a confirmation; the database entries are kept).

## 17. What is saved and when

Workspace settings are saved to JSON using `Save Workspace`. The geological database is saved by Apply/OK in the Define Database window, in one transaction.

Geometries are saved to the GeoPackage through standard editing and commit operations. In practice, when a geometry is added or modified, the plugin updates the GeoPackage immediately.

## 18. Usage recommendations

- Define section traces first, then associate the images.
- Always calibrate with points that are well separated, both horizontally and vertically.
- Keep snapping enabled during complex interpretive digitizing.
- Use `Flip Section` only if the section orientation is reversed relative to the trace.
- Use `Flip View` only for reading convenience.
- Save the workspace after every update of the section list.

## 19. Current operational limitations

- Trace selection requires the active QGIS layer to be a linear vector layer.
- The plugin fully supports line digitizing; the stratigraphic unit table is currently useful as a configuration base, but does not yet represent a complete polygon workflow in the present code state.
- Some buttons display shortcut hints in their labels, but the reliable workflow is the one based on the graphical controls and mouse interactions described above.

## 20. Summary

GeoDigitizer Lite is designed to turn a raster section into a georeferenced interpretation environment tied to a real map trace, while keeping together a 2D section view and a consistent 3D representation in geographic space. Its main strength is the combination of straightforward calibration, assisted digitizing, geometry editing, and immediate projection into map space.
