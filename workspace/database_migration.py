"""One-time migration of a workspace to the geological database (DB-01).

Runs at workspace open when ``gm_meta`` holds no database version.  It only adds:
tables, columns, rows, the ``ObjectUID`` of the line and dip layers, and the free name
of a line at the end of its ``Desc``.  Everything is written in one SQLite transaction,
``gm_meta`` last, so a failure leaves the GeoPackage as it was and the next open tries
again.  No QGIS import: the GeoPackage is read and written with ``sqlite3``.

The eight steps follow ``docs/fable_review/06_DATABASE_REFACTOR.md``:

1. copy ``workspace_config.json`` to ``workspace_config.pre_database_<date>.json``;
2. the structural scheme from the block ``geological_model_schema`` (built from the units
   table with ``schema_from_legacy`` when the block is empty);
3. horizons and unit fields from ``strat_scheme`` and ``units_scheme``;
4. a fault group with one fault: its fault is a master fault (a system of its own); a group
   with several faults is kept as it is and listed;
5. a fault that exists only as a line name: a new fault in a system of its own, *model in
   GemPy* off;
6. ``ObjectUID`` of the line and dip layers filled by name (an existing value is never
   changed);
7. the database version in ``gm_meta`` (the caller writes the minimum plugin version to the
   config, after the commit);
8. the report, returned as plain data (see :func:`format_report`).
"""
from __future__ import annotations

import difflib
import os
import re
import shutil
import traceback
from datetime import datetime

# TectoniQ-Lite: copy of TectoniQ-3D ``workspace/database_migration.py``; only this import differs.
from .model_schema import (
    GeologicalModelSchema,
    ModelElement,
    ModelGroup,
    ModelUnit,
    schema_from_legacy,
)
from .database import (
    DATABASE_VERSION,
    GENERIC_LINE_NAMES,
    META_DATABASE_VERSION,
    META_FAULT_COLORS_MIGRATED,
    META_MIGRATED_AT,
    META_PLUGIN_VERSION,
    DatabaseLockedError,
    WorkspaceDatabaseStore,
    _read_meta,
    _write_meta,
    canonical_database,
    compose_database,
    name_key,
    next_fault_color,
    normalize_name,
    plugin_version as read_plugin_version,
)


HORIZON_LINE_TABLES = ("horizons_map", "horizons_section")
FAULT_LINE_TABLES = ("faults_map", "faults_section")
DIP_TABLE = "dip"
OBJECT_UID_FIELD = "ObjectUID"
FREE_NAME_LABEL = "Name: "
REVIEW_LIST_LIMIT = 200
NEAR_DUPLICATE_RATIO = 0.9


def _new_report(status, message=""):
    return {
        "status": status,  # migrated | already_migrated | locked | skipped | failed
        "message": message,
        "database_version": DATABASE_VERSION,
        "date": datetime.now().isoformat(timespec="seconds"),
        "config_backup": "",
        "created": {},
        "linked": {},
        "review": {},
        "free_names_moved_to_desc": [],
        "duration_s": 0.0,
    }


def _table_columns(connection, table):
    return {str(row[1]): str(row[1]) for row in connection.execute(f'PRAGMA table_info("{table}")')}


def _ensure_object_uid_column(connection, table):
    """Return True when ``table`` exists (after adding ``ObjectUID`` if it was missing)."""
    columns = _table_columns(connection, table)
    if not columns:
        return False
    if OBJECT_UID_FIELD.casefold() not in {name.casefold() for name in columns}:
        connection.execute(f'ALTER TABLE "{table}" ADD COLUMN "{OBJECT_UID_FIELD}" TEXT')
    return True


def _read_lines(connection, table):
    columns = {name.casefold(): name for name in _table_columns(connection, table)}

    def col(name):
        actual = columns.get(name.casefold())
        return f'"{actual}"' if actual else "NULL"

    sql = (f'SELECT fid, {col("Type")}, {col("Horizon")}, {col("Name")}, {col("Desc")}, {col("FeatureUID")}, '
           f'{col("Section")}, {col(OBJECT_UID_FIELD)} FROM "{table}" ORDER BY fid')
    return [
        {"fid": row[0], "type": str(row[1] or "").strip().upper(), "horizon": row[2], "name": row[3], "desc": row[4],
         "feature_uid": row[5], "section": row[6], "object_uid": row[7], "has_desc": "desc" in columns}
        for row in connection.execute(sql)
    ]


