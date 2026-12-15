# -*- coding: utf-8 -*-
"""The geological database of the workspace in TectoniQ-Lite.

TectoniQ-Lite reads and writes the same database as TectoniQ-3D: the ``gm_*`` tables of
``geosection_data.gpkg`` (``workspace/database.py``, shared code).  Horizons, units and
faults are defined only there; every digitized line stores the UID of its object in
``ObjectUID`` (generic lines, type L, have none).  ``workspace_config.json`` keeps the
derived ``strat_scheme``/``units_scheme`` rows only for older copies of the plugins.

The functions at the top have no QGIS import and follow TectoniQ-3D
``workspace/stratigraphy.py``; :class:`WorkspaceGeologyMixin` is the dock side.
"""
from __future__ import annotations

import json
import os
import traceback

from . import database as db

LOG_TAG = "TectoniQ-Lite"
OBJECT_UID_FIELD = "ObjectUID"
# Line layers of the dock that carry ObjectUID: dock attribute, feature type, UID field.
LINKED_LINE_LAYERS = (
    ("layer_horizons_map", "H", "FeatureUID"),
    ("layer_horizons_section", "H", "FeatureUID"),
    ("layer_faults_map", "F", "FeatureUID"),
    ("layer_faults_section", "F", "FeatureUID"),
)
# Tables written by TectoniQ-3D that also link to database objects: TectoniQ-Lite does not
# show them, but a rename rewrites the dip names and a removal is refused while they link.
# table name, feature type, UID field.
LINKED_EXTRA_TABLES = (
    ("dip", "D", "DipUID"),
    ("well_intervals", "W", "IntervalUID"),
)
KINEMATICS_OPTIONS = db.KINEMATICS_OPTIONS


def parse_velocity(value):
    """Unit velocity/gradient cell value as float, or ``None`` when blank/invalid."""
    text = str(value if value is not None else "").strip().replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def velocity_text(value):
    number = parse_velocity(value)
    return "" if number is None else f"{number:g}"


def add_fault_to_schema(schema, name, *, is_active=True, parent_uid=None):
    """Add a fault as TectoniQ-3D does: its own FAULT group, an element, its unit. Return the element UID."""
    order = max([int(group.stack_order or 0) for group in schema.groups] or [-1]) + 1
    group_names = {db.name_key(group.name) for group in schema.groups}
    group_name, suffix = f"{name}_series", 2
    while db.name_key(group_name) in group_names:
        group_name, suffix = f"{name}_series_{suffix}", suffix + 1
    group = db.ModelGroup(name=group_name, geological_type="fault", stack_order=order,
                          gempy_relation="FAULT", is_fault=True, is_active=is_active)
    element = db.ModelElement(name=name, group_uid=group.uid, role="fault_surface", is_active=is_active,
                              is_main=parent_uid is None, parent_element_uid=parent_uid)
    schema.groups.append(group)
    schema.elements.append(element)
    schema.units.append(db.ModelUnit(name=name, group_uid=group.uid, element_uid=element.uid))
    return element.uid


def _name(value):
    return " ".join(str(value or "").strip().split())


def rename_values(feature_type, names, attrs, old_name, new_name):
    """New values of the name fields of one linked feature (as TectoniQ-3D ``_rename_values``)."""
    old_key = _name(old_name).casefold()
    changes = {}

    def is_old(field):
        return field in names and _name(attrs.get(field)).casefold() == old_key

    if feature_type == "H":
        if "Horizon" in names:
            changes["Horizon"] = new_name
        if is_old("Name"):
            changes["Name"] = new_name
    elif feature_type == "F":
        if "Name" in names:
            changes["Name"] = new_name
        if is_old("Horizon"):
            changes["Horizon"] = new_name
    elif feature_type == "D":  # dips: the name field is Formation, or Horizon when Formation is empty
        if is_old("Formation"):
            changes["Formation"] = new_name
        elif "Formation" in names and not _name(attrs.get("Formation")) and is_old("Horizon"):
            changes["Horizon"] = new_name
        elif "Formation" in names:
            changes["Formation"] = new_name
        if is_old("Name"):
            changes["Name"] = new_name
    return {field: value for field, value in changes.items() if _name(attrs.get(field)) != _name(value)}


