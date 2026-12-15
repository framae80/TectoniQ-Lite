# TectoniQ-Lite and the TectoniQ-3D geological database

> 2026-12-03, TectoniQ-Lite 0.2. Reference: TectoniQ-3D working copy
> `GemPy_QGIS_DEV/20261112_TectoniQ-3D/TectoniQ-3D` (database refactor DB-01..DB-08, DB-02b).

TectoniQ-Lite opens and writes the same workspaces as TectoniQ-3D. Horizons, units and fault
systems live only in the `gm_*` tables of `geosection_data.gpkg`; each digitized line stores
the UID of its object in `ObjectUID`. TectoniQ-Lite uses only QGIS/PyQt and the Python
standard library (`sqlite3`).

## Files copied from TectoniQ-3D (keep in step)

| TectoniQ-Lite | TectoniQ-3D source | Difference |
|---|---|---|
| `workspace/model_schema.py` | `gempy_integration/model_schema.py` | none |
| `workspace/model_tables.py` | `workspace/geopackage_service.py` (`MODEL_TABLES`, `MODEL_TABLE_ADDED_COLUMNS`, `ensure_model_table_columns`) | only these three |
| `workspace/database.py` | `workspace/database.py` | import lines |
| `workspace/database_migration.py` | `workspace/database_migration.py` | import lines |
| `workspace/basement.py` | `workspace/basement.py` | none |
| `workspace/database_draft.py` | `ui/database_dialog.py` (`DatabaseDraft`, `DraftError`, `_move`) | Qt-free header |
| `workspace/geology.py` (top functions) | `workspace/stratigraphy.py` (`add_fault_to_schema`, `_rename_values`, `parse_velocity`) and `digitizing/database_lists.py` (`fault_entries`) | rewritten, same rules |

When TectoniQ-3D changes one of these (a new `gm_*` column, a new migration step, a new rule
in `DatabaseDraft`), copy the change here. A `gm_*` column added by TectoniQ-3D and unknown to
TectoniQ-Lite is not lost: `WorkspaceDatabaseStore` reads and writes only the columns it knows
and never drops a column, but a Lite save rewrites the rows, so a value in an unknown column
of `gm_structural_groups`, `gm_elements` or `gm_units` would be reset to NULL. Keep the copies
current.

## What TectoniQ-Lite writes

- **Line layers** (`horizons_*`, `faults_*`): the same fields as TectoniQ-3D
  (`_digitized_field_defs`): uncertainty fields, `GemPyNugget`, `GemPyUse`, `ObjectUID`.
  New lines: `ObjectUID`, `Name`, `Horizon` (horizons), `Kinematics` (the fault's default) as
  TectoniQ-3D `_line_name_attributes`. Generic lines: `Type = L`, no `ObjectUID`. (TectoniQ-3D
  up to 2026-12-03 rewrote the map copy of a generic line as type H at every open; fixed there
  the same day, with a repair of the damaged map copies at open.)
- **Map Z of positive-down sections**: `datum - value` (`SectionTransformer.section_to_map`,
  datum = `segy_datum`), as TectoniQ-3D.
- **`gm_*` tables**: through `WorkspaceDatabaseStore.save` (one transaction, read back);
  `gm_meta.plugin_version` holds the TectoniQ-Lite version after a Lite save.
- **`workspace_config.json`**: read, updated and written back; only `schema_version`,
  `strat_scheme`/`units_scheme` (rows derived from the database), `fault_symbology` (width),
  `sections`, `workspace_view` (merged), `workspace_crs_authid`, `database_version` and, if
  missing, `min_plugin_version` are written. Section asset paths are written relative to the
  workspace. All other keys are kept.

- **Map lines (0.3)**: drawn on `horizons_map`/`faults_map` with the attributes of TectoniQ-3D
  `_map_digitize_attrs_for_type` (`DataSource=map`, `Section` NULL, `SectionSource=map`,
  `VerticalDomain=elevation`, object fields) and vertex Z from the DEM (`_sample_map_dem_z`,
  default Z otherwise), ported in `digitizing/map_mode.py`.
- **Map dips (0.3)**: `dip` layer with the fields of TectoniQ-3D `_dip_field_defs`; rows as
  TectoniQ-3D `_add_dip_feature` (DipUID, Formation, ObjectUID, Horizon = bottom horizon of a unit,
  Strike, Azimuth = strike + 90, Dip, Polarity 1, G_x/G_y/G_z, Z, `[TQ_DIP:map:]` Desc tag;
  Section fields NULL).

## Objects tab and selection (0.4)

`objects/tab.py` ports the line and dip parts of the TectoniQ-3D Objects tab (`objects/service.py`,
`objects/dips_tree.py`); `selection/manager.py` is a copy of TectoniQ-3D's (log tag only differs:
keep in step). Visibility keys as TectoniQ-3D: `"<H|F>:<name casefold>"` per object,
`"line:<FeatureUID>"` per line, in `object_visibility` of `workspace_config.json`; TectoniQ-Lite
changes only `"2d"` and keeps `"3d"`. *Move to another database entry* writes what TectoniQ-3D
`assign_features_to_object` writes (H: ObjectUID/Name/Horizon/Type H, generic: Type L and empty
fields, F: ObjectUID/Name, dips: ObjectUID/Formation/Horizon).

## FaultStudio export (0.3)

`digitizing/faultstudio.py`. Format read from the FaultStudio plugin (`T0_class.py`,
`load_from_csv.py`): `faultId` integer, one FaultStudio fault per id; `depth` metres positive up;
null -999999; poor point = dip, dipDir and extrusions all null. TectoniQ-Lite: one `faultId` per
database object (all its section and map lines and, for a fault, its dips), `nickname` = name,
every point a poor point, dip orientation in `notes` (decision 2026-12-04).

**Future (user note 2026-12-04):** dips may become FaultStudio *rich points*. Change only
`FaultStudioExportMixin._faultstudio_dip_values` (dip = Dip, dipDir = Azimuth, extrudeUD /
extrudeDD in metres along dip, optional typeExtrus / extrudeSx / extrudeDx) and decide where the
extrusion lengths come from (asked at export, or stored per dip). FaultStudio refuses a point with
dip/dipDir but no extrusions ("warning" case of `spot_if_poor`).

## Not in TectoniQ-Lite (edited in TectoniQ-3D, kept unchanged)

GemPy settings (model in GemPy, stratigraphic groups and stack relations, fault offsets,
kernel range, mesh cut, finite faults, horizon GemPy flag), section dips and dip editing, wells, meshes, the Objects
tab and *Move to another database entry*, the F-04 dip section fields (TectoniQ-3D fills them
at its next open).

## Test

`test_lite_db.py` (headless, QGIS 3.40 Python) opened an old Lite workspace (migration) and a
TectoniQ-3D workspace (Synthetic example), edited the database, digitized H/F/L lines, and
checked the result with TectoniQ-3D's own `WorkspaceDatabaseStore` and Workspace Doctor
(`workspace/doctor.py`): no new error or warning.