def _read_dips(connection):
    columns = {name.casefold(): name for name in _table_columns(connection, DIP_TABLE)}

    def col(name):
        actual = columns.get(name.casefold())
        return f'"{actual}"' if actual else "NULL"

    sql = (f'SELECT fid, {col("Formation")}, {col("Horizon")}, {col("DipUID")}, {col(OBJECT_UID_FIELD)} '
           f'FROM "{DIP_TABLE}" ORDER BY fid')
    return [{"fid": row[0], "formation": row[1], "horizon": row[2], "dip_uid": row[3], "object_uid": row[4]}
            for row in connection.execute(sql)]


def _line_entry(table, line, name=None):
    return {"layer": table, "fid": line["fid"], "feature_uid": str(line["feature_uid"] or ""),
            "section": str(line["section"] or ""), "name": normalize_name(line["name"] if name is None else name)}


def _alnum_key(value):
    return re.sub(r"[^0-9a-z]", "", name_key(value))


def _bare_key(value):
    """Name without separators, the word "fault" and an "F" before a number: "F1", "Fault 1", "fault_01" -> "1"."""
    text = re.sub(r"fault", " ", name_key(value))
    text = re.sub(r"(^|[^0-9a-z])f(?=\d)", " ", text)
    text = re.sub(r"[^0-9a-z]", "", text)
    return re.sub(r"(?<![0-9])0+(?=\d)", "", text)


def near_duplicate_names(names):
    """Pairs of distinct names that look like spellings of one name (listed, never merged)."""
    distinct = []
    seen = set()
    for name in names:
        key = name_key(name)
        if key and key not in seen:
            seen.add(key)
            distinct.append(normalize_name(name))
    pairs = []
    for index, first in enumerate(distinct):
        for second in distinct[index + 1:]:
            a, b = name_key(first), name_key(second)
            same_numbers = re.findall(r"\d+", a) == re.findall(r"\d+", b)
            if (_alnum_key(first) == _alnum_key(second) or (_bare_key(first) and _bare_key(first) == _bare_key(second))
                    or (same_numbers and difflib.SequenceMatcher(None, a, b).ratio() >= NEAR_DUPLICATE_RATIO)):
                pairs.append([first, second])
    return pairs


def _free_name_desc(desc, free_name):
    """``Desc`` with ``free_name`` appended; None when it is already at the end."""
    text = str(desc or "")
    segment = FREE_NAME_LABEL + free_name
    if text.rstrip().endswith(segment):
        return None
    return f"{text.rstrip()}; {segment}" if text.strip() else segment


def _backup_config(config_path, today):
    if not config_path or not os.path.exists(config_path):
        return ""
    folder = os.path.dirname(config_path)
    stem = f"workspace_config.pre_database_{today}"
    target = os.path.join(folder, stem + ".json")
    index = 2
    while os.path.exists(target):
        target = os.path.join(folder, f"{stem}_{index}.json")
        index += 1
    shutil.copy2(config_path, target)
    return target


def _limited(items):
    items = list(items)
    return items[:REVIEW_LIST_LIMIT], len(items)


