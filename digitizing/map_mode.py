# -*- coding: utf-8 -*-
"""Digitizing on the QGIS map: lines draped on a DEM and dip points (ported from TectoniQ-3D).

Lines are drawn on ``horizons_map``/``faults_map`` with the native QGIS add-feature tool; every
vertex gets its Z from the DEM chosen in the Digitize tab (or the *Default Z* where the DEM has
no value).  Dips are picked on the map, take Z the same way, and are written to the ``dip``
layer with the fields, gradient and description tag of TectoniQ-3D.  QGIS/PyQt only.
"""
import math
from uuid import uuid4

from PyQt5.QtCore import Qt
from qgis.core import (
    QgsCoordinateTransform,
    QgsFeature,
    QgsGeometry,
    QgsLineString,
    QgsPoint,
    QgsPointXY,
    QgsProject,
    QgsRasterLayer,
)

from ..ui.dialogs import DipAttributesDialog
from ..workspace import database as db
from ..workspace.geology import OBJECT_UID_FIELD, fault_entries


class MapDigitizingMixin:
    # ---- modes ------------------------------------------------------------------------------
    def _digitize_target(self):
        combo = getattr(self, "combo_digitize_target", None)
        return str(combo.currentData() or "section") if combo is not None else "section"

    def _map_mode(self):
        combo = getattr(self, "combo_map_mode", None)
        return str(combo.currentData() or "lines") if combo is not None else "lines"

    def _is_map_target(self):
        return self._digitize_target() == "map"

    def _is_map_line_mode(self):
        return self._is_map_target() and self._map_mode() == "lines"

    def _is_map_dip_mode(self):
        return self._is_map_target() and self._map_mode() == "dip"

    def _selected_map_feature_type(self):
        feature_type = self.selected_line_feature_type()
        return feature_type if feature_type in ("F", "H") else ""

    def on_digitize_mode_changed(self, *_args):
        """Show the section or the map controls; stop what the new mode does not allow."""
        map_target = self._is_map_target()
        map_lines = self._is_map_line_mode()
        map_dip = self._is_map_dip_mode()
        if map_target and getattr(self, "is_digitizing", False):
            self.toggle_digitizer()  # the section digitizer: stop (unsaved points dropped)
        if not map_lines and getattr(self, "is_digitizing_on_map", False):
            self.stop_map_digitizing(commit_changes=True)
        if not map_dip and getattr(self, "is_picking_dip_on_map", False):
            self.stop_pick_dip_on_map()
        if map_lines and getattr(self, "radio_line", None) is not None and self.radio_line.isChecked():
            self.radio_horizon.setChecked(True)  # generic lines are drawn in sections only
        for name, visible in (("grp_mode", not map_target), ("grp_edit", not map_target),
                              ("btn_dig", not map_target), ("grp_map", map_target),
                              ("grp_draw", not map_dip), ("grp_attr", not map_dip),
                              ("grp_dip_target", map_dip)):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setVisible(visible)
        if getattr(self, "combo_dig_sec", None) is not None:
            self.combo_dig_sec.setEnabled(not map_target)
        if getattr(self, "radio_line", None) is not None:
            self.radio_line.setEnabled(not map_target)
        if map_target:
            self.refresh_map_dem_combo()
        self._update_map_action_button()

    def _update_map_action_button(self):
        button = getattr(self, "btn_map_action", None)
        if button is None:
            return
        if self._is_map_dip_mode():
            active = getattr(self, "is_picking_dip_on_map", False)
            button.setText("Stop Map Pick" if active else "Pick Dip On Map")
        else:
            active = getattr(self, "is_digitizing_on_map", False)
            button.setText("Stop Map Editing & Save" if active else "Start Map Editing")
        button.setStyleSheet("font-weight: bold; color: darkred;" if active else "font-weight: bold; color: darkgreen;")
        button.setEnabled(bool(getattr(self, "workspace_path", "")))

    def toggle_map_action(self):
        if self._is_map_dip_mode():
            if getattr(self, "is_picking_dip_on_map", False):
                self.stop_pick_dip_on_map()
            else:
                self.start_pick_dip_on_map()
        elif getattr(self, "is_digitizing_on_map", False):
            self.stop_map_digitizing(commit_changes=True)
        else:
            self.start_map_digitizing()

    # ---- DEM elevation (as TectoniQ-3D) ----------------------------------------------------
    def refresh_map_dem_combo(self, selected_layer_id=None):
        combo = getattr(self, "combo_map_dem", None)
        if combo is None:
            return
        if selected_layer_id is None:
            selected_layer_id = combo.currentData()
        blocked = combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItem("None - use default Z", None)
            rasters = [layer for layer in QgsProject.instance().mapLayers().values()
                       if isinstance(layer, QgsRasterLayer) and layer.isValid()]
            rasters.sort(key=lambda layer: layer.name().casefold())
            for layer in rasters:
                crs_label = layer.crs().authid() if layer.crs().isValid() else "no CRS"
                combo.addItem(f"{layer.name()} [{crs_label}]", layer.id())
            if selected_layer_id:
                index = combo.findData(selected_layer_id)
                if index >= 0:
                    combo.setCurrentIndex(index)
        finally:
            combo.blockSignals(blocked)

    def _selected_map_dem_layer(self):
        combo = getattr(self, "combo_map_dem", None)
        layer_id = combo.currentData() if combo is not None else None
        if not layer_id:
            return None
        layer = QgsProject.instance().mapLayer(layer_id)
        return layer if isinstance(layer, QgsRasterLayer) and layer.isValid() else None

    def _map_default_z(self):
        spin = getattr(self, "spin_map_default_z", None)
        return float(spin.value()) if spin is not None else 0.0

    def _map_canvas_crs(self):
        try:
            crs = self.iface.mapCanvas().mapSettings().destinationCrs()
            if crs and crs.isValid():
                return crs
        except Exception:
            pass
        return self._workspace_crs()

    def _sample_map_dem_z(self, x_val, y_val, source_crs):
        """Z of the DEM at (x, y); the default Z outside the DEM, on no-data or on an error."""
        dem_layer = self._selected_map_dem_layer()
        fallback = self._map_default_z()
        if dem_layer is None:
            return fallback
        point = QgsPointXY(float(x_val), float(y_val))
        raster_crs = dem_layer.crs()
        if source_crs and source_crs.isValid() and raster_crs and raster_crs.isValid() and source_crs != raster_crs:
            try:
                point = QgsCoordinateTransform(source_crs, raster_crs, QgsProject.instance().transformContext()).transform(point)
            except Exception:
                self._dem_sample_errors = getattr(self, "_dem_sample_errors", 0) + 1
                return fallback
        try:
            value, ok = dem_layer.dataProvider().sample(point, 1)
            if ok and value is not None and math.isfinite(float(value)):
                return float(value)
        except Exception:
            self._dem_sample_errors = getattr(self, "_dem_sample_errors", 0) + 1
        return fallback

    def _report_dem_sample_errors(self, title="Map Digitizing"):
        count = int(getattr(self, "_dem_sample_errors", 0) or 0)
        self._dem_sample_errors = 0
        if count > 0:
            self.iface.messageBar().pushMessage(
                title, f"The DEM could not be read for {count} vertex(es); they got the default height instead.", level=1)
        return count

    @staticmethod
    def _geometry_points_xy(geometry):
        if geometry is None or geometry.isEmpty():
            return []
        if geometry.isMultipart():
            parts = geometry.asMultiPolyline()
            return list(parts[0]) if parts else []
        return list(geometry.asPolyline())

    def _draped_map_geometry(self, geometry, layer):
        points_xy = self._geometry_points_xy(geometry)
        if len(points_xy) < 2:
            return None
        source_crs = layer.crs() if layer and layer.isValid() else self._workspace_crs()
        self._dem_sample_errors = 0
        points = [QgsPoint(float(p.x()), float(p.y()), self._sample_map_dem_z(p.x(), p.y(), source_crs))
                  for p in points_xy]
        self._report_dem_sample_errors()
        return QgsGeometry(QgsLineString(points))

    def apply_map_drape_to_feature(self, layer, feature_id):
        if not layer or not layer.isValid():
            return False
        feature = layer.getFeature(feature_id)
        if feature is None or not feature.isValid():
            return False
        draped = self._draped_map_geometry(feature.geometry(), layer)
        if draped is None or draped.isEmpty():
            return False
        return bool(layer.changeGeometry(feature_id, draped))

    # ---- lines on the map -----------------------------------------------------------------
    def _map_digitize_attrs_for_type(self, feature_type):
        feature_type = str(feature_type or "").strip().upper()
        attrs = {"DataSource": "map", "Section": None, "Type": feature_type, "Kinematics": "",
                 "VerticalDomain": "elevation", "PositiveDown": False, "SectionSource": "map"}
        uid, name = self.selected_line_object(feature_type)
        attrs.update(self.line_name_attributes(feature_type, uid, name))
        if feature_type == "F":
            attrs["Kinematics"] = self.fault_kinematics(uid)
        return attrs

    def _apply_map_digitize_defaults(self, layer, feature_type):
        from qgis.core import QgsDefaultValue

        self._configure_digitized_map_layer_defaults(layer, feature_type)
        for field_name, value in self._map_digitize_attrs_for_type(feature_type).items():
            index = layer.fields().indexFromName(field_name)
            if index < 0:
                continue
            if value is None:
                expression = "NULL"
            elif isinstance(value, bool):
                expression = "1" if value else "0"
            else:
                expression = self._expr_literal(value)
            layer.setDefaultValueDefinition(index, QgsDefaultValue(expression))

    def start_map_digitizing(self):
        if not self.workspace_path:
            self.iface.messageBar().pushMessage("Map Digitizing", "Open a workspace before editing in map.", level=1)
            return
        feature_type = self._selected_map_feature_type()
        if not feature_type:
            self.iface.messageBar().pushMessage("Map Digitizing", "Map editing supports horizon and fault lines.", level=1)
            return
        if not self._require_line_object(feature_type):
            return
        layer = self.layer_faults_map if feature_type == "F" else self.layer_horizons_map
        if not layer or not layer.isValid():
            self.iface.messageBar().pushMessage("Map Digitizing", "The target map layer is not available.", level=2)
            return
        self._apply_map_digitize_defaults(layer, feature_type)
        self._previous_active_layer = self.iface.activeLayer()
        self._map_digitize_layer_started_editing = False
        if not layer.isEditable():
            if not layer.startEditing():
                self.iface.messageBar().pushMessage("Map Digitizing", "Unable to start QGIS editing on the map layer.", level=2)
                return
            self._map_digitize_layer_started_editing = True
        self._map_digitize_layer = layer
        self._map_digitize_type = feature_type
        self.is_digitizing_on_map = True
        try:
            self.iface.setActiveLayer(layer)
            self.iface.actionAddFeature().trigger()
        except Exception:
            pass
        self._update_map_action_button()
        uid, name = self.selected_line_object(feature_type)
        dem = self._selected_map_dem_layer()
        self.iface.messageBar().pushMessage(
            "Map Digitizing", f"Draw '{name}' on {layer.name()} with the QGIS add-feature tool; Z from "
            + (f"DEM {dem.name()}" if dem else f"default Z {self._map_default_z():g} m") + ".", level=0)

    def _on_map_feature_type_changed(self, *_args):
        """While editing on the map: another type moves to its layer, another object updates the defaults."""
        if not getattr(self, "is_digitizing_on_map", False):
            return
        feature_type = self._selected_map_feature_type()
        if not feature_type:
            return
        layer = self.layer_faults_map if feature_type == "F" else self.layer_horizons_map
        if self._map_digitize_layer is not None and layer is not None and layer.id() != self._map_digitize_layer.id():
            self.stop_map_digitizing(commit_changes=True)
            if not getattr(self, "is_digitizing_on_map", False):
                self.start_map_digitizing()
        elif layer is not None and self.selected_line_object(feature_type)[0]:
            self._map_digitize_type = feature_type
            self._apply_map_digitize_defaults(layer, feature_type)

    def stop_map_digitizing(self, commit_changes=True):
        if not getattr(self, "is_digitizing_on_map", False):
            return
        layer = self._map_digitize_layer
        started = bool(getattr(self, "_map_digitize_layer_started_editing", False))
        self.is_digitizing_on_map = False
        self._map_digitize_layer = None
        self._map_digitize_layer_started_editing = False
        if layer and layer.isValid() and layer.isEditable() and started:
            if commit_changes:
                if not layer.commitChanges():
                    self.iface.messageBar().pushMessage("Map Digitizing", "; ".join(layer.commitErrors()), level=2)
                    self.is_digitizing_on_map = True  # keep the session: nothing is lost
                    self._map_digitize_layer = layer
                    self._map_digitize_layer_started_editing = started
                    self._update_map_action_button()
                    return
            else:
                layer.rollBack()
        if layer and layer.isValid():
            self._configure_digitized_map_layer_defaults(layer, getattr(self, "_map_digitize_type", "H"))
            self.apply_map_layer_object_defaults()
        try:
            self.iface.actionPan().trigger()
        except Exception:
            pass
        previous = getattr(self, "_previous_active_layer", None)
        if previous is not None:
            try:
                self.iface.setActiveLayer(previous)
            except Exception:
                pass
        self._previous_active_layer = None
        self.render_existing_features()
        self._update_map_action_button()

    def _remove_rejected_feature(self, layer, feature_id):
        try:
            if layer.isEditable():
                layer.deleteFeature(feature_id)
            else:
                layer.startEditing()
                layer.deleteFeature(feature_id)
                layer.commitChanges()
        except Exception:
            pass
        try:
            return not layer.getFeature(feature_id).isValid()
        except Exception:
            return True

    # ---- dips on the map ------------------------------------------------------------------
    def _selected_dip_target_type(self):
        combo = getattr(self, "combo_dip_target_type", None)
        return str(combo.currentData() or "unit") if combo is not None else "unit"

    def refresh_dip_object_combo(self, *_args):
        combo = getattr(self, "combo_dip_object", None)
        if combo is None:
            return
        current = combo.currentData(Qt.UserRole)
        database = self.workspace_database()
        blocked = combo.blockSignals(True)
        combo.clear()
        if self._selected_dip_target_type() == "fault":
            for uid, name, level in fault_entries(database):
                combo.addItem(("    " if level else "") + name, uid)
        else:
            for unit in database.units:  # the units list: never the unit of a fault
                if db.normalize_name(unit.name):
                    combo.addItem(db.normalize_name(unit.name), unit.uid)
        index = combo.findData(current, Qt.UserRole) if current else -1
        combo.setCurrentIndex(index if index >= 0 else (0 if combo.count() else -1))
        combo.blockSignals(blocked)

    def _selected_dip_object(self):
        """``(uid, name)`` of the unit or fault chosen for a new dip."""
        combo = getattr(self, "combo_dip_object", None)
        if combo is None or combo.currentIndex() < 0:
            return "", ""
        uid = str(combo.currentData(Qt.UserRole) or "")
        database = self.workspace_database()
        if self._selected_dip_target_type() == "fault":
            name = next((db.normalize_name(e.name) for e in database.faults() if e.uid == uid), "")
        else:
            name = next((db.normalize_name(u.name) for u in database.units if u.uid == uid), "")
        return (uid, name) if uid and name else ("", "")

    def _bottom_horizon_for_unit(self, unit_name):
        key = db.name_key(unit_name)
        for unit in self.workspace_database().units:
            if db.name_key(unit.name) == key:
                return db.normalize_name(unit.bottom_horizon)
        return ""

    @staticmethod
    def _validate_angle(value, maximum, field_name):
        try:
            numeric = float(value)
        except Exception:
            raise ValueError(f"{field_name} must be a numeric value.")
        if numeric < 0.0 or numeric > maximum:
            raise ValueError(f"{field_name} must be between 0 and {maximum}.")
        return numeric

    def _build_dip_payload(self, formation, values, object_uid):
        target_type = self._selected_dip_target_type()
        strike = self._validate_angle(values.get("strike", 0.0), 360.0, "Strike")
        dip_value = self._validate_angle(values.get("dip", 0.0), 90.0, "Dip")
        return {
            "formation": formation,
            "object_uid": str(object_uid),
            "target_type": target_type,
            "horizon": self._bottom_horizon_for_unit(formation) if target_type == "unit" else "",
            "strike": strike,
            "azimuth": (strike + 90.0) % 360.0,
            "dip": dip_value,
            "z": float(values.get("z", 0.0) or 0.0),
            "polarity": 1.0,
            "name": str(values.get("name", "") or "").strip(),
            "desc": str(values.get("desc", "") or "").strip(),
        }

    def _prompt_dip_payload(self, source_label, point_label, default_z=0.0, allow_z=False):
        object_uid, name = self._selected_dip_object()
        if not object_uid:
            self._show_missing_dip_object()
            return None
        dialog = DipAttributesDialog(self, unit_name=name, source_label=source_label, point_label=point_label,
                                     default_z=default_z, allow_z=allow_z)
        if not dialog.exec_():
            return None
        return self._build_dip_payload(name, dialog.get_values(), object_uid)

    def _show_missing_dip_object(self):
        kind = "faults" if self._selected_dip_target_type() == "fault" else "stratigraphic units"
        combo = getattr(self, "combo_dip_object", None)
        if combo is None or combo.count() == 0:
            text = f"The database has no {kind} to choose from. Define them with 'Define Database...' first."
        else:
            text = "Choose the unit or fault of the dip in the Digitize tab first."
        self.iface.messageBar().pushMessage("Dip Data", text, level=1)

    @staticmethod
    def _gradient_components_from_angles(azimuth, dip, polarity):
        azimuth_rad = math.radians(float(azimuth))
        dip_rad = math.radians(float(dip))
        polarity_val = float(polarity or 1.0)
        return (math.sin(dip_rad) * math.sin(azimuth_rad) * polarity_val,
                math.sin(dip_rad) * math.cos(azimuth_rad) * polarity_val,
                math.cos(dip_rad) * polarity_val)

    @staticmethod
    def _dip_desc_source_payload(desc_text, source_type, section_name=""):
        return f"[TQ_DIP:{source_type}:{str(section_name or '').strip()}] {str(desc_text or '').strip()}".strip()

    def _add_dip_feature(self, x_val, y_val, z_val, payload, source_type="map", section_name=""):
        layer = getattr(self, "layer_dip", None)
        if not layer or not layer.isValid():
            raise ValueError("The dip layer is not available.")
        g_x, g_y, g_z = self._gradient_components_from_angles(payload["azimuth"], payload["dip"], payload["polarity"])
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(float(x_val), float(y_val))))
        values = {
            "DipUID": uuid4().hex, "Formation": payload["formation"], OBJECT_UID_FIELD: payload.get("object_uid") or "",
            "Horizon": payload["horizon"], "Strike": payload["strike"], "Azimuth": payload["azimuth"],
            "Dip": payload["dip"], "Polarity": payload["polarity"], "G_x": g_x, "G_y": g_y, "G_z": g_z,
            "Z": float(z_val), "Name": payload["name"],
            "Desc": self._dip_desc_source_payload(payload["desc"], source_type, section_name),
        }
        for name, value in values.items():
            if layer.fields().indexFromName(name) >= 0:
                feature.setAttribute(name, value)
        was_editable = layer.isEditable()
        if not was_editable and not layer.startEditing():
            raise ValueError("The dip layer could not be edited.")
        if not layer.addFeature(feature):
            if not was_editable:
                layer.rollBack()
            raise ValueError("Failed to save the dip.")
        if not was_editable and not layer.commitChanges():
            errors = "; ".join(layer.commitErrors())
            layer.rollBack()
            raise ValueError(errors or "Failed to save the dip.")
        layer.triggerRepaint()
        return feature

    def start_pick_dip_on_map(self):
        if not self.workspace_path:
            self.iface.messageBar().pushMessage("Dip Data", "Open a workspace before picking dip data.", level=1)
            return
        if not getattr(self, "layer_dip", None) or not self.layer_dip.isValid():
            self.init_workspace_layers()
        if not self._selected_dip_object()[0]:
            self._show_missing_dip_object()
            return
        self._previous_map_tool = self.iface.mapCanvas().mapTool()
        self.is_picking_dip_on_map = True
        self.iface.mapCanvas().setMapTool(self.tool_pick_dip_point)
        self._update_map_action_button()
        self.iface.messageBar().pushMessage("Dip Data", "Click a point on the map to add a dip.", level=0)

    def stop_pick_dip_on_map(self):
        if not getattr(self, "is_picking_dip_on_map", False):
            return
        self.is_picking_dip_on_map = False
        previous = getattr(self, "_previous_map_tool", None)
        try:
            if previous is not None:
                self.iface.mapCanvas().setMapTool(previous)
            else:
                self.iface.mapCanvas().unsetMapTool(self.tool_pick_dip_point)
        except Exception:
            pass
        self._previous_map_tool = None
        self._update_map_action_button()

    def on_dip_map_point_selected(self, point):
        """A click of the dip tool: Z from the DEM (or the default/typed Z), attributes, save."""
        if not getattr(self, "is_picking_dip_on_map", False):
            return
        dem_layer = self._selected_map_dem_layer()
        layer = getattr(self, "layer_dip", None)
        canvas_crs = self._map_canvas_crs()
        x_val, y_val = float(point.x()), float(point.y())
        layer_crs = layer.crs() if layer is not None and layer.isValid() else canvas_crs
        if canvas_crs.isValid() and layer_crs.isValid() and canvas_crs != layer_crs:
            moved = QgsCoordinateTransform(canvas_crs, layer_crs, QgsProject.instance().transformContext()).transform(
                QgsPointXY(x_val, y_val))
            x_val, y_val = moved.x(), moved.y()
        self._dem_sample_errors = 0
        z_val = self._sample_map_dem_z(x_val, y_val, layer_crs)
        self._report_dem_sample_errors("Dip Data")
        target = "Fault" if self._selected_dip_target_type() == "fault" else "Unit"
        z_source = f"DEM {dem_layer.name()}" if dem_layer is not None else "Default Z"
        try:
            payload = self._prompt_dip_payload(f"Map ({target}, {z_source})",
                                               f"X={x_val:.3f}, Y={y_val:.3f}, Z={z_val:.3f}",
                                               default_z=z_val, allow_z=dem_layer is None)
            if payload is None:
                return  # stays in pick mode: click again or stop
            self._add_dip_feature(x_val, y_val, payload["z"] if dem_layer is None else z_val, payload, "map")
        except Exception as exc:
            self.iface.messageBar().pushMessage("Dip Data", str(exc), level=2)
            return
        self.iface.messageBar().pushMessage("Dip Data", "Dip saved from the map.", level=0)
