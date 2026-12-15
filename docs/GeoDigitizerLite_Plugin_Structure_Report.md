# GeoDigitizer Lite - Technical Report on Plugin Structure

## 1. Purpose of this document

This report describes the structure of the GeoDigitizer Lite plugin, its main functionalities, and the internal logic used to transform data. The text is intended as a starting point for a technical report, a methodological note, or a future publication focused on geological section digitizing workflows in QGIS.

## 2. Plugin overview

GeoDigitizer Lite is a QGIS plugin aimed at assisted digitizing of geological or geophysical raster sections. The system links a section image to a real linear trace on the territory, computes the correspondence between pixels, distance along section, and elevation, and produces vector objects that are coherent both in 2D section space and in 3D map space.

From an architectural perspective, the plugin follows a simple and pragmatic logic:

- a QGIS entry point that registers the plugin and opens the main panel;
- a main dock widget that concentrates interface, orchestration, and persistence;
- a dedicated geometric transformation module;
- a dedicated map tool for selecting the section trace;
- lightweight persistence based on JSON for configuration and GeoPackage for geometries.

## 3. Code structure

The main plugin files are the following.

- `__init__.py`: exposes `classFactory` for loading by QGIS.
- `geo_section_digitizer.py`: main plugin class, initializes menu, toolbar, and dock widget.
- `dock_widget.py`: central module containing user interface, calibration logic, digitizing, editing, rendering, and persistence.
- `core_logic.py`: contains `SectionTransformer`, the mathematical engine for section-to-map transformation.
- `map_tools.py`: contains `SelectTraceMapTool`, the tool used to select the section trace in the QGIS map canvas.
- `GeoSectionDigitizer_dockwidget.py`: a lightweight or prototypal dock widget version, not used as the current entry point but still useful as a historical reference or minimal scaffold.
- `metadata.txt`: describes plugin name, version, author, and QGIS metadata.

## 4. Entry point and plugin lifecycle

Loading starts from `classFactory`, which returns an instance of `GeoSectionDigitizer`. This class is responsible for:

- storing the `iface` reference;
- creating the menu and toolbar action;
- opening the main dock widget the first time the plugin is launched;
- reusing the dock widget on subsequent activations;
- managing docking behavior and the initial floating layout.

The main class therefore has a deliberately lightweight role. All actual application logic is delegated to the dock widget.

## 5. Functional architecture of the dock widget

`GeoSectionDigitizerDock` is the core of the plugin. This class extends `QDockWidget` and simultaneously manages:

- interface state;
- transformation objects and map tools;
- workspace definition;
- stratigraphic scheme and symbology;
- section management;
- image loading;
- calibration;
- digitizing of new geometries;
- selection and editing of existing geometries;
- rendering of the section view;
- export to FaultStudio.

The dock widget organizes the interface into five tabs:

- Workspace
- Calibration
- Digitize
- Utilities
- About

Alongside the dock, a `SectionCanvasWindow` is created, that is, a floating window reusing the same `QGraphicsView` to display the section, grid, geometries, and interactive tools.

## 6. Data model and persistence

The plugin uses two distinct persistence channels.

### 6.1 Workspace configuration

Configuration is saved in `workspace_config.json`. It stores:

- horizon scheme;
- configured stratigraphic units;
- fault symbology;
- section list;
- associated image paths;
- section trace WKT;
- calibration parameters;
- logical flip state.

This choice keeps the workspace readable and easy to version.

### 6.2 Geometries

Geometries are saved in the GeoPackage `geosection_data.gpkg`, with two main layers:

- `Digitized_Map_3D`: real 3D lines in map coordinates X, Y, Z.
- `Digitized_Section_2D`: 2D lines in section space, with distance and elevation coordinates.

Both layers share the same attribute schema:

- `Section`
- `Type`
- `Kinematics`
- `Horizon`
- `Name`
- `Desc`

The plugin checks whether the layers are already loaded in the QGIS project and, if needed, creates and loads them. The 3D layer remains visible in the project, while the 2D layer is loaded hidden so it can serve as internal workflow support.

## 7. Mathematical engine: SectionTransformer