def repair_duplicate_fault_groups(schema) -> list[str]:
    """One-time repair of the migration (moved from the GemPy module by DB-03); returns the removed groups.

    Older versions promoted a fault group at compute time by comparing the fault *element*
    name, and could add ``Fault_01`` beside the valid ``Fault_01_Surface`` group.  Two groups
    of one name are never a valid GemPy stack: among the fault groups of one name the
    explicitly typed fault with the most descriptive fault-surface element is kept; the
    others, their elements, units and relations, are removed.
    """
    groups_by_name = {}
    for group in schema.groups:
        groups_by_name.setdefault(str(group.name or "").strip(), []).append(group)
    remove_ids, removed = set(), []
    for name, matches in groups_by_name.items():
        if not name or len(matches) < 2:
            continue
        fault_matches = [group for group in matches if group.is_fault or group.gempy_relation == "FAULT"]
        if not fault_matches:
            continue

        def score(group):
            names = [element.name for element in schema.elements if element.group_uid == group.uid]
            return (str(getattr(group, "geological_type", "")).lower() == "fault",
                    any("surface" in str(item).lower() for item in names), len(names))

        survivor = max(fault_matches, key=score)
        for group in matches:
            if group.uid != survivor.uid:
                remove_ids.add(group.uid)
                removed.append(group.name)
    if not remove_ids:
        return []
    schema.groups = [group for group in schema.groups if group.uid not in remove_ids]
    schema.elements = [element for element in schema.elements if element.group_uid not in remove_ids]
    schema.units = [unit for unit in schema.units if unit.group_uid not in remove_ids]
    schema.fault_relations = [relation for relation in schema.fault_relations
                              if relation.fault_group_uid not in remove_ids and relation.target_group_uid not in remove_ids]
    for name in ("chronology", "semantic_relations"):
        setattr(schema, name, [relation for relation in getattr(schema, name)
                               if relation.source_uid not in remove_ids and relation.target_uid not in remove_ids])
    return removed


