# -*- coding: utf-8 -*-
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QFileDialog, QMessageBox


class SectionsMixin:
    def repopulate_section_controls(self):
        current_list = self.list_sections.currentItem().text() if self.list_sections.currentItem() else ""
        current_calib = self.combo_calib_sec.currentText()
        current_dig = self.combo_dig_sec.currentText()
        section_names = list(self.workspace_sections.keys()) if self.workspace_sections else list(self.section_configs.keys())

        self.list_sections.clear()
        self.combo_calib_sec.clear()
        self.combo_dig_sec.clear()
        for sec_name in section_names:
            self.list_sections.addItem(sec_name)
            self.combo_calib_sec.addItem(sec_name)
            self.combo_dig_sec.addItem(sec_name)

        if current_list:
            matches = self.list_sections.findItems(current_list, Qt.MatchExactly)
            if matches:
                self.list_sections.setCurrentItem(matches[0])
        if current_calib and self.combo_calib_sec.findText(current_calib) >= 0:
            self.combo_calib_sec.setCurrentText(current_calib)
        if current_dig and self.combo_dig_sec.findText(current_dig) >= 0:
            self.combo_dig_sec.setCurrentText(current_dig)

    def activate_trace_tool(self):
        self.iface.mapCanvas().setMapTool(self.tool_select_trace)

    def make_unique_section_name(self, base_name):
        name = str(base_name or "").strip() or "Section"
        if name not in self.section_configs:
            return name
        index = 1
        candidate = f"{name}_{index}"
        while candidate in self.section_configs:
            index += 1
            candidate = f"{name}_{index}"
        return candidate

    def _section_vertical_domain(self, sec_name):
        conf = self.section_configs.get(sec_name, {})
        domain = conf.get("vertical_domain")
        if domain:
            return domain
        positive_down = conf.get("positive_down")
        if positive_down is None:
            positive_down = conf.get("calibration", {}).get("positive_down", False)
        return "time" if positive_down else "elevation"

    def _section_segy_datum(self, sec_name):
        """Datum of a positive-down section (TectoniQ-3D ``segy_datum``; 0 when not set): map Z = datum - value."""
        conf = self.section_configs.get(sec_name, {}) if sec_name else {}
        try:
            return float(conf.get("segy_datum", 0.0))
        except (TypeError, ValueError):
            return 0.0

    def _section_positive_down(self, sec_name):
        conf = self.section_configs.get(sec_name, {})
        if "positive_down" in conf:
            return bool(conf.get("positive_down"))
        return bool(conf.get("calibration", {}).get("positive_down", False))

    def register_section(self, sec_name, feature=None, layer=None, extra_config=None, activate=True):
        created_ui_entry = False
        previous_conf = dict(self.section_configs.get(sec_name, {})) if sec_name in self.section_configs else None
        stored_geometry = None
        target_crs = self._workspace_crs()

        if sec_name not in self.section_configs:
            self.section_configs[sec_name] = {}
            self.list_sections.addItem(sec_name)
            # Adding the first item emits currentTextChanged while the trace is not saved yet:
            # activating the section then gave a spurious "Missing Geometry" (fixed as in TectoniQ-3D).
            # The section is activated below, once it is saved.
            for combo in (self.combo_calib_sec, self.combo_dig_sec):
                blocked = combo.blockSignals(True)
                combo.addItem(sec_name)
                combo.blockSignals(blocked)
            created_ui_entry = True

        conf = self.section_configs[sec_name]
        if feature is not None and feature.geometry() and not feature.geometry().isEmpty():
            source_crs = layer.crs() if layer is not None and layer.crs().isValid() else target_crs
            stored_geometry = self._transform_geometry_to_crs(feature.geometry(), source_crs, target_crs)
            if stored_geometry is not None and not stored_geometry.isEmpty():
                conf["trace_wkt"] = stored_geometry.asWkt()
                if target_crs.isValid():
                    conf["trace_crs_authid"] = target_crs.authid()

        if extra_config:
            conf.update(extra_config)
        if stored_geometry is not None and target_crs.isValid():
            conf["trace_wkt"] = stored_geometry.asWkt()
            conf["trace_crs_authid"] = target_crs.authid()

        saved_feature = self._upsert_section_feature(sec_name, geometry=stored_geometry, layer=layer, extra_config=extra_config)
        if saved_feature is None or not saved_feature.geometry() or saved_feature.geometry().isEmpty():
            if previous_conf is None:
                self.section_configs.pop(sec_name, None)
            else:
                self.section_configs[sec_name] = previous_conf
            if created_ui_entry:
                idx_list = self.list_sections.findItems(sec_name, Qt.MatchExactly)
                for item in idx_list:
                    self.list_sections.takeItem(self.list_sections.row(item))
                idx_cal = self.combo_calib_sec.findText(sec_name)
                if idx_cal >= 0:
                    self.combo_calib_sec.removeItem(idx_cal)
                idx_dig = self.combo_dig_sec.findText(sec_name)
                if idx_dig >= 0:
                    self.combo_dig_sec.removeItem(idx_dig)
            self.workspace_sections.pop(sec_name, None)
            self.iface.messageBar().pushMessage("Workspace", f"Unable to create section '{sec_name}' in the workspace layer.", level=2)
            return None

        self.workspace_sections[sec_name] = saved_feature
        if activate:
            self.set_active_section(sec_name)
        self.refresh_workspace_sections()
        return saved_feature

    def update_section_info_labels(self, sec_name):
        if not hasattr(self, "lbl_dig_source"):
            return
        domain = self._section_vertical_domain(sec_name) if sec_name else "elevation"
        self.lbl_dig_source.setText("Image")
        self.lbl_dig_vertical.setText("Time (ms, positive down)" if domain == "time" else "Elevation/Depth (m)")

    def on_trace_selected(self, feature, layer):
        self.temp_selected_feature = feature
        self.temp_selected_layer = layer
        self.lbl_layer_name.setText(layer.name())
        self.combo_trace_id.clear()
        self.combo_trace_id.addItems([f.name() for f in layer.fields()])
        self.btn_add_section.setEnabled(True)
        self.iface.mapCanvas().unsetMapTool(self.tool_select_trace)

    def add_section_to_workspace(self):
        if not self.temp_selected_feature or not self.temp_selected_layer or not self.temp_selected_layer.isValid():
            return
        current_feature = self.temp_selected_layer.getFeature(self.temp_selected_feature.id())
        if current_feature is None or not current_feature.isValid() or not current_feature.geometry() or current_feature.geometry().isEmpty():
            self.iface.messageBar().pushMessage("Workspace", "The selected line is no longer available in the source layer.", level=2)
            self.temp_selected_feature = None
            self.temp_selected_layer = None
            self.btn_add_section.setEnabled(False)
            self.lbl_layer_name.setText("None")
            self.combo_trace_id.clear()
            return

        id_field = self.combo_trace_id.currentText()
        sec_id = str(current_feature[id_field]) if id_field else "Unknown"
        sec_name = self.make_unique_section_name(f"{self.lbl_layer_name.text()} - {sec_id}")
        extra_config = {
            "section_source": "image",
            "vertical_domain": "elevation",
            "positive_down": False,
            "trace_id_field": id_field,
            "trace_id_value": sec_id,
        }
        saved_feature = self.register_section(sec_name, current_feature, self.temp_selected_layer, extra_config=extra_config)
        if saved_feature is not None:
            self.temp_selected_feature = None
            self.temp_selected_layer = None
            self.btn_add_section.setEnabled(False)
            self.lbl_layer_name.setText("None")
            self.combo_trace_id.clear()

    def remove_selected_section(self):
        current_item = self.list_sections.currentItem()
        if not current_item:
            self.iface.messageBar().pushMessage("Warning", "Select a section from the list to remove it.", level=1)
            return

        sec_name = current_item.text()
        reply = QMessageBox.question(
            self,
            "Confirm Deletion",
            f"Are you sure you want to delete section '{sec_name}'?\n\nAll digitized geometries drawn on this section will be permanently deleted as well.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        row = self.list_sections.row(current_item)
        self.list_sections.takeItem(row)
        idx_cal = self.combo_calib_sec.findText(sec_name)
        if idx_cal >= 0:
            self.combo_calib_sec.removeItem(idx_cal)
        idx_dig = self.combo_dig_sec.findText(sec_name)
        if idx_dig >= 0:
            self.combo_dig_sec.removeItem(idx_dig)

        self.section_configs.pop(sec_name, None)
        self.workspace_sections.pop(sec_name, None)
        for layer in self._iter_digitized_section_layers() + self._iter_digitized_map_layers():
            ids_to_delete = [f.id() for f in layer.getFeatures() if f["Section"] == sec_name]
            if ids_to_delete:
                layer.startEditing()
                layer.deleteFeatures(ids_to_delete)
                layer.commitChanges()

        if getattr(self, "layer_sections", None) and self.layer_sections.isValid():
            section_ids = [f.id() for f in self.layer_sections.getFeatures() if f["Section"] == sec_name]
            if section_ids:
                self.layer_sections.startEditing()
                self.layer_sections.deleteFeatures(section_ids)
                self.layer_sections.commitChanges()

        self.refresh_workspace_sections()
        self.save_workspace_config()
        if self.combo_dig_sec.currentText() == "":
            self.scene.clear()
            self.pixmap_item = None
            if self.canvas_window:
                self.canvas_window.set_section_title("No active section")
        self.iface.messageBar().pushMessage("Deleted", f"Section '{sec_name}' was deleted successfully.", level=0)

    def load_image_dialog(self):
        fname, _ = QFileDialog.getOpenFileName(self, "Open Raster Section", "", "Images (*.png *.jpg *.tif)")
        if not fname:
            return
        active_sec = self.combo_calib_sec.currentText()
        if not active_sec:
            self.iface.messageBar().pushMessage("Error", "Select a section first.", level=2)
            return

        if active_sec in self.section_configs and self.section_configs[active_sec].get("calibration", {}).get("is_calibrated"):
            reply = QMessageBox.question(
                self,
                "Warning",
                "This section is already calibrated.\n\nIf you load a new image, the previous calibration will be permanently deleted.\nDo you want to continue anyway?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply == QMessageBox.No:
                return

        self.section_configs.setdefault(active_sec, {})
        self.section_configs[active_sec]["image_path"] = fname
        self.section_configs[active_sec]["calibration"] = {}
        self.section_configs[active_sec]["section_source"] = "image"
        self.set_active_section(active_sec)