The `SectionTransformer` class in `core_logic.py` is the component that makes the transition from image space to geological and cartographic space possible.

### 7.1 Calibration parameters

The transformation stores:

- calibration state;
- horizontal scale `scale_x`;
- vertical scale `scale_y`;
- starting pixel along X;
- vertical reference pixel;
- associated reference elevation;
- trace geometry;
- total trace length;
- logical flip state.

### 7.2 Calibration

Calibration is defined by four image points and two numerical elevation values:

- `px_start`
- `px_end`
- `py_ref1`
- `py_ref2`
- `z_val_1`
- `z_val_2`

The main relationships are:

- `scale_x = trace_length / abs(px_end - px_start)`
- `scale_y = (z_val_2 - z_val_1) / (py_ref2 - py_ref1)`

This allows the plugin to connect horizontal image development to real trace length and the vertical dimension to elevation or depth values.

### 7.3 Image to geological coordinate conversion

With `pixel_to_geology`, an image point `(px, py)` is converted into:

- distance along section `distance_m`;
- geological elevation `z_geol`.

If logical flip is enabled, the distance is reversed relative to the total trace length. The archived data is not modified; only the mathematical interpretation changes.

### 7.4 Geological to image coordinate conversion

With `geology_to_pixel`, the plugin reconstructs the image position of a distance-elevation pair. This function is crucial to:

- redraw previously saved geometries;
- display edit markers;
- compute snapping and coherent visual feedback.

### 7.5 Section to 3D map projection

The `section_to_map` function receives a distance along the trace and an elevation value, then:

- interpolates the point along the linear trace geometry;
- also handles negative distances or distances beyond the total length through extrapolation on the first or last segment;
- returns a 3D `QgsPoint` with X, Y, Z coordinates.

This is the key step that transforms interpretations on section into 3D spatial objects.

## 8. Trace selection on the map

`SelectTraceMapTool` in `map_tools.py` extends `QgsMapToolIdentifyFeature` and is used to identify a linear geometry directly from the QGIS canvas.

The tool:

- requires the active layer to be a linear vector layer;
- performs identify at the clicked position;
- highlights the geometry with a red rubber band;
- emits the signal `traceSelected(feature, layer)`.

The dock widget then uses this signal to register the selected trace and build the section object inside the workspace.

## 9. Section canvas management

The section view is based on `CustomSectionView`, a subclass of `QGraphicsView`, and on `SectionCanvasWindow`, a supporting floating window.

### 9.1 Responsibilities of CustomSectionView

The view manages:

- grid label updates during scroll and resize;
- middle-button pan;
- mouse-wheel zoom;
- interactive measuring;
- preview of the line being drawn;
- 2D edit markers;
- continuous projection of the cursor position into the QGIS map.

The `mouseMoveEvent` method is especially important because it combines:

- snapping;
- ruler behavior;
- the rubber band of the line under construction;
- the real map position marker.

### 9.2 Responsibilities of SectionCanvasWindow

The floating window adds a dedicated control bar with:

- grid toggle;
- snap toggle;
- measuring tool;
- purely visual view flip;
- buttons for undo, cancel, and save of the line under construction;
- a join button, shown only when two lines are selected.

This separation makes the workflow easier to read for the user, leaving the dock for configuration and the canvas for direct interaction.

## 10. Calibration workflow

The application-side calibration workflow is orchestrated in the dock widget.

1. the user selects the active section;
2. loads the raster image;
3. chooses the image references for trace start, trace end, and two vertical references;
4. assigns values to `Z1` and `Z2`;
5. triggers `finalize_calibration`.

When calibration succeeds, the plugin:

- saves parameters into the section dictionary;
- updates the transformation;
- applies vertical scaling to the view;
- redraws the grid and existing geometries;
- enables digitizing tools;
- enables logical flip.

## 11. Logical data flip and visual flip

An architecturally interesting aspect is the distinction between two kinds of flipping.

### 11.1 Logical flip

`flip_active_section` changes the `is_flipped` flag of the transformer, saves the state to JSON, and redraws grid and geometries. The GeoPackage data is not altered.

### 11.2 Visual flip