def migrate_workspace_database(gpkg_path, *, config_path="", schema_payload=None, strat_scheme=None,
                               units_scheme=None, legacy_schema=None, plugin_version=None, timeout=1.0,
                               today=None):
    """Migrate one workspace GeoPackage; return the report (plain data, never raises)."""
    started = datetime.now()
    if not gpkg_path or not os.path.exists(gpkg_path):
        return _new_report("skipped", "The workspace has no GeoPackage yet.")
    store = WorkspaceDatabaseStore(gpkg_path, timeout=timeout)
    if store.is_migrated():
        return _new_report("already_migrated")
    try:
        connection = store.connect_for_write()
    except DatabaseLockedError as exc:
        return _new_report("locked", f"The GeoPackage is locked or read-only ({exc}); the database was not "
                                     "migrated. Nothing was written. Close other programs using the file and "
                                     "open the workspace again.")
    except Exception as exc:  # noqa: BLE001 - reported, never raised
        return _new_report("failed", f"The GeoPackage could not be opened for the migration: {exc}")
    report = _new_report("migrated")
    try:
        if _read_meta_safe(connection).get(META_DATABASE_VERSION):
            connection.execute("ROLLBACK")
            return _new_report("already_migrated")
        today = today or datetime.now().strftime("%Y%m%d")
        # 1. config backup (after the lock is held: a locked file leaves no trace)
        report["config_backup"] = _backup_config(config_path, today)
        # 2. structural scheme
        schema = GeologicalModelSchema.from_dict(schema_payload or {})
        built_from_units = False
        if not schema.groups and units_scheme:
            schema = schema_from_legacy(list(units_scheme or []), dict(legacy_schema or {}))
            schema.legacy_migration = dict((legacy_schema or {}).get("legacy_migration", {}) or {})
            built_from_units = True
        repaired_groups = repair_duplicate_fault_groups(schema)
        schema_unit_colors = {unit.uid: unit.color for unit in schema.units}
        # 3. horizons and unit fields
        database, _horizon_uids, _unit_uids = compose_database(schema, strat_scheme or [], units_scheme or [])
        schema = database.schema
        color_conflicts = []
        for unit in database.units:
            before = schema_unit_colors.get(unit.uid)
            if unit.uid in schema_unit_colors and before and str(before).casefold() != str(unit.color).casefold():
                color_conflicts.append({"unit": unit.name, "scheme_color": before, "units_table_color": unit.color})
        # 4. fault systems from the existing fault groups
        fault_groups = [group for group in schema.groups if group.is_fault]
        several = []
        for group in fault_groups:
            members = [element for element in schema.elements if element.group_uid == group.uid]
            if len(members) == 1:
                members[0].is_main = True
                members[0].parent_element_uid = None
            elif len(members) > 1:
                several.append({"group": group.name, "faults": [element.name for element in members]})
        fault_group_uids = {group.uid for group in fault_groups}
        faults_by_key = {}
        for element in schema.elements:
            if element.group_uid in fault_group_uids:
                faults_by_key.setdefault(name_key(element.name), element)
        horizons_by_key = {}
        for horizon in database.horizons:
            horizons_by_key.setdefault(name_key(horizon.name), horizon)
        # read the layers
        lines = {}
        for table in HORIZON_LINE_TABLES + FAULT_LINE_TABLES:
            if _ensure_object_uid_column(connection, table):
                lines[table] = _read_lines(connection, table)
        dips = _read_dips(connection) if _ensure_object_uid_column(connection, DIP_TABLE) else []
        # 5. faults that exist only as line names
        generic_fault_lines = []
        created_faults = []
        unmatched_order = []
        for table in FAULT_LINE_TABLES:
            for line in lines.get(table, []):
                name = normalize_name(line["name"]) or normalize_name(line["horizon"])
                key = name_key(name)
                if key in GENERIC_LINE_NAMES:
                    generic_fault_lines.append(_line_entry(table, line, name))
                elif key not in faults_by_key and key not in [item[0] for item in unmatched_order]:
                    unmatched_order.append((key, name))
        next_order = max([int(group.stack_order or 0) for group in schema.groups] or [-1]) + 1
        group_names = {name_key(group.name) for group in schema.groups}
        for key, name in unmatched_order:
            group_name = f"{name}_series"
            suffix = 2
            while name_key(group_name) in group_names:
                group_name = f"{name}_series_{suffix}"
                suffix += 1
            group_names.add(name_key(group_name))
            group = ModelGroup(name=group_name, geological_type="fault", stack_order=next_order,
                               gempy_relation="FAULT", is_fault=True, is_active=False)
            next_order += 1
            element = ModelElement(name=name, group_uid=group.uid, role="fault_surface", is_active=False, is_main=True)
            schema.groups.append(group)
            schema.elements.append(element)
            schema.units.append(ModelUnit(name=name, group_uid=group.uid, element_uid=element.uid))
            faults_by_key[key] = element
            created_faults.append(name)
        # 6. ObjectUID of lines and dips, free names to Desc
        updates = {}
        desc_updates = {}
        linked = {}
        unknown_horizon_lines = []
        generic_lines = 0
        line_name_keys = set()
        free_names = []
        for table, rows in lines.items():
            is_fault_table = table in FAULT_LINE_TABLES
            count = 0
            for line in rows:
                name = normalize_name(line["name"])
                horizon_name = normalize_name(line["horizon"])
                line_name_keys.update(key for key in (name_key(name), name_key(horizon_name)) if key)
                if not is_fault_table and line["type"] == "L":
                    generic_lines += 1
                    continue
                if is_fault_table:
                    object_name = name or horizon_name
                    key = name_key(object_name)
                    target = faults_by_key.get(key) if key not in GENERIC_LINE_NAMES else None
                else:
                    object_name = horizon_name or (name if name_key(name) not in GENERIC_LINE_NAMES else "")
                    target = horizons_by_key.get(name_key(object_name)) if object_name else None
                    if target is None:
                        unknown_horizon_lines.append(_line_entry(table, line, object_name or name))
                if target is None:
                    continue
                count += 1
                if not str(line["object_uid"] or "").strip():
                    updates.setdefault(table, []).append((target.uid, line["fid"]))
                free = name
                if (line["has_desc"] and free and name_key(free) not in GENERIC_LINE_NAMES
                        and free != normalize_name(target.name)):
                    new_desc = _free_name_desc(line["desc"], free)
                    if new_desc is not None:
                        desc_updates.setdefault(table, []).append((new_desc, line["fid"]))
                        free_names.append({**_line_entry(table, line), "object": target.name})
            linked[table] = {"lines": len(rows), "linked": count}
        units_by_key = {}
        for unit in database.all_units():
            units_by_key.setdefault(name_key(unit.name), unit)
        # A dip belongs to a fault or a unit, never to a horizon (maintainer, 2026-11-14).
        # ``Formation`` holds the unit or fault (as _build_dip_payload writes it), ``Horizon``
        # the basal horizon of the unit: the first one filled is the name of the dip.
        units_by_bottom = {}
        for unit in database.units:
            bottom = name_key(unit.bottom_horizon)
            if bottom:
                units_by_bottom.setdefault(bottom, []).append(unit)
        dip_kinds = {"fault": 0, "unit": 0, "unit_by_horizon": 0}
        unknown_dips = {}
        for dip in dips:
            label = normalize_name(dip["formation"]) or normalize_name(dip["horizon"])
            key = name_key(label)
            target, kind = None, ""
            if key:
                # a fault first: the scheme also holds a unit named after each fault
                if key in faults_by_key:
                    target, kind = faults_by_key[key], "fault"
                elif key in units_by_key:
                    target, kind = units_by_key[key], "unit"
                elif len(units_by_bottom.get(key, [])) == 1:
                    target, kind = units_by_bottom[key][0], "unit_by_horizon"
            if target is None:
                label = label or "(empty)"
                unknown_dips[label] = unknown_dips.get(label, 0) + 1
                continue
            dip_kinds[kind] += 1
            if not str(dip["object_uid"] or "").strip():
                updates.setdefault(DIP_TABLE, []).append((target.uid, dip["fid"]))
        if dips or DIP_TABLE in updates:
            linked[DIP_TABLE] = {"lines": len(dips), "linked": sum(dip_kinds.values()), **dip_kinds}
        created_names = {name_key(name) for name in created_faults}
        elements_without_lines = [element.name for element in schema.elements
                                  if name_key(element.name) not in line_name_keys
                                  and name_key(element.name) not in created_names]
        # write: tables first, the line attributes, gm_meta last
        stored = store.save(database, connection=connection)
        for table, values in updates.items():
            connection.executemany(
                f'UPDATE "{table}" SET "{OBJECT_UID_FIELD}" = ? WHERE fid = ? '
                f'AND ("{OBJECT_UID_FIELD}" IS NULL OR trim("{OBJECT_UID_FIELD}") = \'\')',
                values,
            )
        for table, values in desc_updates.items():
            connection.executemany(f'UPDATE "{table}" SET "Desc" = ? WHERE fid = ?', values)
        version = plugin_version if plugin_version is not None else read_plugin_version()
        # 7. the database version, last
        _write_meta(connection, {META_PLUGIN_VERSION: version, META_MIGRATED_AT: report["date"],
                                 META_DATABASE_VERSION: str(DATABASE_VERSION)})
        connection.execute("COMMIT")
        canonical = canonical_database(database)
        report["created"] = {
            "structural_groups": len(stored.schema.groups),
            "faults": len(stored.faults()),
            "master_faults": len(stored.master_faults()),
            "elements": len(stored.schema.elements),
            "units": len(stored.all_units()),
            "horizons": len(stored.horizons),
            "fault_relations": len(stored.schema.fault_relations),
            "chronology_relations": len(stored.schema.chronology),
            "faults_from_line_names": list(created_faults),
            "scheme_built_from_units_table": built_from_units,
            "duplicate_relations_not_stored": (len(schema.fault_relations) - len(canonical.schema.fault_relations))
            + (len(schema.chronology) - len(canonical.schema.chronology)),
        }
        report["linked"] = linked
        report["linked"]["generic_lines"] = generic_lines
        review = report["review"]
        review["fault_lines_with_generic_name"], review["fault_lines_with_generic_name_count"] = _limited(generic_fault_lines)
        review["horizon_lines_not_in_horizons_list"], review["horizon_lines_not_in_horizons_list_count"] = _limited(
            unknown_horizon_lines)
        review["faults_created_from_line_names"] = list(created_faults)
        review["scheme_elements_without_lines"] = elements_without_lines
        review["dips_to_assign"] = [{"name": name, "dips": count} for name, count in sorted(unknown_dips.items())]
        review["dips_to_assign_count"] = sum(unknown_dips.values())
        review["fault_groups_with_several_faults"] = several
        review["duplicate_fault_groups_removed"] = list(repaired_groups)
        review["near_duplicate_fault_names"] = near_duplicate_names(
            [element.name for element in stored.faults()])
        review["unit_color_conflicts"] = color_conflicts
        report["free_names_moved_to_desc"], report["free_names_moved_to_desc_count"] = _limited(free_names)
        report["duration_s"] = round((datetime.now() - started).total_seconds(), 3)
        report["message"] = "The workspace was migrated to the geological database."
        return report
    except Exception as exc:  # noqa: BLE001 - reported, never raised
        try:
            connection.execute("ROLLBACK")
        except Exception:  # noqa: BLE001
            pass
        failed = _new_report("failed", f"The database migration failed and was rolled back; nothing was changed in "
                                       f"the GeoPackage ({exc}). The workspace opens as before; the migration is "
                                       f"tried again at the next open.")
        failed["config_backup"] = report.get("config_backup", "")
        failed["traceback"] = traceback.format_exc()
        return failed
    finally:
        connection.close()


