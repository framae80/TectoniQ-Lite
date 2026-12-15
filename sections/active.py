# -*- coding: utf-8 -*-
import os

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import QGraphicsPixmapItem


class ActiveSectionMixin:
    def _can_digitize_active_section(self):
        if self.transformer.trace_geometry is None or getattr(self, "trace_length_geo", 0.0) <= 0:
            return False
        if self.pixmap_item is not None:
            return bool(self.transformer.is_calibrated)
        return True

    def on_mode_changed(self):
        if self.radio_mode_edit.isChecked():
            self.btn_dig.setEnabled(False)
            self.grp_draw.setEnabled(False)
            self.grp_attr.setEnabled(False)
            if self.is_digitizing:
                self.toggle_digitizer()
            self.view.setCursor(Qt.ArrowCursor)
        else:
            self.btn_dig.setEnabled(self._can_digitize_active_section())
            self.grp_draw.setEnabled(True)
            self.grp_attr.setEnabled(True)
            self.clear_edit_markers()
            self.selected_feat_id = None
            self.grp_edit.setEnabled(False)
            self.render_existing_features()

    def on_section_combo_changed(self, sec_name):
        self.set_active_section(sec_name)

    def set_active_section(self, sec_name, show_canvas=True, restore_view_state=None):
        if not sec_name:
            return

        for combo in [self.combo_calib_sec, self.combo_dig_sec]:
            if combo.currentText() != sec_name:
                combo.blockSignals(True)
                combo.setCurrentText(sec_name)
                combo.blockSignals(False)

        self.selected_feat_ids = []
        self.dragged_vertex_idx = None
        self.edit_markers = []
        self.grp_edit.setEnabled(False)
        self.grid_lines = []
        self.view.x_labels = []
        self.view.z_labels = []
        self.current_path_item = None
        self.temp_markers_group = []
        self.temp_points_2d = []
        self.temp_points_3d = []
        self.temp_scene_points = []

        if self.view:
            self.view.rubberband = None
            self.view.measure_line = None
            self.view.measure_text = None

        self.scene.clear()
        self.grid_group = None
        self.feature_group = None
        self.pixmap_item = None

        self.canvas_window.set_section_title(sec_name)
        conf = self.section_configs.get(sec_name, {})
        self.update_section_info_labels(sec_name)
        img_path = conf.get("image_path", "")

        resolved_trace = self.resolve_section_trace(sec_name, conf)
        if resolved_trace and resolved_trace.get("geometry") is not None and not resolved_trace["geometry"].isEmpty():
            geom = resolved_trace["geometry"]
            conf["trace_wkt"] = geom.asWkt()
            if resolved_trace.get("layer_name"):
                conf["trace_layer_name"] = resolved_trace["layer_name"]
            if resolved_trace.get("id_field"):
                conf["trace_id_field"] = resolved_trace["id_field"]
            if resolved_trace.get("id_value") not in (None, ""):
                conf["trace_id_value"] = resolved_trace["id_value"]
            if resolved_trace.get("crs_authid"):
                conf["trace_crs_authid"] = resolved_trace["crs_authid"]
            self.transformer.set_trace_geometry(geom)
            self.trace_length_geo = geom.length()
        else:
            self.transformer.trace_geometry = None
            self.trace_length_geo = 0.0
            self.iface.messageBar().pushMessage("Missing Geometry", f"The trace for '{sec_name}' is not available in the saved data.", level=2)

        if img_path and os.path.exists(img_path):
            self.pixmap_item = QGraphicsPixmapItem(QPixmap(img_path))
            self.scene.addItem(self.pixmap_item)
            self.view.fitInView(self.pixmap_item, Qt.KeepAspectRatio)
            self.pixmap_item.setTransformationMode(Qt.SmoothTransformation)

            calib_dict = conf.get("calibration", {})
            if calib_dict and calib_dict.get("is_calibrated"):
                self.transformer.from_dict(calib_dict)
                self.transformer.positive_down = bool(conf.get("positive_down", calib_dict.get("positive_down", False)))
                self.transformer.datum = self._section_segy_datum(sec_name)
                self.calib_pts = conf.get("calib_pts", {"start_x": None, "end_x": None, "z1_y": None, "z2_y": None})
                self.spin_z1.setValue(conf.get("z1", 0))
                self.spin_z2.setValue(conf.get("z2", -2000))
                self.apply_view_transform()
                if self.transformer.is_flipped:
                    self.btn_flip.setStyleSheet("background-color: #ffcccc; font-weight: bold; color: darkred;")
                else:
                    self.btn_flip.setStyleSheet("")
                self.draw_grid()
                self.render_existing_features()
                if self.radio_mode_draw.isChecked():
                    self.btn_dig.setEnabled(self._can_digitize_active_section())
                self.btn_flip.setEnabled(True)
            else:
                self.transformer.is_calibrated = False
                self.transformer.positive_down = bool(conf.get("positive_down", False))
                self.transformer.datum = self._section_segy_datum(sec_name)
                self.btn_dig.setEnabled(self._can_digitize_active_section() if self.radio_mode_draw.isChecked() else False)
                self.btn_flip.setEnabled(False)
                self.calib_pts = {"start_x": None, "end_x": None, "z1_y": None, "z2_y": None}

            if show_canvas:
                self.show_canvas_window()
            if restore_view_state and hasattr(self, "restore_canvas_view_state"):
                self.restore_canvas_view_state(restore_view_state)
        else:
            self.transformer.is_calibrated = False
            self.transformer.positive_down = bool(conf.get("positive_down", False))
            self.transformer.datum = self._section_segy_datum(sec_name)
            self.btn_dig.setEnabled(self._can_digitize_active_section() if self.radio_mode_draw.isChecked() else False)
            self.btn_flip.setEnabled(False)
            self.calib_pts = {"start_x": None, "end_x": None, "z1_y": None, "z2_y": None}
            self.draw_grid()
            self.render_existing_features()
            if show_canvas:
                self.show_canvas_window()
            if restore_view_state and hasattr(self, "restore_canvas_view_state"):
                self.restore_canvas_view_state(restore_view_state)

    def set_calib_mode(self, mode):
        for button in [self.btn_start, self.btn_end, self.btn_z1, self.btn_z2]:
            button.setChecked(False)
        self.calib_step = mode
        if not mode:
            return
        {"start": self.btn_start, "end": self.btn_end, "z1": self.btn_z1, "z2": self.btn_z2}[mode].setChecked(True)

    def handle_calib_click(self, px, py):
        if self.calib_step == "start":
            self.calib_pts["start_x"] = px
        elif self.calib_step == "end":
            self.calib_pts["end_x"] = px
        elif self.calib_step == "z1":
            self.calib_pts["z1_y"] = py
        elif self.calib_step == "z2":
            self.calib_pts["z2_y"] = py

        txt = (
            f"Pts: StartX={self.calib_pts['start_x'] or '-'} | EndX={self.calib_pts['end_x'] or '-'} | "
            f"Z1_Y={self.calib_pts['z1_y'] or '-'} | Z2_Y={self.calib_pts['z2_y'] or '-'}"
        )
        self.lbl_cal_status.setText(txt)
        self.set_calib_mode(None)
        self.check_calibration_ready()

    def check_calibration_ready(self):
        ready = all(v is not None for v in self.calib_pts.values()) and self.trace_length_geo > 0 and self.pixmap_item is not None
        self.btn_apply_cal.setEnabled(ready)

    def finalize_calibration(self, show_msg=True):
        active_sec = self.combo_calib_sec.currentText()
        active_conf = self.section_configs.get(active_sec, {})
        self.transformer.positive_down = bool(active_conf.get("positive_down", False))
        self.transformer.datum = self._section_segy_datum(active_sec)
        if not self.transformer.is_calibrated:
            ok = self.transformer.calibrate(
                self.calib_pts["start_x"],
                self.calib_pts["end_x"],
                self.calib_pts["z1_y"],
                self.calib_pts["z2_y"],
                self.spin_z1.value(),
                self.spin_z2.value(),
                self.trace_length_geo,
            )
        else:
            ok = True

        if ok:
            if active_sec in self.section_configs:
                self.section_configs[active_sec]["calibration"] = self.transformer.to_dict()
                self.section_configs[active_sec]["calib_pts"] = self.calib_pts
                self.section_configs[active_sec]["z1"] = self.spin_z1.value()
                self.section_configs[active_sec]["z2"] = self.spin_z2.value()
            self.apply_view_transform()
            self.draw_grid()
            self.render_existing_features()
            if self.radio_mode_draw.isChecked():
                self.btn_dig.setEnabled(True)
            self.btn_flip.setEnabled(True)
            if show_msg:
                self.iface.messageBar().pushMessage("Calibration", "Applied with Grid", level=0)

    def flip_active_section(self):
        active_sec = self.combo_calib_sec.currentText()
        if not active_sec or not self.transformer.is_calibrated:
            return

        self.transformer.is_flipped = not self.transformer.is_flipped
        if active_sec in self.section_configs:
            self.section_configs[active_sec]["calibration"] = self.transformer.to_dict()
        self.save_workspace_config()

        if self.transformer.is_flipped:
            self.btn_flip.setStyleSheet("background-color: #ffcccc; font-weight: bold; color: darkred;")
            state = "ENABLED (data mirrored mathematically)"
        else:
            self.btn_flip.setStyleSheet("")
            state = "DISABLED (normal)"

        self.draw_grid()
        self.render_existing_features()
        self.iface.messageBar().pushMessage("Data Flip", f"State: {state}. The original data in the GeoPackage is untouched.", level=0)