`toggle_view_flip` and `apply_view_transform` act only on the `QGraphicsView` camera by applying a negative X scale. This feature is meant for visual inspection and does not modify any persistent coordinates.

The presence of both mechanisms demonstrates a sound separation between representation and data.

## 12. Digitizing workflow

The digitizing workflow relies on double temporary storage.

- `temp_points_2d`: points in section space.
- `temp_points_3d`: points projected into map space.
- `temp_scene_points`: points in scene graphic space.

During drawing:

1. the user activates `Start Digitizing`;
2. each left click adds a vertex;
3. the plugin immediately computes the corresponding 3D point;
4. the canvas displays temporary markers and rubber band;
5. on save, attributes are requested through `FeatureAttributesDialog`;
6. the plugin writes the geometry into both layers.

This pipeline guarantees synchronous consistency between section view and 3D map.

## 13. Snapping and spatial feedback

The `get_snapped_geology` method implements a two-level snapping engine:

- priority to existing vertices;
- fallback to orthogonal snapping on segments.

The system operates directly in scene space but converts every position back to geological coordinates through the transformer. This enables:

- cleaner extensions;
- more precise closures;
- more stable editing;
- feedback that remains coherent with the existing dataset.

## 14. Geometry editing

The `Select / Edit` mode introduces a second workflow, based on selection and update of existing geometries.

The implemented operations are:

- single-line selection;
- multi-selection up to two lines for joining;
- moving vertices by dragging edit markers;
- inserting new vertices with double click;
- deleting vertices with right click on a marker;
- deleting lines;
- resampling at constant step;
- merging two lines into a single geometry.

In all these cases, the plugin updates both the 2D and 3D layer, then redraws the scene and reports the save operation.

## 15. Rendering, grid, and symbology

Rendering of existing geometries is handled by `render_existing_features`.

This function:

- reads the lines of the active section from the 2D layer;
- converts each vertex to image coordinates;
- rebuilds the graphic path in the scene;
- applies colors and widths according to feature type and attributes;
- prepares the snapping datasets;
- also updates the style of the 3D layer in QGIS.

The grid is built in `draw_grid` using a "nice" step computed from the visible interval, and shows:

- labels for distance along section;
- labels for elevation;
- guide lines overlaid on the raster.

## 16. Export to FaultStudio

The export module acts as a bridge toward an external workflow. The process is:

1. collect available lines from the 3D layer;
2. select the subset to export;
3. transform coordinates from the layer CRS to `EPSG:4326`;
4. explode lines into point vertices;
5. populate a memory layer with fields compatible with FaultStudio;
6. write the final shapefile.

This choice makes the plugin useful not only as an interpretation tool, but also as an intermediate component in a broader structural modeling and analysis pipeline.

## 17. Design considerations

Several clear design choices emerge from the code.

- The dock widget concentrates a large amount of logic, which simplifies rapid development but makes the module very large.
- The mathematical transformer is well isolated and forms a good basis for future unit testing.
- The distinction between JSON configuration and GeoPackage geometries is effective and transparent.
- The coexistence of a 2D section view and a real 3D layer is the strongest methodological aspect of the plugin.
- The file `GeoSectionDigitizer_dockwidget.py` shows that a lighter interface variant exists or existed, which may be useful for development, prototyping, or future refactoring.

## 18. Possible future developments

From both scientific and software perspectives, the most natural development lines are:

- full extension toward drawing and populating stratigraphic polygons;
- further separation between UI logic and domain logic;
- automated tests for geometric transformation;
- explicit keyboard shortcut management;
- additional import and export tools for 3D workflows;
- calibration quality or uncertainty metrics.

## 19. Conclusion

GeoDigitizer Lite implements a clear operational workflow: trace selection, image loading and calibration, assisted digitizing, 3D projection, and persistence in a standard GIS format. The plugin logic is coherent with a precise objective: turning interpretations on section into spatial data that can be reused inside and outside QGIS.

As a basis for publication, the plugin lends itself well to being described as a lightweight but effective system for interpretive georeferencing of geological sections, with strong integration into the QGIS canvas and transparent handling of the transition between section geometry and real-world geometry.