def _read_meta_safe(connection):
    try:
        return _read_meta(connection)
    except Exception:  # noqa: BLE001
        return {}


def report_needs_review(report) -> bool:
    review = (report or {}).get("review", {})
    return any(value for key, value in review.items() if not key.endswith("_count"))


def format_report(report) -> str:
    """The report as plain text (dialog, Copy button, log)."""
    report = report or {}
    lines = [f"TectoniQ 3D - geological database migration ({report.get('date', '')})",
             f"Status: {report.get('status', '')}"]
    if report.get("message"):
        lines.append(str(report["message"]))
    if report.get("config_backup"):
        lines.append(f"Configuration copied to: {report['config_backup']}")
    created = report.get("created") or {}
    if created:
        lines.append("")
        lines.append("Created in the database:")
        for key in ("structural_groups", "faults", "master_faults", "elements", "units", "horizons",
                    "fault_relations", "chronology_relations"):
            if key in created:
                lines.append(f"  {key.replace('_', ' ')}: {created[key]}")
        if created.get("scheme_built_from_units_table"):
            lines.append("  the structural scheme was built from the units table (the configuration had none)")
        if created.get("duplicate_relations_not_stored"):
            lines.append(f"  repeated relations stored once: {created['duplicate_relations_not_stored']}")
    linked = report.get("linked") or {}
    if linked:
        lines.append("")
        lines.append("Lines and dips linked to a database object (ObjectUID):")
        for table, value in linked.items():
            if isinstance(value, dict):
                extra = ", ".join(f"{label} {value[kind]}" for kind, label in (
                    ("fault", "to a fault"), ("unit", "to a unit"), ("unit_by_horizon", "to a unit through its bottom horizon"))
                    if kind in value)
                lines.append(f"  {table}: {value.get('linked', 0)} of {value.get('lines', 0)}" + (f" ({extra})" if extra else ""))
        if linked.get("generic_lines"):
            lines.append(f"  generic lines (type L, linked to nothing): {linked['generic_lines']}")
    free = report.get("free_names_moved_to_desc") or []
    if free:
        lines.append("")
        lines.append(f"Free line names appended to Desc: {report.get('free_names_moved_to_desc_count', len(free))}")
        for item in free:
            lines.append(f"  {item['layer']} fid {item['fid']}: '{item['name']}' (object '{item['object']}')")
    review = report.get("review") or {}
    inactive = review.get("faults_created_from_line_names") or []
    if inactive:
        lines.append("")
        lines.append(f"Faults created from line names, model in GemPy OFF: {len(inactive)}")
        lines.append("  The next GemPy run leaves these faults out until they are switched on in the database "
                     "(before, the GemPy computation added them as active faults).")
        for name in inactive:
            lines.append(f"    {name}")
    labels = (
        ("fault_lines_with_generic_name", "Fault lines named only 'Fault' or with no name"),
        ("horizon_lines_not_in_horizons_list", "Horizon lines whose name is not in the horizons list"),
        ("scheme_elements_without_lines", "Elements of the scheme with no line"),
        ("dips_to_assign", "Dips to assign (no fault or unit of that name, and no single unit with that bottom "
                           "horizon; ObjectUID left empty)"),
        ("fault_groups_with_several_faults", "Fault groups that hold several faults (kept; split them if wanted)"),
        ("duplicate_fault_groups_removed", "Duplicate fault groups of one name removed (one-time repair)"),
        ("near_duplicate_fault_names", "Fault names that look alike (not merged)"),
        ("unit_color_conflicts", "Units whose scheme colour differed from the units table (the table colour is kept)"),
    )
    if any(review.get(key) for key, _label in labels):
        lines.append("")
        lines.append("To review:")
    for key, label in labels:
        items = review.get(key) or []
        if not items:
            continue
        total = review.get(f"{key}_count", len(items))
        lines.append(f"  {label}: {total}")
        for item in items:
            if isinstance(item, dict) and "layer" in item:
                where = f", section {item['section']}" if item.get("section") else ""
                lines.append(f"    {item['layer']} fid {item['fid']}: '{item['name']}'{where}")
            elif isinstance(item, dict) and "dips" in item:
                lines.append(f"    '{item['name']}': {item['dips']} dips")
            elif isinstance(item, dict) and "faults" in item:
                lines.append(f"    {item['group']}: " + ", ".join(item["faults"]))
            elif isinstance(item, dict) and "unit" in item:
                lines.append(f"    {item['unit']}: scheme {item['scheme_color']}, table {item['units_table_color']}")
            elif isinstance(item, list):
                lines.append("    " + " / ".join(item))
            else:
                lines.append(f"    {item}")
        if total > len(items):
            lines.append(f"    ... and {total - len(items)} more")
    if report.get("duration_s"):
        lines.append("")
        lines.append(f"Duration: {report['duration_s']:.2f} s")
    return "\n".join(lines)