def fault_entries(database):
    """``(uid, name, level)`` of every fault, each master followed by its secondary faults."""
    if database is None:
        return []
    faults = [item for item in database.faults() if _name(item.name)]
    uids = {item.uid for item in faults}
    tops = [item for item in faults if not item.parent_element_uid or item.parent_element_uid not in uids]
    entries, placed = [], set()
    for top in tops:
        entries.append((top.uid, _name(top.name), 0))
        placed.add(top.uid)
        for child in faults:
            if child.parent_element_uid == top.uid and child.uid not in placed:
                entries.append((child.uid, _name(child.name), 1))
                placed.add(child.uid)
    for item in faults:
        if item.uid not in placed:
            entries.append((item.uid, _name(item.name), 1))
    return entries


def _log(text, level="warning"):
    try:
        from qgis.core import Qgis, QgsMessageLog

        qgis_level = {"info": Qgis.Info, "warning": Qgis.Warning, "critical": Qgis.Critical}.get(level, Qgis.Warning)
        QgsMessageLog.logMessage(str(text), LOG_TAG, qgis_level)
    except Exception:
        pass


def lite_version_label():
    version = db.plugin_version()
    return f"TectoniQ-Lite {version}" if version else "TectoniQ-Lite"


class WorkspaceGeologyMixin:
    """Loaded copy of the database, migration at open, Define Database, line renames."""

    # ---- state ------------------------------------------------------------------------
    def _reset_workspace_database_state(self):
        self._workspace_database = None
        self._workspace_database_state = "unknown"  # not_migrated | migrated | unreadable | unknown
        self._workspace_database_writable = False
        self._workspace_database_saved_signature = ""
        self._fault_colors_in_database = False

    def _workspace_database_store(self):
        return db.WorkspaceDatabaseStore(self._workspace_gpkg_path())

    def workspace_database(self):
        """The loaded copy of the database (an empty one when no workspace is open)."""
        database = getattr(self, "_workspace_database", None)
        return database if database is not None else db.WorkspaceDatabase()

    def _set_workspace_database(self, database):
        self._workspace_database = database

    def _read_workspace_database(self):
        """The stored definition of a migrated workspace, or None (sets the database state)."""
        gpkg_path = self._workspace_gpkg_path()
        self._workspace_database_state = "not_migrated"
        if not gpkg_path or not os.path.exists(gpkg_path):
            return None
        store = self._workspace_database_store()
        if not store.is_migrated():
            return None
        try:
            stored = store.load()
        except Exception as exc:
            self._workspace_database_state = "unreadable"
            _log(f"The geological database of {gpkg_path} could not be read: {exc}\n{traceback.format_exc()}")
            self.iface.messageBar().pushMessage(
                "Workspace", "The geological database could not be read: it will not be written in this session. "
                + str(exc), level=1)
            return None
        self._workspace_database_state = "migrated"
        self._workspace_database_writable = True
        self._workspace_database = stored
        self._workspace_database_saved_signature = stored.signature()
        return stored

    def _layers_with_unsaved_edits(self):
        names = []
        for attr, _feature_type, _uid_field in LINKED_LINE_LAYERS:
            layer = getattr(self, attr, None)
            try:
                if layer is not None and layer.isValid() and layer.isEditable() and layer.isModified():
                    names.append(layer.name())
            except RuntimeError:
                continue
        return names

    def _reload_line_layers(self):
        """Let the open line layers see values written with sqlite (migration)."""
        for attr, _feature_type, _uid_field in LINKED_LINE_LAYERS:
            layer = getattr(self, attr, None)
            try:
                if layer is None or not layer.isValid() or layer.isEditable():
                    continue
                layer.dataProvider().reloadData()
                layer.updateFields()
                layer.triggerRepaint()
            except RuntimeError:
                continue

    def open_workspace_database(self, config, config_file):
        """Load the database of the open workspace; migrate it first when it has none (once).

        ``config`` is the parsed ``workspace_config.json`` (an empty dict for a new workspace).
        Never raises.  Afterwards ``_workspace_database`` is the loaded copy: the stored
        database, or (not migrated, locked, unreadable) one composed in memory from the
        configuration, which is then not written.
        """
        self._reset_workspace_database_state()
        config = config if isinstance(config, dict) else {}
        try:
            stored = self._read_workspace_database()
            if stored is None and self._workspace_database_state == "not_migrated":
                self._run_workspace_database_migration(config_file, config)
                stored = self._read_workspace_database()
            if stored is None:
                self._workspace_database = self._database_from_config(config)
            fault_symbology = config.get("fault_symbology") if isinstance(config.get("fault_symbology"), dict) else {}
            self._legacy_fault_symbology = dict(fault_symbology or {})
            self._run_fault_color_migration(self._legacy_fault_symbology)
        except Exception:
            _log(f"The geological database was not opened: {traceback.format_exc()}")
            self._workspace_database = self._database_from_config(config)
            self._workspace_database_writable = False

    def _database_from_config(self, config):
        """In-memory definition from the configuration rows (a workspace that is not migrated)."""
        try:
            schema = config.get("geological_model_schema") or {}
            strat = list(config.get("strat_scheme") or [])
            units = list(config.get("units_scheme") or [])
            if not schema and units:
                from .model_schema import schema_from_legacy

                schema = schema_from_legacy(units, config.get("gempy_stratigraphic_schema") or {}).to_dict()
            database, _h, _u = db.compose_database(schema, strat, units)
            return db.canonical_database(database)
        except Exception:
            _log(f"The configuration rows could not be read as a database: {traceback.format_exc()}")
            return db.WorkspaceDatabase()

    def _run_workspace_database_migration(self, config_file, config):
        """Migrate the workspace to the database once (the TectoniQ-3D DB-01 migration); never raises."""
        from .database_migration import format_report, migrate_workspace_database

        unsaved = self._layers_with_unsaved_edits()
        if unsaved:
            text = ("The geological database was not created: these layers have unsaved edits: "
                    + ", ".join(unsaved) + ". Save them and open the workspace again.")
            _log(text)
            self.iface.messageBar().pushMessage("Workspace", text, level=1)
            return None
        try:
            report = migrate_workspace_database(
                self._workspace_gpkg_path(),
                config_path=config_file if config_file and os.path.exists(config_file) else "",
                schema_payload=dict(config.get("geological_model_schema") or {}),
                strat_scheme=list(config.get("strat_scheme") or []),
                units_scheme=list(config.get("units_scheme") or []),
                legacy_schema=dict(config.get("gempy_stratigraphic_schema") or {}),
                plugin_version=lite_version_label(),
            )
        except Exception as exc:
            report = {"status": "failed", "message": f"The database migration failed: {exc}",
                      "traceback": traceback.format_exc()}
        status = report.get("status")
        text = format_report(report).replace("TectoniQ 3D - geological database migration",
                                             "TectoniQ-Lite - geological database migration")
        if status == "migrated":
            self._reload_line_layers()
            _log(text, level="info")
            had_content = bool(config.get("strat_scheme") or config.get("units_scheme") or config.get("sections"))
            if had_content:
                try:
                    with open(os.path.join(self.workspace_path, "database_migration_report.txt"), "w",
                              encoding="utf-8") as handle:
                        handle.write(text + "\n")
                except OSError as exc:
                    _log(f"The database migration report was not written: {exc}")
                self._pending_database_report = text
                self.iface.messageBar().pushMessage(
                    "Workspace", "The workspace was migrated to the geological database shared with TectoniQ-3D "
                    "(report in database_migration_report.txt).", level=0)
        elif status in ("locked", "failed"):
            _log(text + ("\n" + report["traceback"] if report.get("traceback") else ""))
            self.iface.messageBar().pushMessage("Workspace", str(report.get("message") or text), level=1)
        return report

    def _run_fault_color_migration(self, fault_symbology):
        """Give every fault a colour once (the TectoniQ-3D DB-02b step); in memory only when not writable."""
        from .database_migration import fault_colors_for_migration, migrate_fault_colors

        if getattr(self, "_workspace_database_writable", False):
            report = migrate_fault_colors(self._workspace_gpkg_path(), fault_symbology)
            if report.get("status") == "migrated":
                stored = self._read_workspace_database()
                if stored is not None:
                    _log(report.get("message", ""), level="info")
            elif report.get("status") in ("locked", "failed"):
                _log(str(report.get("message") or report))
            if report.get("status") in ("migrated", "already_migrated"):
                self._fault_colors_in_database = True
                return
        database = getattr(self, "_workspace_database", None)
        if database is None:
            return
        try:
            assigned = fault_colors_for_migration(database, fault_symbology, ({}, {}))
        except Exception:
            _log(f"Fault colours could not be computed: {traceback.format_exc()}")
            return
        if assigned:
            database.element_colors = dict(database.element_colors or {})
            database.element_colors.update({uid: color for uid, (color, _source) in assigned.items()})
            database.__dict__.pop("_fault_colors", None)

    def show_pending_database_report(self):
        text = getattr(self, "_pending_database_report", None)
        self._pending_database_report = None
        if not text:
            return
        try:
            from ..ui.database_dialog import show_report

            show_report(self, "Geological database", text)
        except Exception:
            _log(traceback.format_exc())

    def database_config_keys(self, config):
        """Keys TectoniQ-3D writes to the configuration of a migrated workspace."""
        keys = {"database_version": db.DATABASE_VERSION}
        if not str(config.get("min_plugin_version") or "").strip():
            keys["min_plugin_version"] = lite_version_label()
        return keys

    # ---- answers for digitizing and drawing ----------------------------------------------
    def horizon_scheme_rows(self):
        return self.workspace_database().horizon_rows()

    def unit_scheme_rows(self):
        return self.workspace_database().unit_rows()

    def horizon_style(self, name_or_uid):
        database = self.workspace_database()
        for item in database.horizons:
            if item.uid == name_or_uid:
                return {"name": item.name, "color": item.color, "width": float(item.width)}
        return database.horizon_style(name_or_uid)

    def feature_object_uid(self, feature):
        if feature is None or feature.fields().indexFromName(OBJECT_UID_FIELD) < 0:
            return ""
        return str(feature[OBJECT_UID_FIELD] or "").strip()

    def horizon_display_style(self, feature):
        """``(colour, width)`` of a horizon line: its horizon by ObjectUID, else by name; grey otherwise."""
        style = None
        uid = self.feature_object_uid(feature)
        if uid:
            style = self.horizon_style(uid)
        if style is None:
            names = feature.fields().names()
            for field in ("Horizon", "Name"):
                if field in names and _name(feature[field]):
                    style = self.horizon_style(_name(feature[field]))
                    if style:
                        break
        if style is None:
            return db.FAULT_FALLBACK_COLOR, 1.5
        return str(style.get("color") or db.DEFAULT_HORIZON_COLOR), float(style.get("width") or 2.0)

    def fault_display_color(self, feature_or_uid):
        """Colour of a fault line or fault: by ObjectUID, then by name, then a neutral grey."""
        database = self.workspace_database()
        color = ""
        if isinstance(feature_or_uid, str) or feature_or_uid is None:
            color = database.fault_color(feature_or_uid)
        else:
            fields = feature_or_uid.fields()
            for field_name in (OBJECT_UID_FIELD, "Name", "Horizon"):
                index = fields.indexFromName(field_name)
                if index >= 0:
                    color = database.fault_color(str(feature_or_uid.attribute(index) or "").strip())
                    if color:
                        break
        return color or db.FAULT_FALLBACK_COLOR

    def fault_kinematics(self, uid):
        """Default kinematics of a fault ("undefined" when none is set), as TectoniQ-3D writes it on new lines."""
        value = _name((self.workspace_database().element_kinematics or {}).get(str(uid or "")) or "")
        return value or "undefined"

    # ---- lines linked to an object ----------------------------------------------------------
    def _workspace_table_layer(self, table_name):
        """A layer on a table of the workspace GeoPackage: the loaded one, else a new one; None if absent."""
        from qgis.core import QgsProject, QgsVectorLayer

        gpkg_path = self._workspace_gpkg_path()
        if not gpkg_path or not os.path.exists(gpkg_path):
            return None
        norm = os.path.normcase(os.path.normpath(gpkg_path))
        needle = f"layername={table_name}".casefold()
        for layer in QgsProject.instance().mapLayers().values():
            if not isinstance(layer, QgsVectorLayer):
                continue
            source = layer.source() or ""
            if os.path.normcase(os.path.normpath(source.split("|", 1)[0])) != norm:
                continue
            if source.casefold().endswith(needle) or f"|{needle}|" in source.casefold():
                return layer
        import sqlite3
        from pathlib import Path

        try:  # a missing table must not be created by OGR: check first
            connection = sqlite3.connect(Path(gpkg_path).resolve().as_uri() + "?mode=ro", uri=True, timeout=1.0)
            try:
                present = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND lower(name) = lower(?)",
                    (table_name,)).fetchone()
            finally:
                connection.close()
        except sqlite3.Error:
            present = None
        if not present:
            return None
        layer =QgsVectorLayer(f"{gpkg_path}|layername={table_name}", table_name, "ogr")
        if not layer.isValid():
            return None
        cache = self.__dict__.setdefault("_extra_table_layers", {})
        cache[table_name] = layer  # keep a reference while it is in use
        return layer

    def _database_linked_layers(self):
        layers = [(getattr(self, attr, None), feature_type, uid_field)
                  for attr, feature_type, uid_field in LINKED_LINE_LAYERS]
        for table_name, feature_type, uid_field in LINKED_EXTRA_TABLES:
            layers.append((self._workspace_table_layer(table_name), feature_type, uid_field))
        return layers

    @staticmethod
    def _uid_request(object_uid, field_names, fields):
        from qgis.core import QgsFeatureRequest

        text = str(object_uid).replace("'", "''")
        request = QgsFeatureRequest().setFilterExpression(f"\"{OBJECT_UID_FIELD}\" = '{text}'")
        request.setFlags(QgsFeatureRequest.NoGeometry)
        request.setSubsetOfAttributes(list(field_names), fields)
        return request

    def database_linked_features(self, object_uid):
        """``{feature_type: [feature UID, ...]}`` of the lines, dips and well intervals linked to ``object_uid``."""
        result = {}
        object_uid = str(object_uid or "")
        if not object_uid:
            return result
        for layer, feature_type, uid_field in self._database_linked_layers():
            try:
                if layer is None or not layer.isValid():
                    continue
                names = layer.fields().names()
            except RuntimeError:
                continue
            if OBJECT_UID_FIELD not in names:
                continue
            fields = [OBJECT_UID_FIELD] + ([uid_field] if uid_field in names else [])
            bucket = result.setdefault(feature_type, [])
            for feature in layer.getFeatures(self._uid_request(object_uid, fields, layer.fields())):
                uid = str(feature[uid_field] or "") if uid_field in names else ""
                uid = uid or f"fid:{layer.id()}:{feature.id()}"
                if uid not in bucket:
                    bucket.append(uid)
            if not bucket:
                result.pop(feature_type, None)
        return result

    def rename_database_object_lines(self, object_uid, old_name, new_name):
        """Rewrite Name/Horizon (dips: the name field) of the features linked to ``object_uid``."""
        new_name = _name(new_name)
        if not object_uid or not new_name:
            return {}
        plan = []
        for layer, feature_type, _uid_field in self._database_linked_layers():
            if feature_type not in ("H", "F", "D"):
                continue  # well intervals follow their unit in TectoniQ-3D (sync at its next database change)
            try:
                if layer is None or not layer.isValid():
                    continue
                names = layer.fields().names()
            except RuntimeError:
                continue
            if OBJECT_UID_FIELD not in names:
                continue
            fields = [field for field in ("Name", "Horizon", "Formation") if field in names]
            edits = []
            for feature in layer.getFeatures(self._uid_request(object_uid, fields + [OBJECT_UID_FIELD], layer.fields())):
                changes = rename_values(feature_type, names, {field: feature[field] for field in fields},
                                        old_name, new_name)
                if changes:
                    edits.append((feature.id(), changes))
            if not edits:
                continue
            if layer.isEditable():
                raise RuntimeError(f"The layer '{layer.name()}' is in edit mode: save or discard its edits first. "
                                   "No line was renamed.")
            plan.append((layer, edits))
        done = {}
        for layer, edits in plan:
            if not layer.startEditing():
                raise RuntimeError(f"The layer '{layer.name()}' could not be edited.")
            ok = True
            for fid, changes in edits:
                for field, value in changes.items():
                    ok = layer.changeAttributeValue(fid, layer.fields().indexFromName(field), value) and ok
            if not ok or not layer.commitChanges():
                errors = "; ".join(layer.commitErrors())
                layer.rollBack()
                raise RuntimeError(f"The lines of '{layer.name()}' were not renamed. {errors}".strip())
            done[layer.name()] = len(edits)
        return done

    # ---- Define Database --------------------------------------------------------------------
    def open_define_database_dialog(self):
        if not getattr(self, "workspace_path", ""):
            self.iface.messageBar().pushMessage("Database", "Open or create a workspace first.", level=1)
            return
        from ..ui.database_dialog import DefineDatabaseDialog

        dialog = DefineDatabaseDialog(
            self.workspace_database(), parent=self,
            writable=bool(getattr(self, "_workspace_database_writable", False)),
            apply_handler=self.apply_define_database,
            feature_lookup=self.database_linked_features,
        )
        self._define_database_dialog = dialog
        dialog.exec_()
        self._define_database_dialog = None

    def apply_define_database(self, database, renames=None):
        """Save the definition (one transaction), rename linked lines, refresh. Returns "" or an error."""
        if not getattr(self, "_workspace_database_writable", False):
            return ("The geological database of this workspace cannot be written in this session "
                    "(not migrated, unreadable or locked). Nothing was saved.")
        try:
            stored = self._workspace_database_store().save(
                database, meta={db.META_PLUGIN_VERSION: lite_version_label()})
        except Exception as exc:
            _log(f"The geological database was not saved: {exc}\n{traceback.format_exc()}")
            return f"The database was not saved: {exc}"
        self._workspace_database = stored
        self._workspace_database_saved_signature = stored.signature()
        messages = []
        for object_uid, old_name, new_name in renames or []:
            try:
                self.rename_database_object_lines(object_uid, old_name, new_name)
            except Exception as exc:
                messages.append(str(exc))
        self.on_database_changed()
        self._write_derived_config_rows()
        if messages:
            return "The database was saved, but some lines were not renamed: " + " ".join(messages)
        return ""

    def _write_derived_config_rows(self):
        """Keep ``strat_scheme``/``units_scheme`` of the configuration in step (for older plugin copies)."""
        path = self._workspace_config_path() if getattr(self, "workspace_path", "") else ""
        if not path or not os.path.exists(path):
            return
        try:
            with open(path, "r", encoding="utf-8") as handle:
                config = json.load(handle)
            if not isinstance(config, dict):
                return
            config["strat_scheme"] = self.horizon_scheme_rows()
            config["units_scheme"] = self.unit_scheme_rows()
            from .storage import write_json_atomic

            write_json_atomic(path, config)
        except Exception as exc:
            _log(f"The configuration rows were not updated after Apply: {exc}")

    def on_database_changed(self):
        """Refresh what shows the database: lists, summary, section drawing, map styles."""
        for name in ("update_horizon_combos", "refresh_dip_object_combo", "update_database_summary",
                     "render_existing_features", "update_3d_map_style"):
            method = getattr(self, name, None)
            if callable(method):
                try:
                    method()
                except Exception:
                    _log(f"Refresh after a database change failed ({name}): {traceback.format_exc()}")

    # ---- the Workspace tab summary and the Digitize lists -----------------------------------
    def update_database_summary(self):
        label = getattr(self, "lbl_database_summary", None)
        button = getattr(self, "btn_define_database", None)
        has_workspace = bool(getattr(self, "workspace_path", ""))
        if button is not None:
            button.setEnabled(has_workspace)
        if label is None:
            return
        if not has_workspace:
            label.setText("No workspace open.")
            return
        database = self.workspace_database()
        faults = database.faults()
        masters = len([item for item in faults if not item.parent_element_uid])
        text = (f"{len(database.horizons)} horizon(s), {len(database.units)} unit(s), "
                f"{len(faults)} fault(s) in {masters} fault system(s).")
        if not getattr(self, "_workspace_database_writable", False):
            text += " Read only in this session (not migrated, unreadable or locked)."
        label.setText(text)

    def update_horizon_combos(self):
        """Fill the horizon and fault lists of the Digitize tab from the database (UID as item data)."""
        from PyQt5.QtCore import Qt

        database = self.workspace_database()
        combo = getattr(self, "combo_horizon", None)
        if combo is not None:
            current = combo.currentData(Qt.UserRole)
            combo.blockSignals(True)
            combo.clear()
            for item in database.horizons:
                if _name(item.name):
                    combo.addItem(_name(item.name), item.uid)
            index = combo.findData(current, Qt.UserRole) if current else -1
            combo.setCurrentIndex(index if index >= 0 else (0 if combo.count() else -1))
            combo.blockSignals(False)
        combo = getattr(self, "combo_fault", None)
        if combo is not None:
            current = combo.currentData(Qt.UserRole)
            combo.blockSignals(True)
            combo.clear()
            for uid, name, level in fault_entries(database):
                combo.addItem(("    " if level else "") + name, uid)
            index = combo.findData(current, Qt.UserRole) if current else -1
            combo.setCurrentIndex(index if index >= 0 else (0 if combo.count() else -1))
            combo.blockSignals(False)
        self.update_fault_kinematics_label()

    def update_fault_kinematics_label(self, *_args):
        label = getattr(self, "lbl_fault_kinematics", None)
        if label is None:
            return
        uid = self.selected_line_object("F")[0]
        label.setText(self.fault_kinematics(uid) if uid else "-")

    def selected_line_feature_type(self):
        if getattr(self, "radio_fault", None) is not None and self.radio_fault.isChecked():
            return "F"
        if getattr(self, "radio_horizon", None) is not None and self.radio_horizon.isChecked():
            return "H"
        return "L"

    def selected_line_object(self, feature_type=None):
        """``(uid, name)`` of the horizon or fault chosen for a new line; ``("", "")`` for a generic line."""
        from PyQt5.QtCore import Qt

        feature_type = feature_type or self.selected_line_feature_type()
        combo = {"H": getattr(self, "combo_horizon", None), "F": getattr(self, "combo_fault", None)}.get(feature_type)
        if combo is None or combo.currentIndex() < 0:
            return "", ""
        uid = str(combo.currentData(Qt.UserRole) or "")
        if not uid:
            return "", ""
        database = self.workspace_database()
        if feature_type == "H":
            name = next((_name(item.name) for item in database.horizons if item.uid == uid), "")
        else:
            name = next((_name(item.name) for item in database.faults() if item.uid == uid), "")
        return (uid, name) if name else ("", "")

    @staticmethod
    def line_name_attributes(feature_type, object_uid, object_name):
        """ObjectUID, Name and Horizon of a new line (a generic line: all empty), as TectoniQ-3D writes them."""
        feature_type = str(feature_type or "").strip().upper()
        if feature_type == "L" or not object_uid:
            return {OBJECT_UID_FIELD: "", "Name": "", "Horizon": ""}
        return {OBJECT_UID_FIELD: object_uid, "Name": object_name,
                "Horizon": object_name if feature_type == "H" else ""}

    def apply_map_layer_object_defaults(self, *_args):
        """Lines drawn with the QGIS tools on horizons_map/faults_map get the object chosen in the Digitize tab."""
        from qgis.core import QgsDefaultValue

        for feature_type, attr in (("H", "layer_horizons_map"), ("F", "layer_faults_map")):
            layer = getattr(self, attr, None)
            try:
                if layer is None or not layer.isValid():
                    continue
            except RuntimeError:
                continue
            self._configure_digitized_map_layer_defaults(layer, feature_type)
            uid, name = self.selected_line_object(feature_type)
            if not uid:
                continue
            values = self.line_name_attributes(feature_type, uid, name)
            if feature_type == "F":
                values["Kinematics"] = self.fault_kinematics(uid)
            for field_name, value in values.items():
                index = layer.fields().indexFromName(field_name)
                if index >= 0:
                    layer.setDefaultValueDefinition(index, QgsDefaultValue(self._expr_literal(value)))

    # ---- map styles (as TectoniQ-3D DB-02b) -------------------------------------------------
    def update_3d_map_style(self):
        """One rule per fault (by ObjectUID, unlinked lines by name) and per horizon on the QGIS map.

        As TectoniQ-3D (DB-02b).  A renderer is installed only when its content changed, so a
        redraw of the section does not rebuild the map legend.
        """
        from qgis.core import QgsLineSymbol, QgsRuleBasedRenderer

        fault_width = str(self.get_map_display_width(self.spin_fault_width.value()))
        database = self.workspace_database()
        layer = getattr(self, "layer_faults_map", None)
        if layer is not None and layer.isValid():
            has_uid = layer.fields().indexFromName(OBJECT_UID_FIELD) >= 0
            entries = tuple((uid, name, self.fault_display_color(uid))
                            for uid, name, _level in sorted(fault_entries(database), key=lambda e: e[1].casefold()))

            def build_faults():
                root = QgsRuleBasedRenderer.Rule(None)
                for uid, name, color in entries:
                    rule = QgsRuleBasedRenderer.Rule(QgsLineSymbol.createSimple(
                        {"line_color": color, "line_width": fault_width}))
                    literal = self._expr_literal(name)
                    if has_uid:
                        rule.setFilterExpression(
                            f"\"Type\" = 'F' AND (\"ObjectUID\" = {self._expr_literal(uid)} OR "
                            f"(coalesce(\"ObjectUID\", '') = '' AND \"Name\" = {literal}))")
                    else:
                        rule.setFilterExpression(f"\"Type\" = 'F' AND \"Name\" = {literal}")
                    rule.setLabel(f"Fault - {name}")
                    root.appendChild(rule)
                fallback = QgsRuleBasedRenderer.Rule(QgsLineSymbol.createSimple(
                    {"line_color": db.FAULT_FALLBACK_COLOR, "line_width": fault_width, "line_style": "dash"}))
                fallback.setIsElse(True)
                fallback.setLabel("Fault - not in the database")
                root.appendChild(fallback)
                return root

            self._install_rule_renderer(layer, ("faults", entries, fault_width, has_uid), build_faults)
        layer = getattr(self, "layer_horizons_map", None)
        if layer is not None and layer.isValid():
            entries = tuple(
                (name, str(row.get("color") or db.DEFAULT_HORIZON_COLOR),
                 str(self.get_map_display_width(float(row.get("width") or 2.0))))
                for row in database.horizon_rows() for name in [_name(row.get("name"))] if name)

            def build_horizons():
                root = QgsRuleBasedRenderer.Rule(None)
                for name, color, width in entries:
                    rule = QgsRuleBasedRenderer.Rule(QgsLineSymbol.createSimple(
                        {"line_color": color, "line_width": width}))
                    rule.setFilterExpression(f"\"Horizon\" = {self._expr_literal(name)}")
                    rule.setLabel(f"Horizon - {name}")
                    root.appendChild(rule)
                fallback = QgsRuleBasedRenderer.Rule(QgsLineSymbol.createSimple(
                    {"line_color": db.FAULT_FALLBACK_COLOR, "line_width": "0.6", "line_style": "dot"}))
                fallback.setIsElse(True)
                fallback.setLabel("Generic line / not in the database")
                root.appendChild(fallback)
                return root

            self._install_rule_renderer(layer, ("horizons", entries), build_horizons)

    def _install_rule_renderer(self, layer, signature, build_root_rule):
        from qgis.core import QgsRuleBasedRenderer

        cache = self.__dict__.setdefault("_map_style_signatures", {})
        if cache.get(layer.id()) == signature and isinstance(layer.renderer(), QgsRuleBasedRenderer):
            return False
        layer.setRenderer(QgsRuleBasedRenderer(build_root_rule()))
        layer.triggerRepaint()
        try:
            self.iface.layerTreeView().refreshLayerSymbology(layer.id())
        except Exception:
            pass
        cache[layer.id()] = signature
        return True
