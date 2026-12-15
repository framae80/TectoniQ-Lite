# TectoniQ-Lite Refactor Plan

## Scope

This plan covers only the refactor of the current `GeoDigitizerLite` plugin, which will be renamed to `TectoniQ-Lite`.

The target is to make `TectoniQ-Lite` structurally analogous to `TectoniQ-3D` while keeping a reduced functional scope:

- geological sections only
- QGIS native / default libraries only
- no external tools
- full workspace/database compatibility with `TectoniQ-3D`

This plan does not include refactoring work inside `TectoniQ-3D`, except where its current modules become the reference model for `TectoniQ-Lite`.

## Target Outcomes

At the end of the refactor, `TectoniQ-Lite` must:

1. be packaged, named, and presented as `TectoniQ-Lite`
2. expose a file structure analogous to `TectoniQ-3D`
3. use the same workspace model as `TectoniQ-3D`
4. read workspaces created by `TectoniQ-3D`
5. write workspaces that `TectoniQ-3D` can read without conversion
6. preserve only section-related workflows
7. depend only on QGIS/PyQt-native functionality

## Guiding Rules

1. `dock_widget.py` in Lite must become lightweight, as in `TectoniQ-3D`.
2. Persistence logic must live in `workspace/`.
3. Section lifecycle logic must live in `sections/`.
4. Canvas rendering must live in `rendering/`.
5. Digitizing/editing workflows must live in `digitizing/`.
6. Widget construction must live in `ui/`.
7. Any dependency on PyVista, `segyio`, or non-default tooling must be removed from Lite.
8. The Lite codebase should be reduced by subtraction from the refactored architecture, not preserved as a monolith.

## Current State Summary

Current `GeoDigitizerLite` characteristics:

- flat plugin structure
- monolithic `dock_widget.py`
- legacy workspace/database naming
- UI not aligned with `TectoniQ-3D`
- partial overlap with old pre-refactor behavior

Current `TectoniQ-3D` reference architecture:

- `dock/`
- `workspace/`
- `sections/`
- `digitizing/`
- `rendering/`
- `ui/`
- lightweight bootstrap and dock shell composition

## Functional Boundary for Lite

### Keep

- workspace selection/creation
- workspace CRS handling
- manual and map-based section definition
- section registration and activation
- raster image loading
- calibration / mapping
- vertical domain handling
- section canvas tools
- digitizing horizons, faults, and generic lines
- editing, resampling, deletion, joining where already supported by native QGIS logic
- map/section geometry synchronization
- workspace save/load

### Remove or Exclude

- PyVista 3D viewer
- 3D scene orchestration
- DEM and 3D layer selection
- meshes
- wells
- dip tools
- external export utilities that are not section-core
- SEG-Y workflows requiring `segyio`

## Target Lite File Structure

The Lite plugin should converge to this structure:

```text
TectoniQ-Lite/
|- __init__.py
|- metadata.txt
|- geo_section_digitizer.py
|- dock_widget.py
|- core_logic.py
|- map_tools.py
|- icon.png
|- TectoniQ_Lite.png
|- dock/
|  |- __init__.py
|  |- logic.py
|  |- shell.py
|  `- ui.py
|- workspace/
|  |- __init__.py
|  |- data.py
|  |- storage.py
|  `- crs.py
|- sections/
|  |- __init__.py
|  |- data.py
|  |- service.py
|  `- active.py
|- digitizing/
|  |- __init__.py
|  `- controller.py
|- rendering/
|  |- __init__.py
|  |- data.py
|  |- display.py
|  `- state.py
|- ui/
|  |- __init__.py
|  |- dialogs.py
|  |- widgets.py
|  |- section_canvas.py
|  `- tabs/
|     |- __init__.py
|     |- workspace.py
|     |- calibration.py
|     |- digitize.py
|     `- auxiliary.py
`- docs/
   `- TECTONIQ_LITE_REFACTOR_PLAN.md