# ---- fault colours (DB-02b) --------------------------------------------------------------
# The colours of the four kinematics buttons that tab 7 had before 2026-11-15, and their
# key in ``fault_symbology`` of ``workspace_config.json``.
LEGACY_KINEMATICS_COLORS = {"normal": "#ff0000", "reverse": "#0000ff", "strike_slip": "#00ff00",
                            "undefined": "#00ffff"}


def _kinematics_key(value) -> str:
    text = " ".join(str(value or "").strip().lower().replace("_", " ").replace("-", " ").split())
    if text in ("normal", "reverse"):
        return text
    if text == "strike slip":
        return "strike_slip"
    return "undefined"


def legacy_kinematics_colors(fault_symbology=None) -> dict:
    """The old button colours: those saved in ``fault_symbology``, else the old defaults."""
    colors = dict(LEGACY_KINEMATICS_COLORS)
    if isinstance(fault_symbology, dict):
        for key in colors:
            value = str(fault_symbology.get(key) or "").strip()
            if value:
                colors[key] = value
    return colors


def read_fault_line_kinematics(connection) -> tuple[dict, dict]:
    """``({ObjectUID: {kinematics: count}}, {name key: {kinematics: count}})`` of the fault lines.

    A line with an ``ObjectUID`` counts for that UID only; one without counts for its name
    (``Name``, else ``Horizon``).  Kinematics are the keys of :data:`LEGACY_KINEMATICS_COLORS`.
    """
    by_uid, by_name = {}, {}
    for table in FAULT_LINE_TABLES:
        columns = {name.casefold(): name for name in _table_columns(connection, table)}
        if not columns:
            continue

        def col(name, columns=columns):
            actual = columns.get(name.casefold())
            return f'"{actual}"' if actual else "NULL"

        sql = (f'SELECT {col("Type")}, {col(OBJECT_UID_FIELD)}, {col("Name")}, {col("Horizon")}, '
               f'{col("Kinematics")} FROM "{table}"')
        for line_type, object_uid, name, horizon, kinematics in connection.execute(sql):
            if str(line_type or "F").strip().upper() != "F":
                continue
            key = _kinematics_key(kinematics)
            object_uid = str(object_uid or "").strip()
            if object_uid:
                counts = by_uid.setdefault(object_uid, {})
            else:
                label = name_key(name or horizon)
                if not label:
                    continue
                counts = by_name.setdefault(label, {})
            counts[key] = counts.get(key, 0) + 1
    return by_uid, by_name


