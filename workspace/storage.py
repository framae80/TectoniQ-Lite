# -*- coding: utf-8 -*-
import json
import os

from PyQt5.QtCore import QVariant
from PyQt5.QtWidgets import QDialog, QFileDialog
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransformContext,
    QgsDefaultValue,
    QgsField,
    QgsFields,
    QgsProject,
    QgsVectorFileWriter,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.gui import QgsProjectionSelectionDialog


# Positional uncertainty fields of TectoniQ-3D (workspace/uncertainty.py UNCERTAINTY_FIELDS):
# the line layers carry them so both plugins create the same table schema.
UNCERTAINTY_FIELD_DEFS = (
    ("SigmaZ", QVariant.Double),
    ("SigmaXY", QVariant.Double),
    ("SigmaZUnit", QVariant.String),
)
# Keys of workspace_config.json that TectoniQ-Lite writes; every other key (written by
# TectoniQ-3D: GemPy, 3D view, object visibility, time-depth, ...) is kept as it is.
LITE_CONFIG_KEYS = ("schema_version", "strat_scheme", "units_scheme", "fault_symbology", "sections",
                    "workspace_view", "workspace_crs_authid", "object_visibility")


SECTION_ASSET_KEYS = ("image_path", "segy_preview_path", "source_path", "segy_path")


def write_json_atomic(path, data, indent=4):
    """Write JSON without ever leaving a truncated file (as TectoniQ-3D): temp file, .bak, replace."""
    import shutil

    text = json.dumps(data, indent=indent)
    tmp_path = path + ".tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    json.load(handle)
                shutil.copy2(path, path + ".bak")
            except (OSError, ValueError):
                pass
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