```

## File-by-File Refactor Map

### Bootstrap and packaging

#### `metadata.txt`

Actions:

- rename plugin to `TectoniQ-Lite`
- update description and about text
- update icon reference if new branding asset is introduced

Acceptance:

- QGIS plugin manager shows `TectoniQ-Lite`

#### `__init__.py`

Actions:

- keep `classFactory(iface)` minimal
- preserve compatibility with QGIS plugin loading

Acceptance:

- plugin loads with no import side effects beyond bootstrap

#### `geo_section_digitizer.py`

Actions:

- align action creation and dock show/hide behavior with `TectoniQ-3D`
- rename UI labels from `GeoDigitizer Lite` to `TectoniQ-Lite`
- keep only lifecycle logic

Acceptance:

- action, menu, toolbar, floating-dock behavior consistent with main plugin

### Dock composition

#### `dock_widget.py`

Actions:

- strip business logic out of the file
- retain only:
  - shared state initialization
  - dock shell setup
  - mixin composition
  - canvas window creation
- mirror the role of `TectoniQ-3D/dock_widget.py`

Acceptance:

- file becomes a thin composition root, not a monolith

#### `dock/ui.py`

Actions:

- aggregate Lite tab mixins exactly as the main plugin does
- include only Lite-supported tabs

Acceptance:

- top-level tab assembly is declarative and small

#### `dock/logic.py`

Actions:

- aggregate only Lite domain mixins:
  - `WorkspaceDataMixin`
  - `SectionsDataMixin`
  - `RenderingDataMixin`
  - `DigitizingMixin`

Acceptance:

- no 3D or mesh modules imported here

#### `dock/shell.py`

Actions:

- move shell-only behavior from legacy Lite dock into this module:
  - close handling
  - floating section window show/hide
  - measure tool toggle
  - flip view
  - color picker helpers
  - canvas presentation helpers

Acceptance:

- shell concerns isolated from domain logic

### Workspace and database

#### `workspace/storage.py`

Actions:

- adopt the `TectoniQ-3D` workspace convention as the Lite standard
- create/load the shared `geosection_data.gpkg`
- create/use shared workspace layers for Lite-supported data:
  - `sections`
  - `horizons_map`
  - `horizons_section`
  - `faults_map`
  - `faults_section`
- preserve the same field names used by `TectoniQ-3D`
- save/load `workspace_config.json` in the same schema
- remove Lite legacy layer creation logic

Important decision:

- `TectoniQ-Lite` should not create legacy layers such as `Digitized_Map_3D` or `Digitized_Section_2D`

Acceptance:

- a workspace created in Lite opens directly in `TectoniQ-3D`

#### `workspace/crs.py`

Actions:

- port trace CRS normalization and section trace persistence
- support workspace CRS selection and reprojection helpers needed by Lite
- include migration helpers for old Lite traces stored only in config or legacy layers

Acceptance:

- section traces are stored in the shared `sections` layer with consistent CRS metadata

#### `workspace/data.py`

Actions:

- aggregate `storage.py` and `crs.py`

Acceptance:

- same composition pattern as main plugin

### Sections lifecycle

#### `sections/service.py`

Actions:

- port section registration and section list synchronization
- keep:
  - manual section creation
  - map-trace section import
  - image-backed section setup
- remove:
  - SEG-Y import
  - SEG-Y preview regeneration
  - any `segyio_utils` dependency

Acceptance:

- sections can be created, registered, listed, deleted, and saved using the shared model

#### `sections/active.py`

Actions:

- port active-section switching logic
- port calibration application and stored calibration restore
- port vertical-domain handling
- keep raster image preview support
- remove any SEG-Y-specific behaviors

Acceptance:

- switching sections restores image, calibration, and canvas state correctly

#### `sections/data.py`

Actions:

- aggregate `service.py` and `active.py`

Acceptance:

- same structure as main plugin

### Digitizing and rendering

#### `digitizing/controller.py`

Actions:

- port selection/editing/digitizing workflows from `TectoniQ-3D`
- keep native-QGIS-safe methods only
- make commit logic write to shared layers:
  - `horizons_map` / `horizons_section`
  - `faults_map` / `faults_section`
- ensure `FeatureUID` and shared attributes are populated
- adapt any feature type handling so generic lines remain possible without inventing unsupported tables

Acceptance:

- digitized objects stay synchronized between section space and map space

#### `rendering/display.py`

Actions:

- port grid rendering, feature drawing, symbology application, canvas helpers
- remove mesh and 3D refresh interactions

Acceptance:

- section canvas rendering matches the look and behavior of the main plugin, within Lite scope

#### `rendering/state.py`

Actions:

- keep canvas view-state capture/restore
- remove live 3D preview refresh state

Acceptance:

- view state is persistent, without 3D-specific state baggage

#### `rendering/data.py`

Actions:

- aggregate `display.py` and `state.py`

Acceptance:

- same composition pattern as main plugin

### UI

#### `ui/widgets.py`

Actions:

- port reusable widgets used by the main plugin UI, especially the compact tab bar and elided labels

Acceptance:

- Lite visual language matches `TectoniQ-3D`

#### `ui/dialogs.py`

Actions:

- port reusable dialogs needed by Lite
- exclude dialogs only needed by removed features

Acceptance:

- dialogs are centralized and no longer embedded in `dock_widget.py`

#### `ui/section_canvas.py`

Actions:

- port `CustomSectionView`
- port `SectionCanvasWindow`
- align labels, controls, and window title/branding with Lite naming
- keep only supported actions and labels

Acceptance:

- section canvas behaves consistently with the main plugin

#### `ui/tabs/workspace.py`

Actions:

- port workspace tab structure from `TectoniQ-3D`
- remove SEG-Y block
- keep:
  - workspace setup
  - CRS selection
  - horizon/unit setup
  - section definition
  - save workspace

Acceptance:

- workspace tab is visually aligned with `TectoniQ-3D` and functionally Lite-safe

#### `ui/tabs/calibration.py`

Actions:

- port the tab shell and calibration controls
- remove SEG-Y display mapping controls
- keep section selection, image load, vertical domain, calibration picks, flip

Acceptance:

- calibration UI matches main plugin look without external dependencies

#### `ui/tabs/digitize.py`

Actions:

- port as-is where compatible
- preserve mode selection, edit tools, feature types, attributes, start digitizing

Acceptance:

- digitize tab parity with `TectoniQ-3D` for supported workflows

#### `ui/tabs/auxiliary.py`

Actions:

- repurpose as Lite utilities/about shell only if needed
- do not include 3D view controls
- if a tab is kept for parity, it should host only Lite-supported controls such as fault symbology or plugin info

Acceptance:

- no dead controls exposed for unsupported features

## Database Compatibility Plan

### Shared Storage Model

`TectoniQ-Lite` must use the same workspace assets as `TectoniQ-3D`:

- `workspace_config.json`
- `geosection_data.gpkg`

Shared Lite-relevant tables:

- `sections`
- `horizons_map`
- `horizons_section`
- `faults_map`
- `faults_section`

Optional shared tables that Lite may ignore but must not break:

- `horizon_meshes`
- `fault_meshes`
- `dip`
- `wells`
- `well_markers`

### Compatibility Rules

1. Lite must preserve unknown but valid workspace content created by `TectoniQ-3D`.
2. Lite must not delete unsupported layers just because it does not use them.
3. Lite must read `section_configs` in the same JSON structure.
4. Lite must write all shared fields expected by `TectoniQ-3D`.
5. Lite must generate `SectionUID` and `FeatureUID` when missing.

## Legacy GeoDigitizerLite Migration Plan

Old Lite workspaces may contain:

- old `workspace_config.json` schema
- legacy layer names
- trace geometry duplicated in config
- missing UID fields
- simplified attributes

### Migration Strategy

On workspace open:

1. detect whether the workspace is legacy Lite
2. create shared target layers if missing
3. import legacy section definitions into `sections`
4. import legacy digitized lines into:
   - `horizons_map` / `horizons_section`
   - `faults_map` / `faults_section`
5. infer or backfill:
   - `SectionUID`
   - `FeatureUID`
   - `DataSource`
   - `VerticalDomain`
   - `PositiveDown`
   - `SectionSource`
   - `TraceCRS`
6. rewrite config in the shared schema
7. leave a success notification and save immediately

### Non-Goals of Migration

- no migration of unsupported 3D outputs into Lite-only structures
- no attempt to preserve legacy naming if it conflicts with the shared schema

## Implementation Phases

### Phase 1: Rename and bootstrap

Tasks:

- rename branding to `TectoniQ-Lite`
- update `metadata.txt`
- align `geo_section_digitizer.py`

Output:

- loadable plugin with correct naming

### Phase 2: Scaffold mirrored architecture

Tasks:

- create package folders and `__init__.py`
- move UI builders out of monolith
- create thin composition modules

Output:

- empty but working architecture analogous to `TectoniQ-3D`

### Phase 3: Port workspace and section layers

Tasks:

- implement shared workspace storage
- implement section registration and activation
- support config load/save with shared schema

Output:

- Lite can create/open shared workspaces

### Phase 4: Port calibration, rendering, and digitizing

Tasks:

- move section canvas logic
- move rendering and editing logic
- connect tab widgets to new domain modules

Output:

- core section workflows working end-to-end

### Phase 5: Remove unsupported features cleanly

Tasks:

- eliminate 3D imports and controls
- eliminate `segyio` usage
- remove legacy dead code

Output:

- Lite is cleanly reduced, not half-disabled

### Phase 6: Legacy migration

Tasks:

- detect old Lite workspaces
- migrate data to shared schema
- verify no regressions on existing Lite samples

Output:

- old GeoDigitizerLite workspaces open in refactored Lite

### Phase 7: Compatibility validation

Tasks:

- create workspace in Lite and open in `TectoniQ-3D`
- create workspace in `TectoniQ-3D` and open in Lite
- verify section edit/save/reopen round-trip

Output:

- compatibility proven in both directions

## Recommended Execution Order by Module

Recommended order:

1. `metadata.txt`
2. `geo_section_digitizer.py`
3. `dock_widget.py`
4. `dock/`
5. `ui/widgets.py`
6. `ui/dialogs.py`
7. `ui/section_canvas.py`
8. `ui/tabs/workspace.py`
9. `ui/tabs/calibration.py`
10. `ui/tabs/digitize.py`
11. `ui/tabs/auxiliary.py`
12. `workspace/storage.py`
13. `workspace/crs.py`
14. `sections/service.py`
15. `sections/active.py`
16. `rendering/display.py`
17. `rendering/state.py`
18. `digitizing/controller.py`
19. legacy migration helpers
20. validation pass

## Acceptance Checklist

The refactor is complete only if all the following are true:

- plugin name is `TectoniQ-Lite`
- Lite package structure mirrors `TectoniQ-3D`
- `dock_widget.py` is lightweight
- no non-default external dependency remains in Lite
- Lite creates `workspace_config.json` and `geosection_data.gpkg` in the shared schema
- Lite can open workspaces created by `TectoniQ-3D`
- `TectoniQ-3D` can open workspaces created by Lite
- old `GeoDigitizerLite` workspaces are migrated automatically
- section definition, calibration, digitizing, editing, save, and reopen all work
- unsupported 3D features are absent, not partially exposed

## Main Risks

### Risk 1: Superficial structural alignment

The file tree may look aligned while logic remains concentrated in one file.

Mitigation:

- explicitly cap `dock_widget.py` to orchestration only

### Risk 2: Hidden dependencies on removed features

Ported code from `TectoniQ-3D` may still import PyVista, 3D controllers, or SEG-Y helpers.

Mitigation:

- remove unsupported imports during each module port, not only at the end

### Risk 3: Database incompatibility despite similar UI

A polished Lite UI would still fail the goal if it keeps writing legacy layers.

Mitigation:

- adopt the shared workspace layer names and fields first, before UI polish

### Risk 4: Destructive handling of unsupported shared layers

Lite may accidentally wipe mesh or 3D-related content from a full workspace.

Mitigation:

- only operate on Lite-relevant tables and preserve the rest untouched

## Recommended First Implementation Slice

The safest first vertical slice is:

1. rename plugin
2. scaffold architecture
3. port workspace storage using shared schema
4. port section registration
5. load image and calibration for one section
6. digitize one horizon and save it in shared tables

If this slice works, the rest of the refactor becomes additive and much lower risk.