def _most_common(counts) -> str:
    """The kinematics counted most often; a tie goes to the first in the order of the old buttons."""
    if not counts:
        return ""
    order = list(LEGACY_KINEMATICS_COLORS)
    return max(counts, key=lambda key: (counts[key], -order.index(key) if key in order else -len(order)))


def fault_colors_for_migration(database, fault_symbology=None, line_kinematics=None) -> dict:
    """``{fault UID: (colour, source)}`` for the faults of ``database`` that have no colour yet.

    The colour keeps the look of the workspace before DB-02b: the old button colour of the
    fault's default kinematics; else that of the kinematics most common among its lines (by
    ``ObjectUID``, plus the unlinked lines of the same name); else the next palette colour.
    ``source`` is ``"default kinematics"``, ``"lines"`` or ``"palette"``.
    """
    colors = legacy_kinematics_colors(fault_symbology)
    by_uid, by_name = line_kinematics or ({}, {})
    existing = dict(getattr(database, "element_colors", None) or {})
    result = {}
    pending = []
    for element in database.faults():
        if existing.get(element.uid):
            continue
        default = str((database.element_kinematics or {}).get(element.uid) or "").strip()
        if default and _kinematics_key(default) != "undefined":
            result[element.uid] = (colors[_kinematics_key(default)], "default kinematics")
            continue
        counts = dict(by_uid.get(element.uid) or {})
        for key, count in (by_name.get(name_key(element.name)) or {}).items():
            counts[key] = counts.get(key, 0) + count
        kinematics = _most_common(counts)
        if kinematics:
            result[element.uid] = (colors[kinematics], "lines")
            continue
        pending.append(element.uid)
    used = [value for value in existing.values() if value] + [color for color, _source in result.values()]
    for uid in pending:
        color = next_fault_color(used)
        used.append(color)
        result[uid] = (color, "palette")
    return result