class WorkspaceMixin:
    def set_workspace(self):
        path = QFileDialog.getExistingDirectory(self, "Select Workspace Directory")
        if not path:
            return

        self.stop_all_editing_modes()
        is_existing_workspace = self._workspace_has_saved_data(path)
        self.workspace_path = path
        self.workspace_sections = {}
        self.section_configs = {}
        self.selected_feat_ids = []
        self.lbl_ws_path.setFullText(path)
        for folder in ["shp", "raster", "symbol"]:
            os.makedirs(os.path.join(path, folder), exist_ok=True)

        if is_existing_workspace:
            self._set_workspace_crs(self._detect_workspace_crs(path))
        else:
            selected_crs = self._select_crs_dialog(
                self._project_crs_or_default(),
                "Select CRS for the new workspace",
            )
            if selected_crs is None:
                self.workspace_path = ""
                self.lbl_ws_path.setFullText("No workspace selected")
                self.update_workspace_crs_label()
                return
            self._set_workspace_crs(selected_crs)

        QgsProject.instance().setCrs(self._workspace_crs())
        self.init_workspace_layers()
        self.load_workspace_config()
        self.refresh_workspace_sections()

    def _workspace_name(self):
        if not self.workspace_path:
            return "Workspace"
        return os.path.basename(os.path.normpath(self.workspace_path)) or "Workspace"

    def _workspace_gpkg_path(self):
        if not self.workspace_path:
            return ""
        return os.path.join(self.workspace_path, "geosection_data.gpkg")

    def _workspace_config_path(self, path=None):
        base_path = path or self.workspace_path
        if not base_path:
            return ""
        return os.path.join(base_path, "workspace_config.json")

    def _workspace_crs(self):
        crs = QgsCoordinateReferenceSystem(str(getattr(self, "workspace_crs_authid", "") or "").strip())
        if crs.isValid():
            return crs
        if getattr(self, "layer_sections", None) and self.layer_sections.isValid() and self.layer_sections.crs().isValid():
            return self.layer_sections.crs()
        return self._project_crs_or_default()

    def _set_workspace_crs(self, crs):
        self.workspace_crs_authid = crs.authid() if crs and crs.isValid() else ""
        self.update_workspace_crs_label()

    def update_workspace_crs_label(self):
        if hasattr(self, "lbl_workspace_crs"):
            crs = self._workspace_crs()
            if crs and crs.isValid():
                self.lbl_workspace_crs.setText(f"CRS: {crs.authid()} - {crs.description()}")
            else:
                self.lbl_workspace_crs.setText("CRS: not set")

    def _select_crs_dialog(self, initial_crs=None, title="Select Workspace CRS"):
        dialog = QgsProjectionSelectionDialog(self)
        dialog.setWindowTitle(title)
        if initial_crs and initial_crs.isValid():
            dialog.setCrs(initial_crs)
        if dialog.exec_() != QDialog.Accepted:
            return None
        crs = dialog.crs()
        return crs if crs and crs.isValid() else None

    def _detect_workspace_crs(self, workspace_path=None):
        base_path = workspace_path or self.workspace_path
        if not base_path:
            return self._project_crs_or_default()

        gpkg_path = os.path.join(base_path, "geosection_data.gpkg")
        for layer_name in ("sections", "horizons_map", "faults_map"):
            layer = QgsVectorLayer(f"{gpkg_path}|layername={layer_name}", layer_name, "ogr")
            if layer.isValid() and layer.crs().isValid():
                return layer.crs()

        config_path = self._workspace_config_path(base_path)
        if config_path and os.path.exists(config_path):
            try:
                with open(config_path, "r", encoding="utf-8") as handle:
                    config = json.load(handle)
                authid = str(config.get("workspace_crs_authid", "")).strip()
                crs = QgsCoordinateReferenceSystem(authid)
                if crs.isValid():
                    return crs
            except Exception:
                pass

        return self._project_crs_or_default()

    def _workspace_has_saved_data(self, workspace_path=None):
        base_path = workspace_path or self.workspace_path
        if not base_path:
            return False
        return os.path.exists(self._workspace_config_path(base_path)) or os.path.exists(
            os.path.join(base_path, "geosection_data.gpkg")
        )

    def _section_storage_crs(self):
        return QgsCoordinateReferenceSystem("EPSG:3857")

    def _project_crs_or_default(self):
        crs = QgsProject.instance().crs()
        if crs and crs.isValid():
            return crs
        return QgsCoordinateReferenceSystem("EPSG:3857")

    def _build_fields(self, field_defs):
        fields = QgsFields()
        for name, field_type in field_defs:
            fields.append(QgsField(name, field_type))
        return fields

    def _expr_literal(self, value):
        text = str(value or "")
        return "'" + text.replace("'", "''") + "'"

    def _sections_field_defs(self):
        return [
            ("Section", QVariant.String),
            ("SectionUID", QVariant.String),
            ("SourcePath", QVariant.String),
            ("VerticalDomain", QVariant.String),
            ("PositiveDown", QVariant.Bool),
            ("SectionSource", QVariant.String),
            ("TraceLayer", QVariant.String),
            ("TraceIdField", QVariant.String),
            ("TraceIdValue", QVariant.String),
            ("TraceCRS", QVariant.String),
        ]

    def _digitized_field_defs(self):
        return [
            ("FeatureUID", QVariant.String),
            ("DataSource", QVariant.String),
            ("Section", QVariant.String),
            ("Type", QVariant.String),
            ("Kinematics", QVariant.String),
            ("Horizon", QVariant.String),
            ("Name", QVariant.String),
            ("Desc", QVariant.String),
            ("VerticalDomain", QVariant.String),
            ("PositiveDown", QVariant.Bool),
            ("SectionSource", QVariant.String),
            # Same schema as TectoniQ-3D (_digitized_field_defs): uncertainty and GemPy fields are
            # written empty by TectoniQ-Lite and used by TectoniQ-3D.
            *UNCERTAINTY_FIELD_DEFS,
            ("GemPyNugget", QVariant.Double),
            ("GemPyUse", QVariant.Bool),
            # UID of the horizon or fault of the geological database; empty for a generic line (type L).
            ("ObjectUID", QVariant.String),
        ]

    def _dip_field_defs(self):
        # Same schema as TectoniQ-3D (_dip_field_defs).
        return [
            ("DipUID", QVariant.String),
            ("Formation", QVariant.String),
            ("Horizon", QVariant.String),
            ("Strike", QVariant.Double),
            ("Azimuth", QVariant.Double),
            ("Dip", QVariant.Double),
            ("Polarity", QVariant.Double),
            ("G_x", QVariant.Double),
            ("G_y", QVariant.Double),
            ("G_z", QVariant.Double),
            ("Z", QVariant.Double),
            ("SigmaDip", QVariant.Double),
            ("SigmaAzimuth", QVariant.Double),
            ("GemPyNugget", QVariant.Double),
            ("Name", QVariant.String),
            ("Desc", QVariant.String),
            ("ObjectUID", QVariant.String),
            ("SectionUID", QVariant.String),
            ("SectionDist", QVariant.Double),
            ("SectionZ", QVariant.Double),
        ]

    def _workspace_layer_specs(self):
        map_crs = self._workspace_crs()
        section_crs = self._section_storage_crs()
        return [
            {"attr": "layer_sections", "name": "sections", "geom": QgsWkbTypes.LineString, "crs": map_crs, "fields": self._sections_field_defs(), "visible": True, "legend": True},
            {"attr": "layer_horizons_map", "name": "horizons_map", "geom": QgsWkbTypes.LineStringZ, "crs": map_crs, "fields": self._digitized_field_defs(), "visible": True, "legend": True},
            {"attr": "layer_horizons_section", "name": "horizons_section", "geom": QgsWkbTypes.LineString, "crs": section_crs, "fields": self._digitized_field_defs(), "visible": False, "legend": False},
            {"attr": "layer_faults_map", "name": "faults_map", "geom": QgsWkbTypes.LineStringZ, "crs": map_crs, "fields": self._digitized_field_defs(), "visible": True, "legend": True},
            {"attr": "layer_faults_section", "name": "faults_section", "geom": QgsWkbTypes.LineString, "crs": section_crs, "fields": self._digitized_field_defs(), "visible": False, "legend": False},
            {"attr": "layer_dip", "name": "dip", "geom": QgsWkbTypes.Point, "crs": map_crs, "fields": self._dip_field_defs(), "visible": True, "legend": True},
        ]

    def _find_workspace_group(self):
        root = QgsProject.instance().layerTreeRoot()
        group_name = self._workspace_name()
        group = root.findGroup(group_name)
        if group is None:
            group = root.addGroup(group_name)
        self.workspace_group = group
        return group

    def _layer_source_path(self, layer):
        source = layer.source() or ""
        return os.path.normcase(os.path.normpath(source.split("|", 1)[0])) if source else ""

    def _find_loaded_workspace_layer(self, layer_name):
        gpkg_path = self._workspace_gpkg_path()
        if not gpkg_path:
            return None
        gpkg_norm = os.path.normcase(os.path.normpath(gpkg_path))
        for layer in QgsProject.instance().mapLayers().values():
            if not isinstance(layer, QgsVectorLayer):
                continue
            if layer.name() != layer_name:
                continue
            if self._layer_source_path(layer) == gpkg_norm:
                return layer
        return None

    def _attach_layer_to_workspace_group(self, layer, visible=True, show_in_legend=True):
        group = self._find_workspace_group()
        project = QgsProject.instance()
        root = QgsProject.instance().layerTreeRoot()
        node = root.findLayer(layer.id())

        if not show_in_legend:
            if layer.id() not in project.mapLayers():
                project.addMapLayer(layer, False)
            elif node is not None and node.parent() is not None:
                node.parent().removeChildNode(node)
            return

        if layer.id() not in project.mapLayers():
            project.addMapLayer(layer, False)
            node = root.findLayer(layer.id())

        if node is not None and node.parent() != group:
            parent = node.parent()
            if parent is not None:
                parent.removeChildNode(node)
            node = None

        if node is None:
            node = group.addLayer(layer)

        if node is not None:
            node.setItemVisibilityChecked(bool(visible))

    def _reset_layer_edit_state(self, layer):
        """A workspace layer already in edit mode is left alone (never rolled back).

        Rolling back here threw away unsaved edits without asking, and rolling back while QGIS
        or a selection handler was using the edit buffer could crash QGIS (2026-12-04).
        """
        try:
            if layer and layer.isValid() and layer.isEditable() and layer.isModified():
                self.iface.messageBar().pushMessage(
                    "Workspace", f"The layer '{layer.name()}' has unsaved edits in QGIS: save or discard them "
                    "(Toggle Editing) before digitizing.", level=1)
        except RuntimeError:
            pass

    def track_layer_connection(self, signal, handler):
        """Remember a connection of a layer signal, so it is undone when the plugin unloads."""
        self.__dict__.setdefault("_layer_connections", []).append((signal, handler))

    def disconnect_layer_signals(self):
        """Undo every connection made to the workspace layers (plugin unload or reload)."""
        for signal, handler in self.__dict__.pop("_layer_connections", []):
            try:
                signal.disconnect(handler)
            except (TypeError, RuntimeError):
                pass
        for name in ("_bound_map_feature_handlers", "_bound_line_selection_handlers", "_objects_refresh_bound"):
            bound = self.__dict__.get(name)
            if isinstance(bound, dict):
                bound.clear()

    def stop_all_editing_modes(self):
        """Stop map editing (saved), dip picking and section digitizing before the layers change."""
        for name, args in (("stop_map_digitizing", (True,)), ("stop_pick_dip_on_map", ())):
            method = getattr(self, name, None)
            if callable(method):
                try:
                    method(*args)
                except Exception:
                    pass
        if getattr(self, "is_digitizing", False) and hasattr(self, "toggle_digitizer"):
            try:
                self.toggle_digitizer()
            except Exception:
                pass

    def ensure_field_names(self, layer, field_defs):
        if not layer or not layer.isValid():
            return
        existing = {field.name() for field in layer.fields()}
        missing = [QgsField(name, field_type) for name, field_type in field_defs if name not in existing]
        if not missing:
            return
        layer.dataProvider().addAttributes(missing)
        layer.updateFields()

    def _ensure_workspace_layer(self, spec):
        gpkg_path = self._workspace_gpkg_path()
        if not gpkg_path:
            return None

        layer = self._find_loaded_workspace_layer(spec["name"])
        if layer is None:
            layer = QgsVectorLayer(f"{gpkg_path}|layername={spec['name']}", spec["name"], "ogr")
            if not layer.isValid():
                fields = self._build_fields(spec["fields"])
                options = QgsVectorFileWriter.SaveVectorOptions()
                options.driverName = "GPKG"
                options.layerName = spec["name"]
                options.actionOnExistingFile = (
                    QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile
                    if not os.path.exists(gpkg_path)
                    else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
                )
                ctx = QgsCoordinateTransformContext()
                QgsVectorFileWriter.create(gpkg_path, fields, spec["geom"], spec["crs"], ctx, options)
                layer = QgsVectorLayer(f"{gpkg_path}|layername={spec['name']}", spec["name"], "ogr")

        if layer is None or not layer.isValid():
            return None

        self._reset_layer_edit_state(layer)
        self.ensure_field_names(layer, spec["fields"])
        self._attach_layer_to_workspace_group(layer, visible=spec["visible"], show_in_legend=spec.get("legend", True))
        return layer

    def _iter_digitized_map_layers(self):
        return [layer for layer in (getattr(self, "layer_horizons_map", None), getattr(self, "layer_faults_map", None)) if layer and layer.isValid()]

    def _iter_digitized_section_layers(self):
        return [layer for layer in (getattr(self, "layer_horizons_section", None), getattr(self, "layer_faults_section", None)) if layer and layer.isValid()]

    def _digitized_layers_for_type(self, feature_type):
        if str(feature_type or "").strip().upper() == "F":
            return self.layer_faults_map, self.layer_faults_section
        return self.layer_horizons_map, self.layer_horizons_section

    def _digitized_defaults_for_type(self, feature_type):
        feat_type = str(feature_type or "").strip().upper()
        if feat_type == "F":
            return {"Type": "F", "DataSource": "map", "Section": None, "Kinematics": "undefined", "Horizon": "", "Name": "Fault", "Desc": "", "VerticalDomain": "elevation", "PositiveDown": False, "SectionSource": "map"}
        return {"Type": "H", "DataSource": "map", "Section": None, "Kinematics": "", "Horizon": "", "Name": "Horizon", "Desc": "", "VerticalDomain": "elevation", "PositiveDown": False, "SectionSource": "map"}

    def _configure_digitized_map_layer_defaults(self, layer, feature_type):
        if not layer or not layer.isValid():
            return
        defaults = self._digitized_defaults_for_type(feature_type)
        field_exprs = {
            "FeatureUID": "uuid()",
            "DataSource": self._expr_literal(defaults["DataSource"]),
            "Type": self._expr_literal(defaults["Type"]),
            "Section": "NULL",
            "Kinematics": self._expr_literal(defaults["Kinematics"]),
            "Horizon": self._expr_literal(defaults["Horizon"]),
            "Name": self._expr_literal(defaults["Name"]),
            "Desc": self._expr_literal(defaults["Desc"]),
            "VerticalDomain": self._expr_literal(defaults["VerticalDomain"]),
            "PositiveDown": "1" if defaults["PositiveDown"] else "0",
            "SectionSource": self._expr_literal(defaults["SectionSource"]),
        }
        for field_name, expression in field_exprs.items():
            field_idx = layer.fields().indexFromName(field_name)
            if field_idx >= 0:
                layer.setDefaultValueDefinition(field_idx, QgsDefaultValue(expression))

    def _normalized_digitized_feature_attrs(self, feature, feature_type):
        defaults = self._digitized_defaults_for_type(feature_type)
        names = feature.fields().names()
        attrs = {}
        if "FeatureUID" in names and not str(feature["FeatureUID"] or "").strip():
            attrs["FeatureUID"] = self._new_feature_uid()
        section_name = str(feature["Section"] or "").strip() if "Section" in names else ""
        if "DataSource" in names and not str(feature["DataSource"] or "").strip():
            attrs["DataSource"] = "section" if section_name else defaults["DataSource"]
        current_type = str(feature["Type"] or "").strip().upper() if "Type" in names else ""
        allowed_types = ("F",) if defaults["Type"] == "F" else ("H", "L")
        if "Type" in names and current_type not in allowed_types:
            attrs["Type"] = defaults["Type"]
        if "SectionSource" in names and not str(feature["SectionSource"] or "").strip():
            attrs["SectionSource"] = self.section_configs.get(section_name, {}).get("section_source", defaults["SectionSource"])
        if "VerticalDomain" in names and not str(feature["VerticalDomain"] or "").strip():
            attrs["VerticalDomain"] = self._section_vertical_domain(section_name) if section_name else defaults["VerticalDomain"]
        if "PositiveDown" in names and feature["PositiveDown"] is None:
            domain = attrs.get("VerticalDomain") or str(feature["VerticalDomain"] or "").strip() or defaults["VerticalDomain"]
            attrs["PositiveDown"] = bool(str(domain).strip().lower() == "time")
        if defaults["Type"] == "F":
            if "Kinematics" in names and not str(feature["Kinematics"] or "").strip():
                attrs["Kinematics"] = defaults["Kinematics"]
            if "Name" in names and not str(feature["Name"] or "").strip():
                attrs["Name"] = defaults["Name"]
        elif current_type != "L":
            if "Name" in names and not str(feature["Name"] or "").strip():
                attrs["Name"] = defaults["Name"]
            if "Horizon" in names and not str(feature["Horizon"] or "").strip():
                name_val = attrs.get("Name") or str(feature["Name"] or "").strip()
                if name_val and name_val != defaults["Name"]:
                    attrs["Horizon"] = name_val
        if "Desc" in names and feature["Desc"] is None:
            attrs["Desc"] = defaults["Desc"]
        return attrs

    def _apply_digitized_feature_backfill(self, layer, feature_type):
        if not layer or not layer.isValid():
            return
        was_editable = layer.isEditable()
        changed = False
        if not was_editable:
            layer.startEditing()
        for feature in layer.getFeatures():
            attrs = self._normalized_digitized_feature_attrs(feature, feature_type)
            if not attrs:
                continue
            for field_name, value in attrs.items():
                feature.setAttribute(field_name, value)
            layer.updateFeature(feature)
            changed = True
        if not was_editable:
            if changed:
                layer.commitChanges()
            else:
                layer.rollBack()

    def _bind_digitized_map_layer_events(self, layer, feature_type):
        if not layer or not layer.isValid():
            return
        handlers = getattr(self, "_bound_map_feature_handlers", {})
        if layer.id() in handlers:
            return
        def handler(fid, lyr=layer, ft=feature_type, dock=self):
            from qgis.PyQt import sip

            if not sip.isdeleted(dock):
                dock._on_digitized_map_feature_added(lyr, ft, fid)

        layer.featureAdded.connect(handler)
        self.track_layer_connection(layer.featureAdded, handler)
        self._bound_map_feature_handlers[layer.id()] = handler

    def _on_digitized_map_feature_added(self, layer, feature_type, feature_id):
        if not layer or not layer.isValid():
            return
        feature = layer.getFeature(feature_id)
        if feature is None or not feature.isValid():
            return
        attrs = self._normalized_digitized_feature_attrs(feature, feature_type)
        active = getattr(self, "_map_digitize_layer", None)
        on_map = bool(getattr(self, "is_digitizing_on_map", False) and active is not None and active.id() == layer.id())
        if on_map:  # drawn in the map mode of the Digitize tab: map attributes of the chosen object
            attrs.update(self._map_digitize_attrs_for_type(feature_type))
        if attrs:
            for field_name, value in attrs.items():
                feature.setAttribute(field_name, value)
            layer.updateFeature(feature)
        if on_map and not self.apply_map_drape_to_feature(layer, feature_id):
            removed = self._remove_rejected_feature(layer, feature_id)
            self.iface.messageBar().pushMessage(
                "Map Digitizing",
                "The line could not be given its elevation and was not saved." if removed else
                f"The line (feature {feature_id}) could not be given its elevation; delete it by hand.",
                level=2 if removed else 1)

    def _workspace_relative_path(self, path_value):
        """A path inside the workspace folder as a relative path; any other path unchanged."""
        text = str(path_value or "")
        if not text or not os.path.isabs(text) or not self.workspace_path:
            return text
        try:
            relative = os.path.relpath(text, self.workspace_path)
        except ValueError:  # another drive
            return text
        return text if relative.startswith("..") else relative

    def _read_config_file(self, path=None):
        """The parsed workspace_config.json ({} when missing); raises when it does not parse."""
        path = path or self._workspace_config_path()
        if not path or not os.path.exists(path):
            return {}
        with open(path, "r", encoding="utf-8") as handle:
            config = json.load(handle)
        if not isinstance(config, dict):
            raise ValueError("the configuration is not a JSON object")
        return config

    def save_workspace_config(self):
        """Write workspace_config.json, keeping every key TectoniQ-Lite does not own.

        Horizons, units and faults are in the database tables (saved by Define Database);
        ``strat_scheme``/``units_scheme`` are written as rows derived from them, as TectoniQ-3D does.
        """
        if not self.workspace_path:
            return
        pruned_sections = self.refresh_workspace_sections(prune_configs=True)
        if pruned_sections and hasattr(self, "repopulate_section_controls"):
            self.repopulate_section_controls()

        try:
            config = self._read_config_file()
        except Exception as exc:
            self.iface.messageBar().pushMessage(
                "Error", f"workspace_config.json could not be read, so it was not overwritten: {exc}", level=2)
            return
        config["schema_version"] = 2
        database_loaded = getattr(self, "_workspace_database", None) is not None
        if database_loaded:
            config["strat_scheme"] = self.horizon_scheme_rows()
            config["units_scheme"] = self.unit_scheme_rows()
        fault_symbology = dict(config.get("fault_symbology") or {}) if isinstance(config.get("fault_symbology"), dict) else {}
        fault_symbology["width"] = self.spin_fault_width.value()
        if getattr(self, "_fault_colors_in_database", False):
            # the colours are in the database (gm_elements.color): the old kinematics keys are dropped
            fault_symbology = {"width": fault_symbology["width"]}
        config["fault_symbology"] = fault_symbology

        sections = dict(config.get("sections") or {}) if isinstance(config.get("sections"), dict) else {}
        section_config_out = {}
        for sec_name, conf in getattr(self, "section_configs", {}).items():
            if not isinstance(conf, dict):
                continue
            merged = dict(sections.get(sec_name) or {}) if isinstance(sections.get(sec_name), dict) else {}
            merged.update(conf)
            for key in SECTION_ASSET_KEYS:  # relative to the workspace, as TectoniQ-3D writes them
                if merged.get(key):
                    merged[key] = self._workspace_relative_path(merged[key])
            section_config_out[sec_name] = merged
        config["sections"] = section_config_out
        view_state = dict(config.get("workspace_view") or {}) if isinstance(config.get("workspace_view"), dict) else {}
        view_state.update(self.capture_workspace_view_state() or {})
        config["workspace_view"] = view_state
        config["workspace_crs_authid"] = self._workspace_crs().authid() if self._workspace_crs().isValid() else ""
        # 2D/3D flags of the Objects tab (keys of TectoniQ-3D; Lite changes only "2d")
        config["object_visibility"] = {key: dict(value) for key, value in (getattr(self, "object_visibility", {}) or {}).items()
                                       if isinstance(value, dict)}
        if getattr(self, "_workspace_database_writable", False):
            # as TectoniQ-3D (DB-03): the definition is in the database only, the JSON blocks are dropped
            config.pop("geological_model_schema", None)
            config.pop("gempy_stratigraphic_schema", None)
            config.update(self.database_config_keys(config))

        try:
            write_json_atomic(self._workspace_config_path(), config, indent=4)
            self.clear_workspace_dirty()
            self.iface.messageBar().pushMessage("Save", "Workspace saved successfully.", level=0)
        except Exception as exc:
            self.iface.messageBar().pushMessage("Error", f"Error while saving: {exc}", level=2)

    def load_workspace_config(self):
        if not self.workspace_path:
            return
        config_file = self._workspace_config_path()
        self._loading_workspace_ui = True
        self.object_visibility = {}
        if hasattr(self, "clear_selection_everywhere"):
            self.clear_selection_everywhere("workspace")
        try:
            if not os.path.exists(config_file):
                self._set_workspace_crs(self._detect_workspace_crs())
                self.init_workspace_layers()
                self.open_workspace_database({}, "")
                self.refresh_workspace_sections()
                if hasattr(self, "repopulate_section_controls"):
                    self.repopulate_section_controls()
                self.on_database_changed()
                self.clear_workspace_dirty()
                return

            config = self._read_config_file(config_file)
            visibility = config.get("object_visibility")
            self.object_visibility = {key: dict(value) for key, value in visibility.items()
                                      if isinstance(key, str) and isinstance(value, dict)} if isinstance(visibility, dict) else {}
            self.combo_calib_sec.blockSignals(True)
            self.combo_dig_sec.blockSignals(True)
            faults = config.get("fault_symbology") if isinstance(config.get("fault_symbology"), dict) else {}
            workspace_view = config.get("workspace_view", {})
            workspace_crs_authid = str(config.get("workspace_crs_authid", "")).strip()
            workspace_crs = QgsCoordinateReferenceSystem(workspace_crs_authid) if workspace_crs_authid else self._detect_workspace_crs()
            self._set_workspace_crs(workspace_crs if workspace_crs.isValid() else self._project_crs_or_default())

            if faults:
                self.spin_fault_width.setValue(float(faults.get("width", 2.0) or 2.0))

            if "sections" in config:
                self.section_configs = dict(config.get("sections") or {})
            else:  # oldest format: the sections are the top-level keys
                self.section_configs = {key: value for key, value in config.items() if isinstance(value, dict)
                                        and key not in ("fault_symbology", "workspace_view")}
            migrated = self.migrate_section_configs()
            self.init_workspace_layers()
            # the geological database: migrated once (as TectoniQ-3D does), then read from the gm_* tables
            self.open_workspace_database(config, config_file)
            pruned_sections = self.refresh_workspace_sections(prune_configs=True)
            if hasattr(self, "repopulate_section_controls"):
                self.repopulate_section_controls()

            self.combo_calib_sec.blockSignals(False)
            self.combo_dig_sec.blockSignals(False)
            self.on_database_changed()
            self.restore_workspace_view_state(workspace_view)

            if migrated or pruned_sections:
                self.save_workspace_config()
            else:
                self.clear_workspace_dirty()
        except Exception as exc:
            self.iface.messageBar().pushMessage("Error", f"Error while loading: {exc}", level=2)
        finally:
            self.combo_calib_sec.blockSignals(False)
            self.combo_dig_sec.blockSignals(False)
            self._loading_workspace_ui = False
        if hasattr(self, "refresh_objects_tab"):
            self.refresh_objects_tab()
        self.show_pending_database_report()
