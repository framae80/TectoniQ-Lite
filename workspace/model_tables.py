"""Definitions of the ``gm_*`` tables of the workspace GeoPackage.

TectoniQ-Lite: copied verbatim from TectoniQ-3D ``workspace/geopackage_service.py``
(``MODEL_TABLES``, ``MODEL_TABLE_ADDED_COLUMNS``, ``ensure_model_table_columns``) so that both
plugins create and extend the tables in exactly the same way.  Keep in step with TectoniQ-3D.
"""
from __future__ import annotations

import sqlite3


MODEL_TABLES: dict[str, str] = {
    "gm_structural_groups": "group_id TEXT PRIMARY KEY, group_name TEXT NOT NULL, geological_type TEXT, stack_order INTEGER, gempy_relation TEXT, is_fault INTEGER NOT NULL DEFAULT 0, is_active INTEGER NOT NULL DEFAULT 1, parent_event_id TEXT, notes TEXT",
    "gm_elements": "element_id TEXT PRIMARY KEY, element_name TEXT NOT NULL, group_id TEXT NOT NULL, element_role TEXT, order_in_group INTEGER, volume_class TEXT, polarity INTEGER, is_active INTEGER NOT NULL DEFAULT 1",
    "gm_units": "unit_id TEXT PRIMARY KEY, unit_name TEXT NOT NULL, unit_class TEXT, group_id TEXT, element_id TEXT, relative_age TEXT, lithology TEXT, color TEXT, source TEXT, confidence TEXT, is_active INTEGER NOT NULL DEFAULT 1",
    "gm_surface_points": "point_id TEXT PRIMARY KEY, element_id TEXT, x REAL, y REAL, z REAL, point_origin TEXT NOT NULL, source_layer TEXT, source_feature_id TEXT, z_source TEXT, generation_method TEXT, confidence TEXT, uncertainty REAL, is_active INTEGER NOT NULL DEFAULT 1",
    "gm_orientations": "orientation_id TEXT PRIMARY KEY, group_id TEXT, element_id TEXT, x REAL, y REAL, z REAL, azimuth REAL, dip REAL, polarity INTEGER, orientation_type TEXT, origin TEXT, confidence TEXT, uncertainty REAL, is_active INTEGER NOT NULL DEFAULT 1",
    "gm_fault_relations": "fault_group_id TEXT NOT NULL, target_group_id TEXT NOT NULL, relation_type TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, confidence TEXT, notes TEXT, PRIMARY KEY (fault_group_id, target_group_id)",
    "gm_chronology": "older_group_id TEXT NOT NULL, younger_group_id TEXT NOT NULL, relation TEXT NOT NULL, source TEXT, confidence TEXT, notes TEXT, PRIMARY KEY (older_group_id, younger_group_id, relation)",
    "gm_propagation_rules": "group_id TEXT PRIMARY KEY, propagation_mode TEXT, default_azimuth REAL, default_dip REAL, depth_limit REAL, thickness_mode TEXT, thickness_value REAL, generate_deep_points INTEGER, sampling_step REAL, termination_mode TEXT, parameter_source TEXT, notes TEXT",
    "gm_data_mappings": "mapping_id TEXT PRIMARY KEY, layer_name TEXT NOT NULL, mapping_json TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
    "gm_imported_meshes": "mesh_id TEXT PRIMARY KEY, element_id TEXT NOT NULL, source_path TEXT NOT NULL, object_type TEXT NOT NULL, topology_json TEXT NOT NULL, color TEXT, z_positive TEXT, imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
    "gf_resistivity_datasets": "dataset_id TEXT PRIMARY KEY, dataset_name TEXT NOT NULL, source_path TEXT NOT NULL, source_format TEXT NOT NULL DEFAULT 'leapfrog_csv', crs TEXT NOT NULL, primary_property TEXT, metadata_json TEXT NOT NULL, columns_json TEXT NOT NULL, cell_count INTEGER NOT NULL, min_x REAL, max_x REAL, min_y REAL, max_y REAL, min_z REAL, max_z REAL, imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
    "gf_resistivity_cells": "cell_pk INTEGER PRIMARY KEY AUTOINCREMENT, dataset_id TEXT NOT NULL, source_cell_id TEXT NOT NULL, x REAL NOT NULL, y REAL NOT NULL, z REAL NOT NULL, dx REAL NOT NULL, dy REAL NOT NULL, dz REAL NOT NULL, properties_json TEXT NOT NULL, FOREIGN KEY(dataset_id) REFERENCES gf_resistivity_datasets(dataset_id) ON DELETE CASCADE",
    # DB-01: the horizons list (one row per horizon) and the key/value table of the database itself.
    "gm_horizons": "horizon_id TEXT PRIMARY KEY, horizon_name TEXT NOT NULL, color TEXT, line_width REAL, horizon_order INTEGER",
    "gm_meta": "key TEXT PRIMARY KEY, value TEXT",
}


# DB-01: columns added to tables that older workspaces already have.  Added
# with ALTER TABLE ... ADD COLUMN when missing; a column is never dropped or
# renamed.  ``in_model_schema`` (gm_units) tells a unit of the structural
# scheme from a unit listed only in the units table; ``source``
# (gm_fault_relations) keeps the provenance field of a fault relation.
MODEL_TABLE_ADDED_COLUMNS: dict[str, tuple[tuple[str, str], ...]] = {
    "gm_structural_groups": (
        ("fault_passive", "INTEGER"),
        ("fault_cut_at_tips", "INTEGER"),
        ("fault_tip_extension_m", "REAL"),
        ("fault_corridor_m", "REAL"),
        ("kernel_range_m", "REAL"),
    ),
    "gm_elements": (
        ("parent_element_id", "TEXT"),
        ("is_main", "INTEGER"),
        ("surface_points_nugget", "REAL"),
        ("orientations_nugget", "REAL"),
    ),
    "gm_units": (
        ("unit_order", "INTEGER"),
        ("bottom_horizon", "TEXT"),
        ("average_thickness", "TEXT"),
        ("age_notes", "TEXT"),
        ("velocity_v0", "REAL"),
        ("velocity_k", "REAL"),
        ("in_model_schema", "INTEGER"),
    ),
    "gm_fault_relations": (
        ("source", "TEXT"),
    ),
}


def ensure_model_table_columns(connection: sqlite3.Connection) -> list[str]:
    """Add the DB-01 columns missing from the ``gm_*`` tables; return the ``table.column`` added.

    Runs on an open connection (inside the caller's transaction, if any).  A
    table that does not exist is skipped.
    """
    added = []
    for table, columns in MODEL_TABLE_ADDED_COLUMNS.items():
        existing = {str(row[1]).casefold() for row in connection.execute(f"PRAGMA table_info({table})")}
        if not existing:
            continue
        for name, kind in columns:
            if name.casefold() not in existing:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                added.append(f"{table}.{name}")
    return added