def migrate_fault_colors(gpkg_path, fault_symbology=None, *, timeout=1.0) -> dict:
    """Give every fault of a migrated workspace a colour, once (DB-02b); return a report, never raise.

    Only faults with no colour get one; nothing else changes.  The date goes to ``gm_meta``
    (``fault_colors_migrated_at``) in the same transaction, so the step runs once.
    Statuses: ``migrated``, ``already_migrated``, ``not_migrated`` (no database yet),
    ``locked``, ``skipped``, ``failed``.
    """
    report = {"status": "", "message": "", "colors": [], "date": datetime.now().isoformat(timespec="seconds")}
    if not gpkg_path or not os.path.exists(gpkg_path):
        report.update(status="skipped", message="The workspace has no GeoPackage yet.")
        return report
    store = WorkspaceDatabaseStore(gpkg_path, timeout=timeout)
    meta = store.meta()
    if not meta.get(META_DATABASE_VERSION):
        report["status"] = "not_migrated"
        return report
    if meta.get(META_FAULT_COLORS_MIGRATED):
        report["status"] = "already_migrated"
        return report
    try:
        connection = store.connect_for_write()
    except DatabaseLockedError as exc:
        report.update(status="locked", message=f"The fault colours were not stored: the GeoPackage is locked ({exc}).")
        return report
    except Exception as exc:  # noqa: BLE001 - reported, never raised
        report.update(status="failed", message=f"The fault colours were not stored: {exc}")
        return report
    try:
        if _read_meta_safe(connection).get(META_FAULT_COLORS_MIGRATED):
            connection.execute("ROLLBACK")
            report["status"] = "already_migrated"
            return report
        database = store.load(connection)
        assigned = fault_colors_for_migration(database, fault_symbology, read_fault_line_kinematics(connection))
        names = {element.uid: element.name for element in database.faults()}
        database.element_colors = dict(database.element_colors or {})
        for uid, (color, _source) in assigned.items():
            database.element_colors[uid] = color
        store.save(database, connection=connection, meta={META_FAULT_COLORS_MIGRATED: report["date"]})
        connection.execute("COMMIT")
        report["status"] = "migrated"
        report["colors"] = [{"fault": names.get(uid, uid), "uid": uid, "color": color, "source": source}
                            for uid, (color, source) in assigned.items()]
        report["message"] = f"Fault colours stored in the database: {len(assigned)} fault(s)."
        return report
    except Exception as exc:  # noqa: BLE001 - reported, never raised
        try:
            connection.execute("ROLLBACK")
        except Exception:  # noqa: BLE001
            pass
        report.update(status="failed", message=f"The fault colours were not stored (rolled back): {exc}",
                      traceback=traceback.format_exc())
        return report
    finally:
        connection.close()
